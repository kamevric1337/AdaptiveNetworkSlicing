#!/usr/bin/env python3
"""Plot the r_i measurement (tools/measure_ri.py output): throughput and r_i vs quota."""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

SLICES = [("embb", "eMBB"), ("urllc", "URLLC"), ("mmtc", "mMTC")]
COLORS = {"embb": "#2a78d6", "urllc": "#eb6834", "mmtc": "#1baf7a"}  # categorical slots 1-3
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#e4e3df"


def ci95(v):
    return stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / np.sqrt(len(v)) if len(v) > 1 else 0.0


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="inp", type=Path, default=Path("results/ri/per_run.csv"))
    p.add_argument("-o", "--out", type=Path, default=Path("results/ri/r_i.png"))
    args = p.parse_args()
    d = pd.read_csv(args.inp)

    plt.rcParams.update({"font.size": 10, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                         "xtick.color": MUTED, "ytick.color": MUTED})
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), facecolor="#fcfcfb")
    for ax, col, ylabel in [(axes[0], "tput_mbps", "Delivered throughput (Mbit/s)"),
                            (axes[1], "r_mbps", "r_i = throughput / quota (Mbit/s per RBG)")]:
        ax.set_facecolor("#fcfcfb")
        for s, label in SLICES:
            g = d[d.target == s].groupby("x")[col]
            m, e = g.mean(), g.apply(ci95)
            ax.fill_between(m.index, m - e, m + e, color=COLORS[s], alpha=0.15, lw=0)
            ax.plot(m.index, m, color=COLORS[s], lw=2, marker="o", ms=5, label=label)
            ax.annotate(label, (m.index[-1], m.iloc[-1]), xytext=(6, 0), textcoords="offset points",
                        va="center", color=INK, fontsize=9)
        ax.set_xlabel("Slice quota x (RBG)")
        ax.set_ylabel(ylabel)
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.set_xlim(right=d.x.max() + 4)
        ax.set_ylim(bottom=0)
    axes[0].legend(frameon=False, loc="upper left")
    fig.suptitle(f"Backlogged DL throughput per slice quota (mean and 95% CI over {d.seed.nunique()} UE drops)",
                 color=INK, fontsize=11)
    fig.tight_layout()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=150, facecolor=fig.get_facecolor())
    print(f"wrote {args.out}")
    model = args.inp.with_name("ri_model.csv")
    if model.exists():
        plot_per_seed(args.inp, model, args.out.with_name("r_i_per_seed.png"))


def plot_per_seed(per_run_csv: Path, model_csv: Path, out: Path):
    """One panel per slice: measured points and the fitted a + b*x line of every seed."""
    d = pd.read_csv(per_run_csv)
    m = pd.read_csv(model_csv)
    seed_colors = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.8), facecolor="#fcfcfb")
    for ax, (s, label) in zip(axes, SLICES):
        ax.set_facecolor("#fcfcfb")
        for i, seed in enumerate(sorted(d.seed.unique())):
            c = seed_colors[i % len(seed_colors)]
            g = d[(d.target == s) & (d.seed == seed)].sort_values("x")
            row = m[(m.slice == s) & (m.seed == seed)].iloc[0]
            xs = np.array([g.x.min(), g.x.max()])
            ax.plot(xs, (row.a_bps + row.b_bps * xs) / 1e6, color=c, lw=2)
            ax.plot(g.x, g.tput_mbps, "o", color=c, ms=5, mec="#fcfcfb", mew=1,
                    label=f"seed {seed}: b={row.b_bps / 1e6:.2f}")
        ax.set_title(label, color=INK, fontsize=10)
        ax.set_xlabel("Slice quota x (RBG)")
        ax.grid(True, color=GRID, lw=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        ax.set_ylim(bottom=0)
        ax.legend(frameon=False, fontsize=8, loc="upper left")
    axes[0].set_ylabel("Delivered throughput (Mbit/s)")
    fig.suptitle("Per-seed capacity model tput = a + b*x (points: measured, lines: fit)", color=INK, fontsize=11)
    fig.tight_layout()
    fig.savefig(out, dpi=150, facecolor=fig.get_facecolor())
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
