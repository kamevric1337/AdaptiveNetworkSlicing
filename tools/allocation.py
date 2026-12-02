"""Shared traffic-to-RBG transfer function used by every allocation policy (ProjectIdea 5.5).

Per-slice demand from a load estimate lambda (bit/s), with the per-seed capacity model
tput = a + b*x measured by tools/measure_ri.py:

    x_req = max(x_min, ceil((kappa * lambda - a) / b))

When the total demand exceeds the cell (C RBGs), every slice keeps x_min and the rest is split
in proportion to the demand above x_min (largest remainder, so the quotas sum to exactly C).
Unused RBGs are left idle: slices never borrow (hard partition).
"""

import math
from pathlib import Path

import numpy as np
import pandas as pd

SLICES = ["embb", "urllc", "mmtc"]
NUM_RBG = 53
X_MIN = 5
KAPPA = {"embb": 1.1, "urllc": 1.5, "mmtc": 1.2}
DEFAULT_MODEL = Path(__file__).resolve().parent.parent / "results/ri/ri_model.csv"


class CapacityModel:
    """Per-seed linear capacity model tput = a + b*x, read from ri_model.csv."""

    def __init__(self, seed: int, path: Path = DEFAULT_MODEL):
        m = pd.read_csv(path)
        m = m[m.seed == seed]
        if m.empty:
            raise ValueError(f"no capacity model for seed {seed} in {path}")
        self.seed = seed
        self.a = dict(zip(m.slice, m.a_bps))
        self.b = dict(zip(m.slice, m.b_bps))
        self.x_max = dict(zip(m.slice, m.x_max))

    def demand(self, slice_: str, lam, kappa: float | None = None):
        """RBGs needed to carry load lam (scalar or array) with safety factor kappa."""
        k = KAPPA[slice_] if kappa is None else kappa
        x = np.ceil((k * np.asarray(lam, dtype=float) - self.a[slice_]) / self.b[slice_])
        return np.maximum(X_MIN, x).astype(int)


DEFAULT_SLA_MODEL = Path(__file__).resolve().parent.parent / "results/sla_capacity/sla_capacity.csv"


def isotonic(y) -> np.ndarray:
    """Least-squares non-decreasing fit of y (pool adjacent violators)."""
    blocks = []  # [mean, weight]
    for v in np.asarray(y, dtype=float):
        blocks.append([v, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            (m2, w2), (m1, w1) = blocks[-2], blocks.pop()
            blocks[-1] = [(m2 * w2 + m1 * w1) / (w1 + w2), w1 + w2]
    return np.concatenate([np.full(int(w), m) for m, w in blocks])


class SlaCapacityModel:
    """Per-seed SLA capacity c(x) measured by tools/measure_sla_capacity.py: the largest Poisson
    load that quota x carries within the SLA.

    The measured points are not monotone in x: a background slice whose RBG block falls into a
    fade gets ~10 % NACKs, and every HARQ retransmission takes whole slots from all slices
    (5G-LENA default), so c(x) of the target slice dips for some quotas. fit="isotonic"
    (default) replaces the points by their least-squares non-decreasing fit; fit="envelope"
    takes the running maximum (optimistic). Between quotas c is interpolated linearly (from
    (0, 0) below the smallest one); above the largest one it is extrapolated with the slope of
    a straight-line fit through all points.
    The safety margin is already in c, so kappa defaults to 1."""

    def __init__(self, seed: int, path: Path = DEFAULT_SLA_MODEL, fit: str = "isotonic"):
        m = pd.read_csv(path)
        m = m[m.seed == seed].sort_values("x")
        if m.empty:
            raise ValueError(f"no SLA capacity for seed {seed} in {path}")
        self.seed = seed
        self.curve, self.slope = {}, {}
        for s, g in m.groupby("slice"):
            x, c = g.x.to_numpy(float), g.c_bps.to_numpy(float)
            c = isotonic(c) if fit == "isotonic" else np.maximum.accumulate(c)
            # (0, 0) anchors the interpolation below the smallest measured quota
            self.curve[s] = (np.concatenate([[0.0], x]), np.concatenate([[0.0], c]))
            self.slope[s] = max(np.polyfit(x, g.c_bps.to_numpy(float), 1)[0], 0.0)
        self.x_max = {s: int(xs[-1]) for s, (xs, _) in self.curve.items()}

    def capacity(self, slice_: str, x):
        xs, cs = self.curve[slice_]
        x = np.asarray(x, dtype=float)
        return np.where(x <= xs[-1], np.interp(x, xs, cs), cs[-1] + self.slope[slice_] * (x - xs[-1]))

    def demand(self, slice_: str, lam, kappa: float = 1.0):
        """Smallest integer quota whose SLA capacity covers kappa * lam."""
        lam = kappa * np.asarray(lam, dtype=float)
        grid = np.arange(X_MIN, 4 * NUM_RBG + 1)
        caps = self.capacity(slice_, grid)
        idx = np.searchsorted(caps, lam, side="left")
        return grid[np.minimum(idx, len(grid) - 1)].astype(int)


def share_cell(demand: dict, num_rbg: int = NUM_RBG) -> dict:
    """Quotas for one epoch from per-slice demands (dict slice -> RBGs)."""
    if sum(demand.values()) <= num_rbg:
        return dict(demand)
    extra = {s: demand[s] - X_MIN for s in SLICES}
    spare = num_rbg - X_MIN * len(SLICES)
    total = sum(extra.values())
    exact = {s: spare * extra[s] / total for s in SLICES}
    quota = {s: X_MIN + math.floor(exact[s]) for s in SLICES}
    left = num_rbg - sum(quota.values())
    for s in sorted(SLICES, key=lambda s: exact[s] - math.floor(exact[s]), reverse=True)[:left]:
        quota[s] += 1
    return quota


def share_spare(base: dict, extra: dict, num_rbg: int = NUM_RBG) -> dict:
    """Add the extra RBGs (safety margins) to the base quotas, using only the RBGs the base
    quotas leave idle: all of them if they fit, else the idle RBGs split in proportion to the
    extra (largest remainder). The base quotas are never reduced."""
    spare = num_rbg - sum(base.values())
    want = sum(extra.values())
    if want <= spare:
        return {s: base[s] + extra[s] for s in SLICES}
    exact = {s: spare * extra[s] / want for s in SLICES}
    add = {s: math.floor(exact[s]) for s in SLICES}
    left = spare - sum(add.values())
    for s in sorted(SLICES, key=lambda s: exact[s] - add[s], reverse=True)[:left]:
        add[s] += 1
    return {s: base[s] + add[s] for s in SLICES}


def allocate_robust(loads: pd.DataFrame, margin: dict, model, num_rbg: int = NUM_RBG) -> pd.DataFrame:
    """Robust quotas: the shared transfer function applied to the forecast (as in allocate),
    plus, from the RBGs left idle, the RBGs needed for the forecast + margin[slice] (bit/s)."""
    base = {s: model.demand(s, loads[s].values) for s in SLICES}
    high = {s: model.demand(s, loads[s].values + margin[s]) for s in SLICES}
    rows = []
    for t in range(len(loads)):
        b = share_cell({s: int(base[s][t]) for s in SLICES}, num_rbg)
        rows.append(share_spare(b, {s: max(int(high[s][t]) - b[s], 0) for s in SLICES}, num_rbg))
    out = pd.DataFrame(rows, columns=SLICES)
    out.insert(0, "epoch", loads["epoch"].values)
    return out


def allocate(loads: pd.DataFrame, model: CapacityModel, num_rbg: int = NUM_RBG) -> pd.DataFrame:
    """Quota table (epoch,embb,urllc,mmtc) from a per-epoch load estimate table."""
    demand = {s: model.demand(s, loads[s].values) for s in SLICES}
    rows = [share_cell({s: int(demand[s][t]) for s in SLICES}, num_rbg) for t in range(len(loads))]
    out = pd.DataFrame(rows, columns=SLICES)
    out.insert(0, "epoch", loads["epoch"].values)
    return out
