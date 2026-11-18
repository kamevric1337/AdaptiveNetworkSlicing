#!/usr/bin/env python3
"""Generate per-epoch offered-load traces for the slicing scenario.

Load of slice i in epoch t (bit/s), clipped at 0:

    lambda_i(t) = mean_i * (1 + amp_i * sin(2*pi*t/period_i + phase_i))   periodic
                + burst_i(t)                                              random bursts
                + mean_i * ar_i(t)                                        AR(1) noise

Each component has its own random stream, derived from (seed, slice, component), so turning a
component on or off never changes the others; this is what lets us tune how hard the trace is
to predict in a controlled way.

Output CSV: epoch,embb,urllc,mmtc  (read by slicing-scenario --trace).
With --components, a second CSV with every component per slice is written next to it.

Example:
    python tools/traffic_trace.py --epochs 600 --seed 1 -o results/traces/base_s1.csv
    python tools/traffic_trace.py --epochs 600 --seed 1 --no-bursts -o results/traces/nob_s1.csv
"""

import argparse
import copy
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

SLICES = ["embb", "urllc", "mmtc"]
COMPONENTS = ["periodic", "bursts", "ar"]

# Rates in bit/s, durations in epochs. Calibrated on 2026-11-14 against the per-seed SLA
# capacity models (isotonic fit, CSI-RS + CSI-IM link adaptation, in-block HARQ retx;
# tools/calibrate_traffic.py) of the main seeds 1, 2, 3, 5, 6 so that the cell is overloaded
# only at peaks: mean demand 73-82 % of the cell, demand above the cell in 3-8 % of epochs
# (mean ~5 %, almost all during URLLC bursts). Earlier: 26/5(+10-14)/4.5 Mbit/s (2026-10-14,
# before the in-block HARQ fix raised the small-quota capacities); 20/4(+8-12)/3 Mbit/s
# (2026-10-13, wideband-CQI models); the original ProjectIdea 5.3 values (eMBB 40, URLLC 4
# with bursts of +10-16, mMTC 1 Mbit/s).
DEFAULT_CONFIG = {
    "embb": {
        "mean": 31e6,
        "periodic": {"amp": 0.4, "period": 300, "phase": 0.0},
        "bursts": {"rate": 0.0, "duration": [3, 10], "height": [0.0, 0.0]},
        "ar": {"phi": 0.9, "sigma": 0.05},
    },
    "urllc": {
        "mean": 6e6,
        "periodic": {"amp": 0.3, "period": 300, "phase": 2 * math.pi / 3},
        "bursts": {"rate": 0.02, "duration": [3, 10], "height": [12e6, 17e6]},
        "ar": {"phi": 0.9, "sigma": 0.05},
    },
    "mmtc": {
        "mean": 5.4e6,
        "periodic": {"amp": 0.3, "period": 300, "phase": 4 * math.pi / 3},
        "bursts": {"rate": 0.0, "duration": [3, 10], "height": [0.0, 0.0]},
        "ar": {"phi": 0.9, "sigma": 0.05},
    },
}


def component_rng(seed: int, slice_idx: int, comp: str) -> np.random.Generator:
    """Independent generator for one (slice, component) pair."""
    return np.random.default_rng([seed, slice_idx, COMPONENTS.index(comp)])


def periodic(cfg: dict, mean: float, t: np.ndarray) -> np.ndarray:
    return mean * (1 + cfg["amp"] * np.sin(2 * np.pi * t / cfg["period"] + cfg["phase"]))


def bursts(cfg: dict, n: int, rng: np.random.Generator) -> np.ndarray:
    """Bursts start as a Bernoulli(rate) process per epoch; each lasts a uniform integer
    number of epochs in [dmin, dmax] and adds a uniform height in [hmin, hmax] (bit/s).
    Bursts do not overlap: a start during an active burst is ignored."""
    out = np.zeros(n)
    # Draw every random number regardless of 'rate' so the stream layout is fixed.
    starts = rng.random(n) < cfg["rate"]
    durations = rng.integers(cfg["duration"][0], cfg["duration"][1] + 1, size=n)
    heights = rng.uniform(cfg["height"][0], cfg["height"][1], size=n)
    busy_until = 0
    for t in np.flatnonzero(starts):
        if t >= busy_until:
            out[t : t + durations[t]] = heights[t]
            busy_until = t + durations[t]
    return out


def ar1(cfg: dict, n: int, rng: np.random.Generator) -> np.ndarray:
    """Stationary AR(1) with marginal std 'sigma' (relative to the slice mean)."""
    phi, sigma = cfg["phi"], cfg["sigma"]
    eps = rng.standard_normal(n)
    x = np.empty(n)
    x[0] = sigma * eps[0]
    innov = sigma * math.sqrt(1 - phi**2)
    for t in range(1, n):
        x[t] = phi * x[t - 1] + innov * eps[t]
    return x


def generate(config: dict, epochs: int, seed: int, enabled: set) -> pd.DataFrame:
    """Return a DataFrame with the total load and every component per slice."""
    t = np.arange(epochs)
    cols = {"epoch": t}
    for i, s in enumerate(SLICES):
        c = config[s]
        mean = c["mean"]
        parts = {
            "periodic": periodic(c["periodic"], mean, t)
            if "periodic" in enabled
            else np.full(epochs, mean),
            "bursts": bursts(c["bursts"], epochs, component_rng(seed, i, "bursts")),
            "ar": mean * ar1(c["ar"], epochs, component_rng(seed, i, "ar")),
        }
        for comp in ("bursts", "ar"):
            if comp not in enabled:
                parts[comp] = np.zeros(epochs)
        for comp, v in parts.items():
            cols[f"{s}_{comp}"] = v
        cols[s] = np.clip(sum(parts.values()), 0, None)
    return pd.DataFrame(cols)


def deep_update(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        out[k] = deep_update(out[k], v) if isinstance(v, dict) and k in out else v
    return out


# Named traffic scenarios (2026-11-16). "slow": DEFAULT_CONFIG; one-step forecasts barely beat
# the last value (tools/forecast.py). "fast": the same traffic with a 60-epoch period, so the
# sinusoid moves more per epoch than the Poisson noise and a forecaster (ARIMA) has an edge
# over the last value; same overload level (~5.5 % of epochs).
SCENARIOS = {
    "slow": DEFAULT_CONFIG,
    "fast": deep_update(DEFAULT_CONFIG, {s: {"periodic": {"period": 60}} for s in SLICES}),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--epochs", type=int, default=600)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--config", type=Path, help="JSON file overriding parts of DEFAULT_CONFIG")
    p.add_argument("--no-periodic", action="store_true", help="replace the sinusoid by the mean")
    p.add_argument("--no-bursts", action="store_true")
    p.add_argument("--no-ar", action="store_true")
    p.add_argument("--components", action="store_true", help="also write <out>_components.csv")
    p.add_argument("--print-config", action="store_true", help="print the effective config and exit")
    p.add_argument("-o", "--out", type=Path, required=False, default=Path("trace.csv"))
    args = p.parse_args()

    config = DEFAULT_CONFIG
    if args.config:
        config = deep_update(config, json.loads(args.config.read_text()))
    if args.print_config:
        print(json.dumps(config, indent=2))
        return

    enabled = {c for c in COMPONENTS if not getattr(args, f"no_{c}")}
    df = generate(config, args.epochs, args.seed, enabled)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    df[["epoch", *SLICES]].to_csv(args.out, index=False, float_format="%.1f")
    if args.components:
        df.to_csv(args.out.with_name(args.out.stem + "_components.csv"), index=False, float_format="%.1f")

    summary = df[SLICES].describe().loc[["mean", "min", "max"]] / 1e6
    print(f"wrote {args.out} ({args.epochs} epochs, components: {sorted(enabled)})")
    print("Mbit/s:\n" + summary.round(2).to_string())


if __name__ == "__main__":
    main()
