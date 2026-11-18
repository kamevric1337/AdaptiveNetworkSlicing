#!/usr/bin/env python3
"""Measure the SLA capacity of each slice: the largest Poisson load that a quota x carries
while the slice still meets its SLA (tools/sla.py).

The backlogged capacity model of tools/measure_ri.py (tput = a + b*x) overestimates what a
slice carries under Poisson traffic within its delay/loss targets (oracle check, 2026-10-13).
Here, for every (seed, target slice, quota x), one run ramps the target load up in steps:

    load level k = RHO[k] * (a + b*x)     held for --hold epochs, first --settle discarded

while the other two slices carry their nominal mean load (DEFAULT_CONFIG of traffic_trace.py)
with the quota the shared transfer function would give them (capped so that quotas fit the
cell). A level passes if at most --max-viol of its measured epochs violate the SLA; the SLA
capacity c(x) is the load of the highest level such that it and every lower level pass.

Runs are resumable. Outputs in --out:
    runs/<tag>/...          raw simulator output
    levels.csv              per run and level: load, violation rate, delays, loss
    sla_capacity.csv        seed,slice,x,c_bps (0 = SLA not met even at the lowest level)

Example:
    .venv/bin/python tools/measure_sla_capacity.py --jobs 6
"""

import argparse
import concurrent.futures as cf
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd

import allocation as al
import sla
import traffic_trace as tt

BINARY = Path.home() / "Projects/ns-3.48/build/contrib/nr-slicing/examples/ns3.48-slicing-scenario-optimized"
RHO = [0.3, 0.45, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 1.0, 1.1, 1.2]
QUOTAS = {"embb": [10, 15, 20, 25, 30, 35], "urllc": [5, 7, 10, 13, 16, 20], "mmtc": [5, 6, 7, 8, 10]}
NOMINAL = {s: tt.DEFAULT_CONFIG[s]["mean"] for s in al.SLICES}


def plan(seeds: list[int]) -> list[dict]:
    return [{"seed": seed, "target": s, "x": x, "tag": f"{s}_x{x}_s{seed}"}
            for seed in seeds for s in al.SLICES for x in QUOTAS[s]]


def inputs(r: dict, hold: int) -> tuple[pd.DataFrame, pd.DataFrame, list[float]]:
    model = al.CapacityModel(r["seed"])
    target, x = r["target"], r["x"]
    cap = model.a[target] + model.b[target] * x
    levels = [rho * cap for rho in RHO]
    others = [s for s in al.SLICES if s != target]
    quota = {target: x}
    room = al.NUM_RBG - x
    for s in sorted(others, key=lambda s: s != "mmtc"):  # mMTC first: it needs the least
        quota[s] = int(min(model.demand(s, NOMINAL[s]), room - al.X_MIN * (len(quota) < 2)))
        room -= quota[s]
    n = hold * len(levels)
    epochs = np.arange(n)
    trace = pd.DataFrame({"epoch": epochs, **{s: NOMINAL[s] for s in others}})
    trace[target] = np.repeat(levels, hold)
    trace = trace[["epoch", *al.SLICES]]
    quotas = pd.DataFrame({"epoch": epochs, **{s: quota[s] for s in al.SLICES}})
    return trace, quotas, levels


def run_one(r: dict, out: Path, hold: int) -> str:
    run_dir = out / "runs" / r["tag"]
    if (run_dir / f"{r['tag']}_epochs.csv").exists():
        return f"skip {r['tag']}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trace, quotas, _ = inputs(r, hold)
    trace.to_csv(run_dir / "trace.csv", index=False, float_format="%.1f")
    quotas.to_csv(run_dir / "quota.csv", index=False)
    cmd = [str(BINARY), f"--trace={run_dir / 'trace.csv'}", f"--quotaFile={run_dir / 'quota.csv'}",
           f"--outDir={run_dir}", f"--tag={r['tag']}", f"--RngRun={r['seed']}"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        (run_dir / "error.log").write_text(p.stdout + p.stderr)
        return f"FAIL {r['tag']} (see {run_dir}/error.log)"
    return f"done {r['tag']}"


def summarize(runs: list[dict], out: Path, hold: int, settle: int, max_viol: float):
    level_rows, cap_rows = [], []
    for r in runs:
        f = out / "runs" / r["tag"] / f"{r['tag']}_epochs.csv"
        if not f.exists():
            continue
        _, quotas, levels = inputs(r, hold)
        d = sla.evaluate(pd.read_csv(f))
        d = d[d.slice == r["target"]].copy()
        d["level"] = d.epoch // hold
        d = d[d.epoch % hold >= settle]
        c, ok = 0.0, True
        for k, g in d.groupby("level"):
            viol = g.violation.mean()
            passed = viol <= max_viol
            level_rows.append({**{key: r[key] for key in ("seed", "target", "x")}, "level": k,
                               "rho": RHO[k], "load_bps": levels[k], "viol": viol, "passed": passed,
                               "tput_ratio": g.rx_bits.sum() / g.gen_bits.sum(),
                               "loss": g.lost_pkts.sum() / g.gen_pkts.sum(),
                               "delay_sla_max": g.delay_sla.max(), "used": g.used_rbg_mean.mean(),
                               "bg_quota": "/".join(str(quotas[s].iloc[0]) for s in al.SLICES)})
            ok = ok and passed
            if ok:
                c = levels[k]
        cap_rows.append({"seed": r["seed"], "slice": r["target"], "x": r["x"], "c_bps": c,
                         "backlog_bps": levels[-1]})
    pd.DataFrame(level_rows).to_csv(out / "levels.csv", index=False)
    caps = pd.DataFrame(cap_rows)
    caps.to_csv(out / "sla_capacity.csv", index=False)
    return caps


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=Path("results/sla_capacity"))
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    p.add_argument("--slices", nargs="+", default=al.SLICES)
    p.add_argument("--quotas", type=int, nargs="+", help="override the quota grid (with one slice)")
    p.add_argument("--hold", type=int, default=6, help="epochs per load level")
    p.add_argument("--settle", type=int, default=2, help="epochs discarded at the start of a level")
    p.add_argument("--max-viol", type=float, default=0.25, help="max violating fraction of a passing level")
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--summary-only", action="store_true")
    args = p.parse_args()

    runs = [r for r in plan(args.seeds) if r["target"] in args.slices
            and (args.quotas is None or r["x"] in args.quotas)]
    if not args.summary_only:
        print(f"{len(runs)} runs, {args.jobs} in parallel", flush=True)
        with cf.ThreadPoolExecutor(args.jobs) as ex:
            for msg in ex.map(lambda r: run_one(r, args.out, args.hold), runs):
                print(msg, flush=True)
    caps = summarize(plan(args.seeds), args.out, args.hold, args.settle, args.max_viol)
    if caps.empty:
        return
    caps = caps.assign(c=caps.c_bps / 1e6, ratio=caps.c_bps / caps.backlog_bps)
    pd.set_option("display.width", 200)
    print("\nSLA capacity c(x) in Mbit/s (ratio to the backlogged model in brackets):")
    view = caps.assign(cell=[f"{c:.2f} ({q:.2f})" for c, q in zip(caps.c, caps.ratio)])
    print(view.pivot_table(index=["slice", "x"], columns="seed", values="cell", aggfunc="first").to_string())


if __name__ == "__main__":
    main()
