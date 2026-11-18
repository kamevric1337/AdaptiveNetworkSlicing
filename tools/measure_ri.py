#!/usr/bin/env python3
"""Measure r_i: DL throughput carried by one quota RBG of slice i when the slice is backlogged.

For each target slice and quota x, the target slice is offered far more than it can carry
while the other two slices run at their nominal mean load with fixed quotas (so HARQ
retransmissions of every slice block slots, as in the real scenario). Then

    r_i(x) = delivered bits/s of slice i / x

is averaged over the measured epochs (the first `--skip` epochs are discarded) and over
several seeds (UE placements). A point counts as saturated only if the slice received less
than 90 % of the generated traffic.

Runs are resumable: a run whose *_epochs.csv exists is not repeated.

Example:
    .venv/bin/python tools/measure_ri.py --out results/ri --jobs 6
"""

import argparse
import concurrent.futures as cf
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

SLICES = ["embb", "urllc", "mmtc"]
NUM_RBG = 53
NOMINAL_BPS = {"embb": 40e6, "urllc": 4e6, "mmtc": 1e6}
# Quotas of the background slices while another slice is measured
BACKGROUND_QUOTA = {"embb": 20, "urllc": 12, "mmtc": 8}
# Offered load of the target slice per quota RBG (about 2x the expected r_i)
SATURATION_BPS_PER_RBG = 2.5e6
QUOTAS = [5, 8, 12, 16, 20, 25, 30]
BINARY = Path.home() / "Projects/ns-3.48/build/contrib/nr-slicing/examples/ns3.48-slicing-scenario-optimized"


def write_inputs(run_dir: Path, target: str, x: int, epochs: int) -> tuple[Path, Path]:
    rates = {s: NOMINAL_BPS[s] for s in SLICES}
    rates[target] = SATURATION_BPS_PER_RBG * x
    quotas = {s: BACKGROUND_QUOTA[s] for s in SLICES}
    quotas[target] = x
    trace = run_dir / "trace.csv"
    quota = run_dir / "quota.csv"
    pd.DataFrame({"epoch": range(epochs), **{s: rates[s] for s in SLICES}}).to_csv(trace, index=False)
    pd.DataFrame({"epoch": range(epochs), **{s: quotas[s] for s in SLICES}}).to_csv(quota, index=False)
    return trace, quota


def plan(epochs: int, seeds: list[int]) -> list[dict]:
    runs = []
    for target in SLICES:
        background = sum(BACKGROUND_QUOTA[s] for s in SLICES if s != target)
        for x in QUOTAS:
            if x + background > NUM_RBG:
                continue
            for seed in seeds:
                runs.append({"target": target, "x": x, "seed": seed, "tag": f"{target}_x{x}_s{seed}"})
    return runs


def run_one(r: dict, out: Path, epochs: int) -> str:
    run_dir = out / "runs" / r["tag"]
    if (run_dir / f"{r['tag']}_epochs.csv").exists():
        return f"skip {r['tag']}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trace, quota = write_inputs(run_dir, r["target"], r["x"], epochs)
    cmd = [str(BINARY), f"--trace={trace}", f"--quotaFile={quota}", f"--outDir={run_dir}",
           f"--tag={r['tag']}", f"--RngRun={r['seed']}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        (run_dir / "error.log").write_text(p.stdout + p.stderr)
        return f"FAIL {r['tag']} (see {run_dir}/error.log)"
    return f"done {r['tag']}"


def summarize(runs: list[dict], out: Path, skip: int) -> pd.DataFrame:
    rows = []
    for r in runs:
        f = out / "runs" / r["tag"] / f"{r['tag']}_epochs.csv"
        if not f.exists():
            continue
        d = pd.read_csv(f)
        d = d[(d.slice == r["target"]) & (d.epoch >= skip)]
        rows.append({
            "target": r["target"], "x": r["x"], "seed": r["seed"],
            "tput_mbps": d.arr_bits.mean() / 1e6,
            "rx_over_gen": d.rx_bits.sum() / d.gen_bits.sum(),
            "used_rbg": d.used_rbg_mean.mean(),
            "nack_ratio": d.tb_nack.sum() / max(d.tb_new.sum(), 1),
            "mcs": d.mcs_mean.mean(),
        })
    per_run = pd.DataFrame(rows)
    per_run["r_mbps"] = per_run.tput_mbps / per_run.x
    per_run.to_csv(out / "per_run.csv", index=False)
    return per_run


def ci95(v: pd.Series) -> float:
    return float(stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else float("nan")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path("results/ri"))
    p.add_argument("--epochs", type=int, default=9)
    p.add_argument("--skip", type=int, default=1, help="initial epochs discarded")
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--summary-only", action="store_true")
    args = p.parse_args()

    runs = plan(args.epochs, args.seeds)
    if not args.summary_only:
        print(f"{len(runs)} runs, {args.jobs} in parallel", flush=True)
        with cf.ThreadPoolExecutor(args.jobs) as ex:
            for msg in ex.map(lambda r: run_one(r, args.out, args.epochs), runs):
                print(msg, flush=True)

    per_run = summarize(runs, args.out, args.skip)
    g = per_run.groupby(["target", "x"])
    table = g.agg(r_mbps=("r_mbps", "mean"), tput_mbps=("tput_mbps", "mean"),
                  rx_over_gen=("rx_over_gen", "mean"), used_rbg=("used_rbg", "mean"),
                  nack_ratio=("nack_ratio", "mean"), mcs=("mcs", "mean"), n=("seed", "count"))
    table["r_ci95"] = g.r_mbps.apply(ci95)
    table["saturated"] = table.rx_over_gen < 0.9
    table.to_csv(args.out / "by_quota.csv")
    pd.set_option("display.width", 160)
    print(table.round(3).to_string())

    # Per-seed capacity model tput = a + b * x (UE placement depends only on the seed), used by
    # the allocation policies: x_req = ceil((kappa * lambda - a) / b).
    models = []
    for (s, seed), g in per_run[per_run.rx_over_gen < 0.9].groupby(["target", "seed"]):
        fit = stats.linregress(g.x, g.tput_mbps * 1e6)
        models.append({"seed": seed, "slice": s, "a_bps": fit.intercept, "b_bps": fit.slope,
                       "r2": fit.rvalue**2, "n": len(g), "x_min": g.x.min(), "x_max": g.x.max(),
                       "r_mean_bps": (g.tput_mbps / g.x).mean() * 1e6})
    models = pd.DataFrame(models).sort_values(["seed", "slice"])
    models.to_csv(args.out / "ri_model.csv", index=False)
    print("\nPer-seed model tput = a + b*x (Mbit/s), written to ri_model.csv:")
    view = models.assign(a=models.a_bps / 1e6, b=models.b_bps / 1e6, r=models.r_mean_bps / 1e6)
    print(view.pivot_table(index="seed", columns="slice", values=["a", "b", "r2"]).round(3).to_string())

    # Overall r_i over saturated points and a linear fit tput = a + r * x per slice
    print("\nr_i over saturated points (mean over quotas and seeds), and linear fit tput = a + b*x:")
    for s in SLICES:
        sat = per_run[(per_run.target == s) & (per_run.rx_over_gen < 0.9)]
        if sat.empty:
            print(f"  {s}: no saturated point")
            continue
        fit = stats.linregress(sat.x, sat.tput_mbps)
        print(f"  {s:5s}: r = {sat.r_mbps.mean():.3f} +/- {ci95(sat.r_mbps):.3f} Mbit/s per RBG "
              f"(n={len(sat)}); fit b = {fit.slope:.3f}, a = {fit.intercept:.2f} Mbit/s, R^2 = {fit.rvalue**2:.4f}")


if __name__ == "__main__":
    sys.exit(main())
