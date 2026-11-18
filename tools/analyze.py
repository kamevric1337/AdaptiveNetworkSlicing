#!/usr/bin/env python3
"""Summarize policy runs from tools/run_experiment.py: SLA violations and resource use.

Every metric is computed per seed first, then reported as mean and 95 % CI over seeds.
Epochs are also split by whether the cell is overloaded, i.e. the demand of the shared transfer
function (true trace rate, --model capacity) exceeds the cell; such epochs cannot all be served.

Example:
    .venv/bin/python tools/analyze.py results/experiments --policies oracle static
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

import allocation as al
import sla


def ci95(v) -> float:
    v = np.asarray(v, dtype=float)
    v = v[~np.isnan(v)]
    return float(stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v))) if len(v) > 1 else float("nan")


def load_run(run_dir: Path, seed: int, model_kind: str) -> pd.DataFrame:
    tag = run_dir.name
    d = sla.evaluate(pd.read_csv(run_dir / f"{tag}_epochs.csv"))
    trace = pd.read_csv(run_dir / "trace.csv")
    model = al.SlaCapacityModel(seed) if model_kind == "sla" else al.CapacityModel(seed)
    demand = sum(model.demand(s, trace[s].values) for s in al.SLICES)
    overloaded = pd.Series(demand > al.NUM_RBG, index=trace.epoch)
    d["overloaded"] = d.epoch.map(overloaded)
    return d


def per_seed_metrics(d: pd.DataFrame) -> list[dict]:
    rows = []
    q = d.pivot(index="epoch", columns="slice", values="quota_rbg")
    used = d.pivot(index="epoch", columns="slice", values="used_rbg_mean")
    change = q.diff().abs().sum(axis=1).iloc[1:].mean()
    idle = (al.NUM_RBG - used.sum(axis=1)).mean()
    for s in al.SLICES:
        x = d[d.slice == s]
        rows.append({
            "slice": s,
            "viol": x.violation.mean(),
            "viol_normal": x[~x.overloaded].violation.mean(),
            "viol_overload": x[x.overloaded].violation.mean() if x.overloaded.any() else np.nan,
            "v_tput": x.v_tput.mean(), "v_delay": x.v_delay.mean(), "v_loss": x.v_loss.mean(),
            "tput_ratio": x.rx_bits.sum() / x.gen_bits.sum(),
            "loss": x.lost_pkts.sum() / x.gen_pkts.sum(),
            "delay_sla_median": x.delay_sla.median(),
            "quota": x.quota_rbg.mean(), "used": x.used_rbg_mean.mean(),
            "nack_ratio": x.tb_nack.sum() / max(x.tb_new.sum(), 1),
        })
    for r in rows:
        r.update({"idle_rbg": idle, "change_rbg": change, "overloaded": d.overloaded.mean() / 1})
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("root", type=Path)
    p.add_argument("--policies", nargs="+", required=True)
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 5, 6])
    p.add_argument("--skip", type=int, default=0, help="initial epochs discarded")
    p.add_argument("--model", choices=["sla", "backlog"], default="sla",
                   help="capacity model used to flag overloaded epochs")
    args = p.parse_args()

    rows = []
    for policy in args.policies:
        for seed in args.seeds:
            run_dir = args.root / f"{policy}_s{seed}"
            if not (run_dir / f"{run_dir.name}_epochs.csv").exists():
                print(f"missing {run_dir}")
                continue
            d = load_run(run_dir, seed, args.model)
            d = d[d.epoch >= args.skip]
            for r in per_seed_metrics(d):
                rows.append({"policy": policy, "seed": seed, **r})
    per_seed = pd.DataFrame(rows)
    per_seed.to_csv(args.root / "summary_per_seed.csv", index=False)

    metrics = [c for c in per_seed.columns if c not in ("policy", "seed", "slice")]
    g = per_seed.groupby(["policy", "slice"], sort=False)[metrics]
    summary = g.mean().join(g.agg(ci95).add_suffix("_ci"))
    summary["n_seeds"] = per_seed.groupby(["policy", "slice"], sort=False).seed.nunique()
    summary.to_csv(args.root / "summary.csv")

    pd.set_option("display.width", 200)
    show = ["viol", "viol_normal", "viol_overload", "v_tput", "v_delay", "v_loss", "tput_ratio",
            "delay_sla_median", "quota", "used", "nack_ratio"]
    view = summary[show].copy()
    view.insert(1, "viol_ci", summary.viol_ci)
    print(view.round(3).to_string())
    cell = summary.groupby(level="policy", sort=False)[["idle_rbg", "change_rbg", "overloaded"]].first()
    print("\nper policy (mean over seeds): idle RBG per slot, sum |dquota| per epoch, overloaded epochs")
    print(cell.round(3).to_string())
    print("\nviolation rate per seed:")
    print(per_seed.pivot_table(index=["policy", "slice"], columns="seed", values="viol", sort=False).round(3).to_string())


if __name__ == "__main__":
    main()
