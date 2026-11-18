#!/usr/bin/env python3
"""Check a traffic configuration against the per-seed capacity models (no simulation).

For every seed, the trace of that seed is generated and turned into per-epoch RBG demand with
the shared transfer function (tools/allocation.py). Reported per seed:

    util          mean demand without safety factor (kappa = 1) / C
                  (with the SLA capacity model kappa is 1, so over_kappa == over_raw)
    over_kappa    fraction of epochs whose demand with kappa exceeds C (policies must ration)
    over_raw      fraction of epochs whose demand without kappa exceeds C (cell truly overloaded)
    over_in_burst fraction of the over_kappa epochs that fall in a URLLC burst
    mmtc_gt_min   fraction of epochs in which mMTC needs more than x_min
    embb_gt_xmax  fraction of epochs in which eMBB demand is above the measured model range

Example:
    .venv/bin/python tools/calibrate_traffic.py                       # DEFAULT_CONFIG
    .venv/bin/python tools/calibrate_traffic.py --config my.json      # overrides
"""

import argparse
import json
from pathlib import Path

import pandas as pd

import allocation as al
import traffic_trace as tt


def evaluate(config: dict, seeds: list[int], epochs: int, model_kind: str = "sla") -> pd.DataFrame:
    rows = []
    for seed in seeds:
        model = al.SlaCapacityModel(seed) if model_kind == "sla" else al.CapacityModel(seed)
        df = tt.generate(config, epochs, seed, set(tt.COMPONENTS))
        dk = {s: model.demand(s, df[s].values) for s in al.SLICES}
        d1 = sum(model.demand(s, df[s].values, kappa=1.0) for s in al.SLICES)
        over = sum(dk.values()) > al.NUM_RBG
        burst = df.urllc_bursts.values > 0
        rows.append({
            "seed": seed,
            "util": d1.mean() / al.NUM_RBG,
            "over_kappa": over.mean(),
            "over_raw": (d1 > al.NUM_RBG).mean(),
            "over_in_burst": (over & burst).sum() / over.sum() if over.any() else float("nan"),
            "mmtc_gt_min": (dk["mmtc"] > al.X_MIN).mean(),
            "embb_gt_xmax": (dk["embb"] > model.x_max["embb"]).mean(),
        })
    return pd.DataFrame(rows).set_index("seed")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path, help="JSON file overriding parts of DEFAULT_CONFIG")
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 5, 6])
    p.add_argument("--epochs", type=int, default=600)
    p.add_argument("--model", choices=["sla", "backlog"], default="sla",
                   help="sla: SLA capacity c(x) (kappa = 1); backlog: a + b*x with kappa")
    args = p.parse_args()
    config = tt.DEFAULT_CONFIG
    if args.config:
        config = tt.deep_update(config, json.loads(args.config.read_text()))
    r = evaluate(config, args.seeds, args.epochs, args.model)
    print(r.round(3).to_string())
    print("mean:", " ".join(f"{c}={r[c].mean():.3f}" for c in r.columns))


if __name__ == "__main__":
    main()
