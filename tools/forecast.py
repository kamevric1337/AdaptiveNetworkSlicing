#!/usr/bin/env python3
"""One-step-ahead traffic forecasters and their evaluation (week 2; inputs of RQ2-RQ5).

What is predicted: the Poisson rate lambda_i(t) of the trace (bit/s) in epoch t, because the
SLA capacity c(x) and the oracle are defined against that rate.
What is observed: the measured load y_i(t) = bits generated in epoch t (gen_bits of the
simulator; with a 1 s epoch this is bit/s). The forecast for epoch t may only use y(0..t-1).
The generated traffic does not depend on the allocation policy (same seed, same trace), so
y is read from the static runs in results/experiments (experiments_<scenario> for
the other traffic scenarios); without them (or for traces with other
components) it is drawn as Poisson packet counts, like the simulator's TracePoissonClient.

Forecasters (one value per epoch, nan when there is no history yet):
    naive        y(t-1)  -> the input of the reactive policy
    ma<w>        mean of the last w observations
    ema<a>       exponential moving average with smoothing a
    holt         Holt's linear trend (double exponential smoothing)
    arima        ARIMA(p,d,q) chosen by AIC on separate training traces (trace seeds 101-103,
                 same scenario), parameters frozen and applied to the test series (no refit)
    hybrid       ARIMA for eMBB and mMTC, naive for URLLC

Metrics, per slice, over epochs >= --warmup:
    mae, rmse (Mbit/s), mape (%)  error of the forecast against lambda(t)
    *_burst / onset               URLLC epochs inside a burst / first epoch of a burst
    under        fraction of epochs where the transfer function gives fewer RBGs than for lambda
    short, excess mean RBG below / above the demand for lambda (SLA capacity model of the seed)
MAE/RMSE are side information; the final measure is the SLA result of the simulated policy.

Example:
    .venv/bin/python tools/forecast.py                        # slow traffic, seeds 1 2 3 5 6
    .venv/bin/python tools/forecast.py --scenario fast
    .venv/bin/python tools/forecast.py --scenarios            # predictability per component
"""

import argparse
import itertools
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

import allocation as al
import traffic_trace as tt

PKT_BYTES = {"embb": 1400, "urllc": 200, "mmtc": 100}
EXPERIMENTS = Path(__file__).resolve().parent.parent / "results/experiments"
TRAIN_SEEDS = [101, 102, 103]
ARIMA_ORDERS = [(1, 0, 0), (2, 0, 0), (1, 0, 1), (2, 0, 1), (0, 1, 1), (1, 1, 1), (2, 1, 1)]


# ---------------------------------------------------------------- observations

def experiments_root(scenario: str) -> Path:
    """Directory of the policy runs of a traffic scenario."""
    return EXPERIMENTS if scenario == "slow" else EXPERIMENTS.with_name(f"experiments_{scenario}")


def poisson_obs(rate: np.ndarray, slice_: str, rng: np.random.Generator) -> np.ndarray:
    """Bits generated in 1 s epochs by a Poisson packet stream of the given rate (bit/s)."""
    bits = 8 * PKT_BYTES[slice_]
    return rng.poisson(np.asarray(rate) / bits) * float(bits)


def observed(trace: pd.DataFrame, seed: int, source: str = "auto", root: Path = EXPERIMENTS) -> pd.DataFrame:
    """Measured load per epoch and slice: gen_bits of the static run in root if available,
    else Poisson draws."""
    f = root / f"static_s{seed}" / f"static_s{seed}_epochs.csv"
    if source in ("auto", "sim") and f.exists():
        d = pd.read_csv(f).pivot(index="epoch", columns="slice", values="gen_bits")
        if len(d) == len(trace):
            return d[al.SLICES].reset_index()
    if source == "sim":
        raise FileNotFoundError(f"no simulator run with {len(trace)} epochs at {f}")
    rng = np.random.default_rng([seed, 999])
    return pd.DataFrame({"epoch": trace.epoch, **{s: poisson_obs(trace[s].values, s, rng) for s in al.SLICES}})


# ---------------------------------------------------------------- forecasters

def naive(y):
    out = np.full(len(y), np.nan)
    out[1:] = y[:-1]
    return out


def moving_average(y, w: int):
    s = pd.Series(y).rolling(w, min_periods=1).mean().to_numpy()
    return naive(s)


def ema(y, alpha: float):
    s = pd.Series(y).ewm(alpha=alpha, adjust=False).mean().to_numpy()
    return naive(s)


def holt(y, alpha: float = 0.5, beta: float = 0.1):
    out = np.full(len(y), np.nan)
    level, trend = y[0], 0.0
    for t in range(1, len(y)):
        out[t] = level + trend
        prev = level
        level = alpha * y[t] + (1 - alpha) * (level + trend)
        trend = beta * (level - prev) + (1 - beta) * trend
    return out


class Arima:
    """ARIMA per slice, order by AIC on training traces, parameters frozen for the test."""

    def __init__(self, config: dict, enabled: set, epochs: int):
        from statsmodels.tsa.arima.model import ARIMA

        self._ARIMA = ARIMA
        self.fits, self.orders = {}, {}
        train = {s: [] for s in al.SLICES}
        for seed in TRAIN_SEEDS:
            tr = tt.generate(config, epochs, seed, enabled)
            obs = observed(tr, seed, source="poisson")
            for s in al.SLICES:
                train[s].append(obs[s].to_numpy() / 1e6)
        for s in al.SLICES:
            best = None
            for order in ARIMA_ORDERS:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    trend = "c" if order[1] == 0 else "n"
                    res = ARIMA(train[s][0], order=order, trend=trend).fit()
                    # score on every training trace with the parameters of the first
                    aic = sum(ARIMA(y, order=order, trend=trend).filter(res.params).aic for y in train[s])
                if best is None or aic < best[0]:
                    best = (aic, order, trend, res.params)
            _, self.orders[s], trend, params = best
            self.fits[s] = (self.orders[s], trend, params)

    def __call__(self, y, slice_: str):
        order, trend, params = self.fits[slice_]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            res = self._ARIMA(y / 1e6, order=order, trend=trend).filter(params)
        # fittedvalues[t] is the one-step prediction from y[0..t-1]
        out = res.fittedvalues * 1e6
        if order[1] > 0:
            out[0] = np.nan  # differenced model has no prediction for the first epoch
        return out


def forecasters(arima: Arima | None) -> dict:
    f = {"naive": lambda y, s: naive(y)}
    f.update({f"ma{w}": (lambda w: lambda y, s: moving_average(y, w))(w) for w in (3, 5, 10)})
    f.update({f"ema{a}": (lambda a: lambda y, s: ema(y, a))(a) for a in (0.3, 0.5, 0.8)})
    f["holt"] = lambda y, s: holt(y)
    if arima is not None:
        f["arima"] = arima
        # per slice: ARIMA where the load is smooth, last value for URLLC, whose step-like
        # bursts make ARIMA overshoot after every burst (results/forecast, 2026-11-16)
        f["hybrid"] = lambda y, s: naive(y) if s == "urllc" else arima(y, s)
    return f


def margins(config: dict, f, q: float, epochs: int, warmup: int = 10) -> dict:
    """Safety margin per slice (bit/s, >= 0): the q-quantile of the one-step error
    lambda(t) - forecast(t) of forecaster f on the training traces (TRAIN_SEEDS, Poisson
    observations), so the test seeds are never used to set it."""
    res = {s: [] for s in al.SLICES}
    for seed in TRAIN_SEEDS:
        tr = tt.generate(config, epochs, seed, set(tt.COMPONENTS))
        obs = observed(tr, seed, source="poisson")
        for s in al.SLICES:
            res[s].append((tr[s].to_numpy() - f(obs[s].to_numpy(float), s))[warmup:])
    return {s: max(float(np.nanquantile(np.concatenate(v), q)), 0.0) for s, v in res.items()}


# ---------------------------------------------------------------- evaluation

def evaluate(trace: pd.DataFrame, obs: pd.DataFrame, seed: int, fcs: dict, warmup: int,
             model: al.SlaCapacityModel | None) -> list[dict]:
    rows = []
    burst = trace["urllc_bursts"].to_numpy() > 0 if "urllc_bursts" in trace else np.zeros(len(trace), bool)
    onset = burst & ~np.r_[False, burst[:-1]]
    keep = np.arange(len(trace)) >= warmup
    for s in al.SLICES:
        lam, y = trace[s].to_numpy(), obs[s].to_numpy(float)
        dem_true = model.demand(s, lam) if model else None
        for name, f in {"oracle": None, **fcs}.items():
            yhat = lam.copy() if f is None else f(y, s)
            err = yhat - lam
            row = {"seed": seed, "slice": s, "method": name}
            for tag, m in (("", keep), ("_burst", keep & burst), ("_onset", keep & onset)):
                if s != "urllc" and tag:
                    continue
                e = err[m]
                row[f"mae{tag}"] = np.nanmean(np.abs(e)) / 1e6 if m.any() else np.nan
                if not tag:
                    row["rmse"] = np.sqrt(np.nanmean(e**2)) / 1e6
                    row["mape"] = 100 * np.nanmean(np.abs(e) / lam[m])
                    row["bias"] = np.nanmean(e) / 1e6
            if model:
                dem = model.demand(s, np.nan_to_num(yhat[keep], nan=0.0))
                diff = dem - dem_true[keep]
                row.update({"under": np.mean(diff < 0), "short": np.mean(np.maximum(-diff, 0)),
                            "excess": np.mean(np.maximum(diff, 0))})
            rows.append(row)
    return rows


SCENARIOS = {
    "periodic": {"periodic"},
    "periodic+ar": {"periodic", "ar"},
    "periodic+bursts": {"periodic", "bursts"},
    "all": set(tt.COMPONENTS),
}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenario", choices=list(tt.SCENARIOS), default="slow", help="traffic scenario")
    p.add_argument("--root", type=Path, help="static runs of the scenario (default: results/experiments, "
                   "results/experiments_<scenario> for other scenarios)")
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 5, 6])
    p.add_argument("--epochs", type=int, default=600)
    p.add_argument("--warmup", type=int, default=10, help="initial epochs left out of the metrics")
    p.add_argument("--source", choices=["auto", "sim", "poisson"], default="auto",
                   help="observations: simulator gen_bits (auto falls back to Poisson draws)")
    p.add_argument("--scenarios", action="store_true",
                   help="also evaluate traces with only some components (Poisson observations)")
    p.add_argument("--no-arima", action="store_true")
    p.add_argument("--out", type=Path, help="default: results/forecast/<scenario>")
    args = p.parse_args()
    config = tt.SCENARIOS[args.scenario]
    root = args.root or experiments_root(args.scenario)
    args.out = args.out or EXPERIMENTS.with_name("forecast") / args.scenario
    args.out.mkdir(parents=True, exist_ok=True)

    runs = [("main", set(tt.COMPONENTS), args.source)]
    if args.scenarios:
        runs += [(k, v, "poisson") for k, v in SCENARIOS.items()]
    rows = []
    for scen, enabled, source in runs:
        arima = None if args.no_arima else Arima(config, enabled, args.epochs)
        if arima:
            print(f"[{scen}] ARIMA orders: {arima.orders}", flush=True)
        fcs = forecasters(arima)
        for seed in args.seeds:
            trace = tt.generate(config, args.epochs, seed, enabled)
            obs = observed(trace, seed, source, root)
            model = al.SlaCapacityModel(seed)
            for r in evaluate(trace, obs, seed, fcs, args.warmup, model):
                rows.append({"traffic": args.scenario, "scenario": scen, **r})
    df = pd.DataFrame(rows)
    df.to_csv(args.out / "metrics.csv", index=False)

    pd.set_option("display.width", 200)
    order = list(dict.fromkeys(df.method))
    cols = ["mae", "rmse", "mape", "bias", "under", "short", "excess", "mae_burst", "mae_onset"]
    lines = []
    for scen, g in df.groupby("scenario", sort=False):
        m = g.groupby(["slice", "method"])[cols].mean().reindex(
            pd.MultiIndex.from_tuples(list(itertools.product(al.SLICES, order)))).dropna(how="all", axis=1)
        lines += [f"== {args.scenario} traffic, components {scen} (mean over seeds {args.seeds}; mae/rmse/bias Mbit/s, "
                  f"under = fraction of epochs, short/excess = RBG) ==", m.round(3).to_string(), ""]
    text = "\n".join(lines)
    (args.out / "summary.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
