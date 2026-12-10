#!/usr/bin/env python3
"""Sensitivity of the SLA result to the forecast error (RQ4: how accurate must a forecast be?).

Synthetic forecasts with a controlled error replace the real forecasters:

    forecast_i(t) = lambda_i(t) * (1 + bias + sigma * z_i(t)),   z ~ N(0, 1) iid

(lambda = true trace rate; sigma = relative random error, bias = systematic over/under
forecast). The forecast goes through the shared transfer function (allocation.allocate), as
for the predictive policy; sigma = bias = 0 is the oracle.

Simulating every (sigma, bias) point in ns-3 costs ~2.5 h per seed, so the sweep uses a
surrogate of the simulator, fitted on every finished policy run (static, oracle, reactive,
predictive, hybrid, robust; slow + fast; ~120k slice-epochs): the empirical violation rate
per slice and seed as a function of
    rb    capacity margin c_seed(quota) / lambda - 1, binned (SLA capacity model of the seed)
    endm  mMTC only: position of the last RBG of the mMTC block (block-position effect)
    blb   backlog carried over from earlier epochs, sum(lambda - c) clipped at 0, / lambda
with a fallback to fewer keys when a cell has < 30 epochs. Its accuracy is checked by leaving
one policy out (surrogate_check.txt) and against ns-3 runs of the synthetic policy
(tools/run_experiment.py --policy synthetic --sigma S [--bias B]), see --validate.

Output: results/sensitivity/{surrogate_check.txt, sweep.csv, summary.txt, *.png}

Example:
    .venv/bin/python tools/sensitivity.py             # check surrogate, sweep, plots
    .venv/bin/python tools/sensitivity.py --validate  # + compare with synthetic ns-3 runs
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

import allocation as al
import sla

ROOT = Path(__file__).resolve().parent.parent / "results"
OUT = ROOT / "sensitivity"
SCENARIO_DIRS = {"slow": ROOT / "experiments", "fast": ROOT / "experiments_fast"}
SEEDS = [1, 2, 3, 5, 6]
ERROR_SEED = 777
RHO_BINS = [-np.inf, -.3, -.2, -.12, -.06, -.03, 0, .03, .06, .12, .2, .4, np.inf]
END_BINS = [0, 36, 40, 44, 48, 51, 54]
BACKLOG_BINS = [-1, 0.001, 0.05, 0.15, 0.4, np.inf]
KEYS = ["slice", "rb", "seed", "endm", "blb"]  # fallback drops from the right: keep the margin bin
MIN_CELL = 30


# ---------------------------------------------------------------- synthetic forecast

def synthetic_loads(trace: pd.DataFrame, seed: int, sigma: float, bias: float = 0.0,
                    rep: int = 0, only: str | None = None) -> pd.DataFrame:
    """Forecast = lambda * (1 + bias + sigma * z); only = a slice name puts the error on that
    slice alone (the others get lambda). rep selects an independent error draw (ns-3 uses 0)."""
    out = {"epoch": trace.epoch.values}
    for i, s in enumerate(al.SLICES):
        lam = trace[s].to_numpy(float)
        if only not in (None, "all", s):
            out[s] = lam
            continue
        z = np.random.default_rng([seed, ERROR_SEED, i, rep]).standard_normal(len(lam))
        out[s] = np.maximum(lam * (1 + bias + sigma * z), 0.0)
    return pd.DataFrame(out)


# ---------------------------------------------------------------- surrogate

def features(trace: pd.DataFrame, quota: pd.DataFrame, model: al.SlaCapacityModel) -> pd.DataFrame:
    """Surrogate keys of every slice-epoch of one run (trace and quota indexed by epoch)."""
    rows = []
    end_mmtc = (quota.embb + quota.urllc + quota.mmtc).to_numpy() - 1
    for s in al.SLICES:
        lam = trace[s].to_numpy(float)
        cap = model.capacity(s, quota[s].to_numpy(float))
        backlog = np.zeros(len(lam))
        for t in range(1, len(lam)):
            backlog[t] = max(0.0, backlog[t - 1] + lam[t - 1] - cap[t - 1])
        rows.append(pd.DataFrame({
            "epoch": trace.index.values, "slice": s, "seed": model.seed,
            "rb": pd.cut(cap / lam - 1, RHO_BINS, labels=False),
            "endm": pd.cut(end_mmtc, END_BINS, right=False, labels=False) if s == "mmtc" else -1,
            "blb": pd.cut(backlog / lam, BACKLOG_BINS, labels=False),
            "quota": quota[s].values, "demand": model.demand(s, lam),
        }))
    return pd.concat(rows, ignore_index=True)


def load_runs() -> pd.DataFrame:
    """Features and SLA violation of every finished policy run (epochs >= 1)."""
    models, rows = {}, []
    for scen, d in SCENARIO_DIRS.items():
        for run in sorted(d.iterdir()):
            f = run / f"{run.name}_epochs.csv"
            if not run.is_dir() or not f.exists() or not (run / "quota.csv").exists():
                continue
            policy, seed = run.name.rsplit("_s", 1)
            seed = int(seed)
            if seed not in SEEDS:
                continue
            model = models.setdefault(seed, al.SlaCapacityModel(seed))
            tr = pd.read_csv(run / "trace.csv").set_index("epoch")
            q = pd.read_csv(run / "quota.csv").set_index("epoch")
            x = features(tr, q, model)
            v = sla.evaluate(pd.read_csv(f))[["epoch", "slice", "violation"]]
            x = x.merge(v, on=["epoch", "slice"]).assign(scenario=scen, policy=policy)
            rows.append(x[x.epoch >= 1])
    df = pd.concat(rows, ignore_index=True)
    df["violation"] = df.violation.astype(float)
    return df


class Surrogate:
    """Empirical P(violation | keys) with fallback to shorter key prefixes."""

    def __init__(self, runs: pd.DataFrame):
        self.tables = []
        for k in range(len(KEYS), 0, -1):
            t = runs.groupby(KEYS[:k]).violation.agg(["mean", "size"])
            self.tables.append((KEYS[:k], t[t["size"] >= MIN_CELL]["mean"].rename("p")))

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        p = pd.Series(np.nan, index=x.index)
        for keys, t in self.tables:
            if not p.isna().any():
                break
            p = p.fillna(x.join(t, on=keys).p)
        return p.to_numpy()


def check_surrogate(runs: pd.DataFrame) -> pd.DataFrame:
    """Leave one policy out: fit on the others, predict the mean violation of the left-out one."""
    res = []
    for pol in runs.policy.unique():
        if pol == "static":  # kept for fitting only (its errors are far outside the sweep)
            continue
        te = runs[runs.policy == pol]
        pred = Surrogate(runs[runs.policy != pol]).predict(te)
        g = te.assign(pred=pred).groupby(["scenario", "slice"])[["violation", "pred"]].mean() * 100
        res.append(g.assign(policy=pol).reset_index())
    r = pd.concat(res, ignore_index=True)
    r["err"] = r.pred - r.violation
    return r


# ---------------------------------------------------------------- sweep

def run_sweep(sur: Surrogate, sigmas, biases, onlies, reps) -> pd.DataFrame:
    from traffic_trace import SCENARIOS, COMPONENTS, generate

    rows = []
    for scen in SCENARIO_DIRS:
        for seed in SEEDS:
            model = al.SlaCapacityModel(seed)
            trace = generate(SCENARIOS[scen], 600, seed, set(COMPONENTS))
            tr = trace.set_index("epoch")
            for only in onlies:
                for sigma in sigmas:
                    for bias in biases:
                        if only != "all" and bias != 0:
                            continue
                        for rep in range(reps if sigma > 0 else 1):
                            loads = synthetic_loads(trace, seed, sigma, bias, rep, only)
                            q = al.allocate(loads, model).set_index("epoch")
                            x = features(tr, q, model)
                            x = x[x.epoch >= 1].assign(p=lambda d: sur.predict(d))
                            x["over"] = np.maximum(x.quota - x.demand, 0)
                            x["short"] = np.maximum(x.demand - x.quota, 0)
                            g = x.groupby("slice")[["p", "over", "short"]].mean()
                            for s, r in g.iterrows():
                                rows.append({"scenario": scen, "seed": seed, "only": only, "sigma": sigma,
                                             "bias": bias, "rep": rep, "slice": s, "viol": r.p,
                                             "over_rbg": r.over, "short_rbg": r.short})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- real forecasters on the curve

def real_errors() -> pd.DataFrame:
    """Relative error (forecast / lambda - 1, epochs >= 10) of the real forecasters behind the
    reactive (naive), predictive (arima) and predictive-hybrid policies."""
    import forecast as fc
    from traffic_trace import SCENARIOS, COMPONENTS, generate

    rows = []
    for scen in SCENARIO_DIRS:
        f = fc.forecasters(fc.Arima(SCENARIOS[scen], set(COMPONENTS), 600))
        for seed in SEEDS:
            tr = generate(SCENARIOS[scen], 600, seed, set(COMPONENTS))
            obs = fc.observed(tr, seed, source="sim", root=fc.experiments_root(scen))
            for name, pol in (("naive", "reactive"), ("arima", "predictive"), ("hybrid", "predictive-hybrid")):
                for s in al.SLICES:
                    e = (f[name](obs[s].to_numpy(float), s) / tr[s].to_numpy(float) - 1)[10:]
                    rows.append({"scenario": scen, "seed": seed, "policy": pol, "slice": s,
                                 "bias": np.nanmean(e), "sigma": np.nanstd(e),
                                 "robust_sigma": 1.4826 * np.nanmedian(np.abs(e - np.nanmedian(e)))})
    return pd.DataFrame(rows)


def equivalent_sigma(curve: pd.Series, viol: float) -> float:
    """sigma at which the (no-bias) synthetic curve reaches the given violation rate."""
    y = np.maximum.accumulate(curve.to_numpy())
    if viol <= y[0]:
        return 0.0
    return float(np.interp(viol, y, curve.index.to_numpy())) if viol <= y[-1] else np.inf


def mapping(runs: pd.DataFrame, sweep: pd.DataFrame, err: pd.DataFrame) -> pd.DataFrame:
    """Real policies: simulated violation, measured error, equivalent synthetic sigma."""
    curve = sweep[(sweep.only == "all") & (sweep.bias == 0)].groupby(["scenario", "slice", "sigma"]).viol.mean()
    sim = runs.groupby(["scenario", "policy", "slice"]).violation.mean()
    e = err.groupby(["scenario", "policy", "slice"])[["bias", "sigma", "robust_sigma"]].mean()
    out = e.join(sim.rename("viol_ns3")).reset_index()
    out["sigma_eq"] = [equivalent_sigma(curve.loc[r.scenario, r.slice], r.viol_ns3) for r in out.itertuples()]
    return out


def required_bias(sweep: pd.DataFrame, tol: float = 0.01, slices=("embb", "urllc")) -> pd.DataFrame:
    """Per sigma: smallest bias (forecast inflation) that keeps the given slices within tol of
    the error-free (oracle) violation rate, the RBGs it over-provisions and the violation of
    every slice there. mMTC is left out of the condition: a larger margin moves its block up the
    band (block-position effect), so no bias brings it back for sigma >= 10 %."""
    a = sweep[sweep.only == "all"].groupby(["scenario", "sigma", "bias", "slice"]).viol.mean().unstack("slice")
    cost = sweep[sweep.only == "all"].groupby(["scenario", "sigma", "bias", "seed", "rep"]).over_rbg.sum() \
        .groupby(["scenario", "sigma", "bias"]).mean()
    rows = []
    for scen in SCENARIO_DIRS:
        ref = a.loc[(scen, 0.0, 0.0)]
        for sigma in a.loc[scen].index.get_level_values(0).unique():
            ok = [b for b in a.loc[(scen, sigma)].index
                  if b >= 0 and (a.loc[(scen, sigma, b)][list(slices)] <= ref[list(slices)] + tol).all()]
            b = min(ok) if ok else np.nan
            r = {"scenario": scen, "sigma": sigma, "bias": b, "over_rbg": cost.get((scen, sigma, b), np.nan)}
            if ok:
                r.update({f"viol_{s}": 100 * a.loc[(scen, sigma, b), s] for s in al.SLICES})
            rows.append(r)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- validation with ns-3 runs

def validation(runs: pd.DataFrame, sweep: pd.DataFrame) -> pd.DataFrame:
    """Simulated synthetic-* runs (ns-3) next to the surrogate prediction for the same draw."""
    sim = runs[runs.policy.str.startswith("synthetic")]
    if sim.empty:
        return pd.DataFrame()
    sim = sim.groupby(["scenario", "policy", "slice"]).violation.mean().mul(100).rename("ns3").reset_index()
    tag = sweep.assign(policy=[synthetic_tag(s, b) for s, b in zip(sweep.sigma, sweep.bias)])
    tag = tag[(tag.only == "all") & (tag.rep == 0)]
    pred = tag.groupby(["scenario", "policy", "slice"]).viol.mean().mul(100).rename("surrogate").reset_index()
    return sim.merge(pred, on=["scenario", "policy", "slice"], how="left")


def synthetic_tag(sigma: float, bias: float = 0.0) -> str:
    tag = f"synthetic-s{round(100 * sigma)}"
    return tag + (f"-b{round(100 * bias):+d}" if bias else "")


# ---------------------------------------------------------------- plots

def plot(sweep: pd.DataFrame, val: pd.DataFrame):
    import matplotlib.pyplot as plt

    ink, muted, grid = "#1f1f1f", "#6b6b6b", "#e6e6e6"
    colors = {"embb": "#2a78d6", "urllc": "#e07b39", "mmtc": "#2e9e6a"}
    names = {"embb": "eMBB", "urllc": "URLLC", "mmtc": "mMTC"}

    # 1) violation vs sigma, no bias, error on all slices
    base = sweep[(sweep.only == "all") & (sweep.bias == 0)]
    m = base.groupby(["scenario", "slice", "sigma"]).viol.mean().mul(100)
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8), dpi=200, sharey=True)
    for ax, scen in zip(axes, ["slow", "fast"]):
        for s in al.SLICES:
            y = m.loc[scen, s]
            ax.plot(100 * y.index, y.values, color=colors[s], lw=2, marker="o", ms=4)
            ax.annotate(names[s], (100 * y.index[-1], y.values[-1]), xytext=(4, 0),
                        textcoords="offset points", va="center", color=ink, fontsize=9)
            if not val.empty:
                v = val[(val.scenario == scen) & (val.slice == s) & ~val.policy.str.contains("-b")]
                xs = [int(p.split("-s")[1]) for p in v.policy]
                ax.scatter(xs, v.ns3, color=colors[s], marker="D", s=40, edgecolor="white", zorder=5)
        ax.set_title(f"Kịch bản {'chậm' if scen == 'slow' else 'nhanh'}", color=ink, fontsize=11, loc="left")
        ax.set_xlabel("Sai số dự báo ngẫu nhiên σ (% của λ)", color=muted)
        ax.grid(color=grid, lw=0.8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(colors=muted)
    axes[0].set_ylabel("% epoch vi phạm SLA", color=muted)
    fig.suptitle("Độ nhạy theo sai số dự báo: dự báo = λ·(1 + σ·z), không lệch"
                 + ("  (◆ = ns-3)" if not val.empty else ""), x=0.01, ha="left", color=ink, fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "viol_vs_sigma.png")
    plt.close(fig)

    # 2) sigma x bias heatmap per slice (slow)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("b", ["#cce3fd", "#6aabf1", "#2370cd", "#0e3d7e"])
    hb = sweep[sweep.only == "all"].groupby(["scenario", "slice", "sigma", "bias"]).viol.mean().mul(100)
    for scen in ["slow", "fast"]:
        fig, axes = plt.subplots(1, 3, figsize=(12, 3.6), dpi=200)
        for ax, s in zip(axes, al.SLICES):
            t = hb.loc[scen, s].unstack("bias")
            im = ax.imshow(t.values, cmap=cmap, vmin=0, vmax=30, aspect="auto", origin="lower")
            for i in range(t.shape[0]):
                for j in range(t.shape[1]):
                    v = t.values[i, j]
                    ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=7,
                            color="white" if v > 15 else ink)
            ax.set_xticks(range(t.shape[1]), [f"{100 * b:+.0f}" for b in t.columns], fontsize=7)
            ax.set_yticks(range(t.shape[0]), [f"{100 * v:g}" for v in t.index], fontsize=7)
            ax.set_title(names[s], color=ink, fontsize=10, loc="left")
            ax.set_xlabel("Độ lệch dự báo (%)", color=muted, fontsize=8)
            ax.tick_params(length=0, colors=muted)
            for sp in ax.spines.values():
                sp.set_visible(False)
        axes[0].set_ylabel("σ (%)", color=muted)
        cb = fig.colorbar(im, ax=axes, fraction=0.02, pad=0.01)
        cb.set_label("% epoch vi phạm", color=muted)
        cb.outline.set_visible(False)
        fig.suptitle(f"Vi phạm SLA theo sai số ngẫu nhiên σ và độ lệch dự báo — kịch bản "
                     f"{'chậm' if scen == 'slow' else 'nhanh'}", x=0.01, y=1.04, ha="left", color=ink, fontsize=11)
        fig.savefig(OUT / f"sigma_bias_{scen}.png", bbox_inches="tight")
        plt.close(fig)


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sigmas", type=float, nargs="+", default=[0, .025, .05, .1, .15, .2, .3, .4])
    p.add_argument("--biases", type=float, nargs="+", default=[-.2, -.1, -.05, 0, .05, .1, .15, .2, .3, .4, .5])
    p.add_argument("--reps", type=int, default=3, help="independent error draws per point")
    p.add_argument("--validate", action="store_true", help="compare with synthetic ns-3 runs")
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option("display.width", 200)

    runs = load_runs()
    fit = runs[~runs.policy.str.startswith("synthetic")]
    chk = check_surrogate(fit)
    with open(OUT / "surrogate_check.txt", "w") as f:
        f.write("Leave-one-policy-out check of the surrogate: predicted - simulated violation "
                "(percentage points)\n\n")
        f.write(chk.pivot_table(index="policy", columns=["scenario", "slice"], values="err").round(1).to_string())
        f.write(f"\n\nMAE {chk.err.abs().mean():.2f} pp, max {chk.err.abs().max():.2f} pp\n\n")
        f.write(chk.pivot_table(index="policy", columns=["scenario", "slice"],
                                values=["violation", "pred"]).round(1).to_string())
    print(f"surrogate LOPO: MAE {chk.err.abs().mean():.2f} pp, max {chk.err.abs().max():.2f} pp", flush=True)

    sweep = run_sweep(Surrogate(fit), args.sigmas, args.biases, ["all", *al.SLICES], args.reps)
    sweep.to_csv(OUT / "sweep.csv", index=False)
    val = validation(runs, sweep) if args.validate else pd.DataFrame()
    mp = mapping(fit, sweep, real_errors())
    mp.to_csv(OUT / "real_forecasters.csv", index=False)
    rq = required_bias(sweep)

    a = sweep[sweep.only == "all"]
    with open(OUT / "summary.txt", "w") as f:
        f.write("% epochs violating the SLA (surrogate), mean over seeds and error draws\n\n")
        f.write("== random error sigma, no bias, error on every slice\n")
        f.write((a[a.bias == 0].pivot_table(index="sigma", columns=["scenario", "slice"], values="viol") * 100)
                .round(1).to_string())
        f.write("\n\n== over-provisioned / missing RBG per epoch (sum over slices), no bias\n")
        rb = a[a.bias == 0].groupby(["scenario", "sigma", "seed", "rep"])[["over_rbg", "short_rbg"]].sum()
        f.write(rb.groupby(["scenario", "sigma"]).mean().unstack(0).round(2).to_string())
        f.write("\n\n== error on one slice only (others exact), no bias: violation of that slice\n")
        one = sweep[(sweep.only != "all") & (sweep.only == sweep.slice)]
        f.write((one.pivot_table(index="sigma", columns=["scenario", "slice"], values="viol") * 100).round(1).to_string())
        f.write("\n\n== sigma x bias (error on every slice)\n")
        for scen in SCENARIO_DIRS:
            for s in al.SLICES:
                t = a[(a.scenario == scen) & (a.slice == s)].pivot_table(index="sigma", columns="bias", values="viol")
                f.write(f"\n-- {scen} {s}\n{(100 * t).round(1).to_string()}\n")
        f.write("\n== real forecasters: measured relative error (%) and the synthetic sigma (%) that "
                "gives the same simulated violation (no bias)\n")
        m = mp.set_index(["scenario", "policy", "slice"])
        m = m.assign(viol_ns3=100 * m.viol_ns3, bias=100 * m.bias, sigma=100 * m.sigma,
                     robust_sigma=100 * m.robust_sigma, sigma_eq=100 * m.sigma_eq)
        f.write(m[["viol_ns3", "bias", "sigma", "robust_sigma", "sigma_eq"]].round(1).unstack("slice").to_string())
        f.write("\n\n== smallest bias (forecast inflation) keeping eMBB and URLLC within 1 pp of "
                "sigma = 0, over-provisioned RBG per epoch (sum over slices) and violation (%) there\n")
        f.write(rq.set_index(["scenario", "sigma"]).round(2).to_string())
        f.write("\n")
        if not val.empty:
            f.write("\n== ns-3 runs of the synthetic policy vs surrogate (same error draw)\n")
            f.write(val.pivot_table(index=["scenario", "policy"], columns="slice",
                                    values=["ns3", "surrogate"]).round(1).to_string())
    plot(sweep, val)
    print((OUT / "summary.txt").read_text())


if __name__ == "__main__":
    main()
