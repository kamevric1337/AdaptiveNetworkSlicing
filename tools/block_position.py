#!/usr/bin/env python3
"""Does the position of a slice's RBG block matter? (mMTC under robust q99, 2026-12-02)

Blocks are laid out contiguously in the order eMBB, URLLC, mMTC, so the mMTC block starts at
quota_embb + quota_urllc. Every finished policy run (all policies, slow + fast) is pooled; per
epoch we take the mMTC block [start, end), its NACK ratio and whether the epoch lost > 1 % of
packets or violated the SLA. Policies only differ in where the block lies and how wide it is,
so binning by block position (at a similar quota) separates position from size.

Output: results/block_position/{epochs.csv,summary.txt}
"""
from pathlib import Path
import numpy as np
import pandas as pd
import sla

ROOT = Path(__file__).resolve().parent.parent / "results"


def load() -> pd.DataFrame:
    rows = []
    for scen, d in (("slow", "experiments"), ("fast", "experiments_fast")):
        for run in sorted((ROOT / d).iterdir()):
            f = run / f"{run.name}_epochs.csv"
            if not run.is_dir() or not f.exists() or not (run / "quota.csv").exists():
                continue
            policy, seed = run.name.rsplit("_s", 1)
            e = pd.read_csv(f)
            v = sla.evaluate(e)
            q = pd.read_csv(run / "quota.csv").set_index("epoch")
            m = e[e.slice == "mmtc"].set_index("epoch").join(q.add_prefix("q_"), how="inner")
            m["start"] = m.q_embb + m.q_urllc
            m["end"] = m.start + m.q_mmtc
            m["moved"] = m.start.diff().fillna(0).ne(0)
            m["nack"] = m.tb_nack / m.tb_new.where(m.tb_new > 0)
            m["loss1"] = (m.lost_pkts / m.gen_pkts.where(m.gen_pkts > 0)) > 0.01
            m["viol"] = v[v.slice == "mmtc"].set_index("epoch").violation.reindex(m.index)
            m = m.assign(scenario=scen, policy=policy, seed=int(seed)).reset_index()
            rows.append(m[["scenario", "policy", "seed", "epoch", "q_mmtc", "start", "end", "moved",
                           "tb_new", "tb_nack", "nack", "loss1", "viol", "mcs_mean"]])
    return pd.concat(rows, ignore_index=True)


def main():
    df = load()
    out = ROOT / "block_position"
    out.mkdir(exist_ok=True)
    df.to_csv(out / "epochs.csv", index=False)
    df = df[df.epoch >= 1]
    bins = [0, 36, 40, 44, 48, 54]
    df["end_bin"] = pd.cut(df.end, bins, right=False)
    lines = []
    def agg(g):
        return pd.Series({"epochs": len(g), "nack": g.tb_nack.sum() / max(g.tb_new.sum(), 1),
                          "loss>1%": g.loss1.mean(), "viol": g.viol.mean(), "q_mmtc": g.q_mmtc.mean()})
    lines += ["== mMTC NACK ratio / loss>1% epochs by block end RBG (all policies, slow+fast) ==",
              df.groupby(["seed", "end_bin"], observed=True).apply(agg).round(3).to_string(), ""]
    # same quota width only: 7-9 RBG
    w = df[df.q_mmtc.between(7, 9)]
    lines += ["== same, mMTC quota 7-9 RBG only (controls for block width) ==",
              w.groupby(["seed", "end_bin"], observed=True).apply(agg).round(3).to_string(), ""]
    lines += ["== by policy ==", df.groupby(["seed", "policy"]).apply(agg).round(3).unstack(0).to_string(), ""]
    # moving blocks: epochs right after the block start changed vs not
    lines += ["== block moved since previous epoch? (quota 7-9) ==",
              w.groupby(["seed", "moved"]).apply(agg).round(3).to_string(), ""]
    text = "\n".join(lines)
    (out / "summary.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
