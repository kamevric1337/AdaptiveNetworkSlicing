#!/usr/bin/env python3
"""Heatmap of the mMTC SLA violation rate by seed and position of the mMTC RBG block.

Reads results/block_position/epochs.csv (tools/block_position.py); only epochs with an mMTC
quota of 7-9 RBG, so the block width is about the same in every cell.
Output: results/block_position/heatmap.png (+ .pdf)
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

OUT = Path(__file__).resolve().parent.parent / "results/block_position"
BINS = [0, 36, 40, 44, 48, 51, 54]
LABELS = ["< 36", "36–39", "40–43", "44–47", "48–50", "51–52"]
MIN_EPOCHS = 50
# one-hue sequential ramp (blue 100 -> 700)
RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]
INK, MUTED, SURFACE = "#1f1f1f", "#6b6b6b", "#ffffff"


def main():
    df = pd.read_csv(OUT / "epochs.csv")
    df = df[(df.epoch >= 1) & df.q_mmtc.between(7, 9)].copy()
    # last RBG of the block (end is exclusive)
    df["bin"] = pd.cut(df.end - 1, BINS, right=False, labels=LABELS)
    g = df.groupby(["seed", "bin"], observed=False).agg(n=("viol", "size"), v=("viol", "mean"))
    rate = g.v.unstack()[LABELS]
    n = g.n.unstack()[LABELS]
    rate = rate.where(n >= MIN_EPOCHS)

    cmap = LinearSegmentedColormap.from_list("blue", RAMP)
    cmap.set_bad("#efefef")
    fig, ax = plt.subplots(figsize=(8.2, 3.9), dpi=200)
    fig.patch.set_facecolor(SURFACE)
    im = ax.imshow(100 * rate.to_numpy(float), cmap=cmap, vmin=0, vmax=80, aspect="auto")
    for i in range(rate.shape[0]):
        for j in range(rate.shape[1]):
            r = rate.iat[i, j]
            if np.isnan(r):
                ax.text(j, i, "–", ha="center", va="center", color=MUTED, fontsize=10)
                continue
            ax.text(j, i, f"{100 * r:.0f} %" if r >= 0.01 or r == 0 else "<1 %", ha="center", va="center",
                    fontsize=10, color=SURFACE if r > 0.35 else INK, fontweight="bold" if r > 0.2 else None)
    # 2px surface gaps between cells
    ax.set_xticks(np.arange(-0.5, rate.shape[1]), minor=True)
    ax.set_yticks(np.arange(-0.5, rate.shape[0]), minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2)
    ax.tick_params(which="both", length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks(range(len(LABELS)), LABELS, color=INK)
    ax.set_yticks(range(rate.shape[0]), [f"seed {s}" for s in rate.index], color=INK)
    ax.set_xlabel("RBG cuối của khối mMTC   (thấp ← dải tần → cao, RBG 0–52)", color=MUTED)
    ax.set_title("Tỉ lệ epoch mMTC vi phạm SLA theo vị trí khối RBG\n"
                 "mọi chính sách, slow + fast, chỉ epoch có quota mMTC 7–9 RBG",
                 color=INK, fontsize=11, loc="left")
    cb = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
    cb.set_label("% epoch vi phạm", color=MUTED)
    cb.outline.set_visible(False)
    cb.ax.tick_params(length=0, colors=MUTED)
    fig.text(0.01, 0.01, f"– : dưới {MIN_EPOCHS} epoch.  Nguồn: tools/block_position.py, "
             "results/block_position/epochs.csv", color=MUTED, fontsize=7)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"heatmap.{ext}", facecolor=SURFACE)
    print((100 * rate).round(1).to_string())
    print(n.to_string())


if __name__ == "__main__":
    main()
