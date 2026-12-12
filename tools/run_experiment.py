#!/usr/bin/env python3
"""Run one allocation policy on the main scenario for several seeds.

Seed k uses the trace generated with seed k (traffic scenario --scenario of tools/traffic_trace.py) and the
UE placement --RngRun=k, so every policy sees exactly the same traffic and radio conditions.
Quotas are computed here in Python and passed to the simulator as a quota file.

Policies:
    static   fixed shares (--shares), floor(share * 53) RBGs
    oracle   shared transfer function fed with the true trace rate of the same epoch
             (perfect prediction; upper reference for the predictive policies). The transfer
             function uses the SLA capacity model by default (--model).
    reactive     transfer function fed with the load measured in the previous epoch (naive
                 forecast of tools/forecast.py)
    predictive   transfer function fed with a one-step forecast (--forecaster, default arima;
                 hybrid = ARIMA for eMBB/mMTC, last value for URLLC; mlphybrid = the MLP of
                 tools/rq5_forecast.py for eMBB/mMTC, last value for URLLC)
    robust       predictive quotas (--forecaster, default hybrid) plus, from the RBGs they leave
                 idle, the RBGs for forecast + margin; margin = --quantile of the forecast error
                 on the training traces (forecast.margins). Never takes RBGs from another
                 slice's forecast demand (allocation.allocate_robust).
    synthetic    transfer function fed with lambda * (1 + bias + sigma * z), z ~ N(0, 1) per epoch
                 and slice (--sigma, --bias; sensitivity.synthetic_loads, error draw 0); a
                 controlled forecast error for RQ4 (tools/sensitivity.py). sigma = bias = 0 is
                 the oracle. Tag synthetic-s<100 sigma>[-b<+100 bias>].

reactive and predictive read the measured load (gen_bits) from the static run of the same
scenario and seed, so the static policy must be run first. In epoch 0 (no history) they use
the static quotas.

Runs are resumable: a seed whose <tag>_epochs.csv exists is skipped.

Example:
    .venv/bin/python tools/run_experiment.py --policy oracle --epochs 300 --out results/calib
"""

import argparse
import concurrent.futures as cf
import subprocess
from pathlib import Path

import pandas as pd

import allocation as al
import forecast as fc
import sensitivity as sens
import traffic_trace as tt

BINARY = Path.home() / "Projects/ns-3.48/build/contrib/nr-slicing/examples/ns3.48-slicing-scenario-optimized"


def capacity_model(kind: str, seed: int):
    return al.SlaCapacityModel(seed) if kind == "sla" else al.CapacityModel(seed)


def quotas(policy: str, trace: pd.DataFrame, seed: int, args) -> pd.DataFrame:
    static = {s: int(sh * al.NUM_RBG) for s, sh in zip(al.SLICES, args.shares)}
    if policy == "static":
        return pd.DataFrame({"epoch": trace.epoch, **static})
    model = capacity_model(args.model, seed)
    if policy == "oracle":
        return al.allocate(trace, model)
    if policy == "synthetic":
        return al.allocate(sens.synthetic_loads(trace, seed, args.sigma, args.bias), model)
    obs = fc.observed(trace, seed, source="sim", root=args.out)
    name = "naive" if policy == "reactive" else args.forecaster
    f = {**fc.forecasters(args.arima), **args.extra_fc}[name]
    loads = pd.DataFrame({"epoch": trace.epoch, **{s: f(obs[s].to_numpy(float), s) for s in al.SLICES}})
    missing = loads[al.SLICES].isna().any(axis=1).to_numpy()
    if policy == "robust":
        q = al.allocate_robust(loads.fillna(0.0), args.margin, model)
    else:
        q = al.allocate(loads.fillna(0.0), model)
    q.loc[missing, al.SLICES] = [static[s] for s in al.SLICES]
    return q


def policy_tag(args) -> str:
    if args.policy == "robust":
        return f"robust-{args.forecaster}-q{round(100 * args.quantile)}"
    if args.policy == "synthetic":
        return sens.synthetic_tag(args.sigma, args.bias)
    if args.policy == "predictive" and args.forecaster != "arima":
        return f"predictive-{args.forecaster}"
    return args.policy


def run_seed(seed: int, args) -> str:
    tag = f"{policy_tag(args)}_s{seed}"
    run_dir = args.out / tag
    if (run_dir / f"{tag}_epochs.csv").exists():
        return f"skip {tag}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trace = tt.generate(tt.SCENARIOS[args.scenario], args.epochs, seed, set(tt.COMPONENTS))
    trace_csv, quota_csv = run_dir / "trace.csv", run_dir / "quota.csv"
    trace[["epoch", *al.SLICES]].to_csv(trace_csv, index=False, float_format="%.1f")
    quotas(args.policy, trace, seed, args).to_csv(quota_csv, index=False)
    cmd = [str(BINARY), f"--trace={trace_csv}", f"--quotaFile={quota_csv}", f"--outDir={run_dir}",
           f"--tag={tag}", f"--RngRun={seed}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        (run_dir / "error.log").write_text(p.stdout + p.stderr)
        return f"FAIL {tag} (see {run_dir}/error.log)"
    return f"done {tag}"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--policy", choices=["static", "oracle", "reactive", "predictive", "robust", "synthetic"], required=True)
    p.add_argument("--scenario", choices=list(tt.SCENARIOS), default="slow", help="traffic scenario")
    p.add_argument("--forecaster", help="predictive/robust: method name of tools/forecast.py "
                   "(default: arima for predictive, hybrid for robust)")
    p.add_argument("--quantile", type=float, default=0.99, help="robust: quantile of the forecast error")
    p.add_argument("--sigma", type=float, default=0.1, help="synthetic: relative random forecast error")
    p.add_argument("--bias", type=float, default=0.0, help="synthetic: relative forecast bias")
    p.add_argument("--shares", type=float, nargs=3, default=[0.5, 0.3, 0.2])
    p.add_argument("--model", choices=["sla", "backlog"], default="sla",
                   help="capacity model of the transfer function (backlog = a + b*x with kappa)")
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 5, 6])
    p.add_argument("--epochs", type=int, default=600)
    p.add_argument("--jobs", type=int, default=5)
    p.add_argument("--out", type=Path, help="default: results/experiments[_<scenario>]")
    args = p.parse_args()
    args.out = args.out or fc.experiments_root(args.scenario)
    args.forecaster = args.forecaster or ("hybrid" if args.policy == "robust" else "arima")
    args.arima = None
    args.extra_fc = {}
    if args.forecaster == "mlphybrid":
        # RQ5: MLP (tools/rq5_forecast.py, trained on traces 101-120) for eMBB/mMTC, last value for URLLC
        import rq5_forecast as rq5
        mlp = rq5.as_forecaster(rq5.train_models(tt.SCENARIOS[args.scenario], rq5.TRAIN_SEEDS, args.epochs,
                                                 rq5.LAGS, lstm=False)["mlp"], rq5.LAGS)
        args.extra_fc["mlphybrid"] = lambda y, s: fc.naive(y) if s == "urllc" else mlp(y, s)
    if args.policy in ("predictive", "robust") and args.forecaster in ("arima", "hybrid"):
        args.arima = fc.Arima(tt.SCENARIOS[args.scenario], set(tt.COMPONENTS), args.epochs)
        print(f"ARIMA orders: {args.arima.orders}", flush=True)
    if args.policy == "robust":
        f = fc.forecasters(args.arima)[args.forecaster]
        args.margin = fc.margins(tt.SCENARIOS[args.scenario], f, args.quantile, args.epochs)
        print("margin Mbit/s:", {s: round(v / 1e6, 2) for s, v in args.margin.items()}, flush=True)
    with cf.ThreadPoolExecutor(args.jobs) as ex:
        for msg in ex.map(lambda s: run_seed(s, args), args.seeds):
            print(msg, flush=True)


if __name__ == "__main__":
    main()
