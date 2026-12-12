#!/usr/bin/env python3
"""RQ5 (narrowed, offline): does a more complex, data-hungry forecaster beat the simple ones?

Complex forecasters, trained per traffic scenario and slice on many more training traces than
ARIMA gets (--train-seeds, default 101-120; ARIMA: 101-103), Poisson observations as in
forecast.Arima. Input: the last --lags observations, divided by the slice's nominal mean.
Target: the trace rate lambda(t) (the quantity every forecaster is scored against).
    ar<L>   ridge-regularised linear AR of order L (least squares)
    mlp     feed-forward net, 2 hidden layers (tanh), Adam, early stopping on 2 held-out
            training traces (numpy)
    lstm    one-layer LSTM, hidden 32, over the same lag window, same training/validation
            split (PyTorch, CPU, 2 threads)

Scored with forecast.evaluate on the test seeds (MAE, burst-onset MAE, RBG short/excess), next
to naive / ARIMA / hybrid. The SLA effect of each forecaster is estimated with the
sensitivity surrogate (tools/sensitivity.py; validated against ns-3 for eMBB and URLLC, it
underestimates mMTC when mMTC is under-provisioned) and, for the existing policies, compared
with the simulated result.

Outputs in results/rq5/: metrics.csv, summary.txt.

Example:
    .venv/bin/python tools/rq5_forecast.py
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

import allocation as al
import forecast as fc
import sensitivity as sens
import traffic_trace as tt

OUT = Path(__file__).resolve().parent.parent / "results/rq5"
NOMINAL = {s: tt.DEFAULT_CONFIG[s]["mean"] for s in al.SLICES}
TRAIN_SEEDS = list(range(101, 121))
LAGS = 20


def lag_matrix(y: np.ndarray, lags: int) -> np.ndarray:
    """Row t holds y[t-lags..t-1] (oldest first); rows t < lags are padded with y[0]."""
    pad = np.concatenate([np.full(lags, y[0]), y])
    return np.stack([pad[t:t + lags] for t in range(len(y))])


def training_set(config: dict, seeds: list[int], epochs: int, lags: int, s: str):
    xs, ys = [], []
    for seed in seeds:
        tr = tt.generate(config, epochs, seed, set(tt.COMPONENTS))
        obs = fc.observed(tr, seed, source="poisson")
        x = lag_matrix(obs[s].to_numpy(float) / NOMINAL[s], lags)
        xs.append(x[lags:])
        ys.append(tr[s].to_numpy(float)[lags:] / NOMINAL[s])
    return xs, ys


class Ridge:
    def __init__(self, lam: float = 1e-3):
        self.lam = lam

    def fit(self, x, y):
        xa = np.c_[x, np.ones(len(x))]
        self.w = np.linalg.solve(xa.T @ xa + self.lam * len(x) * np.eye(xa.shape[1]), xa.T @ y)
        return self

    def predict(self, x):
        return np.c_[x, np.ones(len(x))] @ self.w


class MLP:
    """Two tanh hidden layers, linear output, MSE loss, Adam, early stopping."""

    def __init__(self, hidden=(64, 32), lr=1e-3, epochs=300, batch=256, patience=25, seed=0):
        self.hidden, self.lr, self.epochs, self.batch, self.patience = hidden, lr, epochs, batch, patience
        self.rng = np.random.default_rng(seed)

    def _init(self, n_in):
        sizes = [n_in, *self.hidden, 1]
        self.p = []
        for a, b in zip(sizes[:-1], sizes[1:]):
            self.p += [self.rng.normal(0, np.sqrt(1 / a), (a, b)), np.zeros(b)]
        self.m = [np.zeros_like(w) for w in self.p]
        self.v = [np.zeros_like(w) for w in self.p]
        self.t = 0

    def _forward(self, x):
        acts = [x]
        h = x
        n = len(self.p) // 2
        for i in range(n):
            h = h @ self.p[2 * i] + self.p[2 * i + 1]
            if i < n - 1:
                h = np.tanh(h)
            acts.append(h)
        return acts

    def predict(self, x):
        return self._forward((x - self.mu) / self.sd)[-1][:, 0]

    def _step(self, x, y):
        acts = self._forward(x)
        n = len(self.p) // 2
        g = 2 * (acts[-1][:, 0] - y)[:, None] / len(y)
        grads = [None] * len(self.p)
        for i in range(n - 1, -1, -1):
            grads[2 * i] = acts[i].T @ g
            grads[2 * i + 1] = g.sum(0)
            if i:
                g = (g @ self.p[2 * i].T) * (1 - acts[i] ** 2)
        self.t += 1
        for k, gr in enumerate(grads):
            self.m[k] = 0.9 * self.m[k] + 0.1 * gr
            self.v[k] = 0.999 * self.v[k] + 0.001 * gr**2
            mh, vh = self.m[k] / (1 - 0.9**self.t), self.v[k] / (1 - 0.999**self.t)
            self.p[k] -= self.lr * mh / (np.sqrt(vh) + 1e-8)

    def fit(self, x, y, xv, yv):
        self.mu, self.sd = x.mean(0), x.std(0) + 1e-9
        x, xv = (x - self.mu) / self.sd, (xv - self.mu) / self.sd
        self._init(x.shape[1])
        best, best_p, wait = np.inf, None, 0
        for _ in range(self.epochs):
            idx = self.rng.permutation(len(x))
            for b in range(0, len(x), self.batch):
                j = idx[b:b + self.batch]
                self._step(x[j], y[j])
            loss = np.mean((self._forward(xv)[-1][:, 0] - yv) ** 2)
            if loss < best - 1e-7:
                best, best_p, wait = loss, [w.copy() for w in self.p], 0
            else:
                wait += 1
                if wait >= self.patience:
                    break
        self.p = best_p
        self.val_loss = best
        return self


class LSTM:
    """One-layer LSTM (hidden 32) over the lag window, linear head, MSE, Adam, early stopping.
    PyTorch, 2 threads, fixed seed (deterministic on CPU)."""

    def __init__(self, hidden=32, lr=2e-3, epochs=200, batch=256, patience=20, seed=0):
        self.hidden, self.lr, self.epochs, self.batch, self.patience, self.seed = hidden, lr, epochs, batch, patience, seed

    def _net(self):
        import torch

        class Net(torch.nn.Module):
            def __init__(self, h):
                super().__init__()
                self.rnn = torch.nn.LSTM(1, h, batch_first=True)
                self.head = torch.nn.Linear(h, 1)

            def forward(self, x):
                out, _ = self.rnn(x)
                return self.head(out[:, -1]).squeeze(-1)
        return Net(self.hidden)

    def _tensor(self, x):
        import torch
        return torch.tensor((x - self.mu) / self.sd, dtype=torch.float32).unsqueeze(-1)

    def fit(self, x, y, xv, yv):
        import torch
        torch.set_num_threads(2)
        torch.manual_seed(self.seed)
        self.mu, self.sd = float(x.mean()), float(x.std()) + 1e-9
        xt, yt = self._tensor(x), torch.tensor(y, dtype=torch.float32)
        xvt, yvt = self._tensor(xv), torch.tensor(yv, dtype=torch.float32)
        self.net = self._net()
        opt = torch.optim.Adam(self.net.parameters(), lr=self.lr)
        g = torch.Generator().manual_seed(self.seed)
        best, best_state, wait = np.inf, None, 0
        for _ in range(self.epochs):
            self.net.train()
            idx = torch.randperm(len(xt), generator=g)
            for b in range(0, len(xt), self.batch):
                j = idx[b:b + self.batch]
                opt.zero_grad()
                loss = torch.mean((self.net(xt[j]) - yt[j]) ** 2)
                loss.backward()
                opt.step()
            self.net.eval()
            with torch.no_grad():
                v = float(torch.mean((self.net(xvt) - yvt) ** 2))
            if v < best - 1e-7:
                best, wait = v, 0
                best_state = {k: w.clone() for k, w in self.net.state_dict().items()}
            else:
                wait += 1
                if wait >= self.patience:
                    break
        self.net.load_state_dict(best_state)
        self.val_loss = best
        return self

    def predict(self, x):
        import torch
        self.net.eval()
        with torch.no_grad():
            return self.net(self._tensor(x)).numpy().astype(float)


def train_models(config: dict, seeds: list[int], epochs: int, lags: int, lstm: bool = True) -> dict:
    """{name: {slice: model}}; the last two training seeds are the MLP validation set."""
    models = {f"ar{lags}": {}, "mlp": {}, **({"lstm": {}} if lstm else {})}
    for s in al.SLICES:
        xs, ys = training_set(config, seeds, epochs, lags, s)
        x, y = np.concatenate(xs), np.concatenate(ys)
        models[f"ar{lags}"][s] = Ridge().fit(x, y)
        xt, yt = np.concatenate(xs[:-2]), np.concatenate(ys[:-2])
        models["mlp"][s] = MLP().fit(xt, yt, np.concatenate(xs[-2:]), np.concatenate(ys[-2:]))
        if lstm:
            models["lstm"][s] = LSTM().fit(xt, yt, np.concatenate(xs[-2:]), np.concatenate(ys[-2:]))
            print(f"  {s}: lstm validation RMSE {np.sqrt(models['lstm'][s].val_loss):.3f} (x nominal)", flush=True)
        print(f"  {s}: mlp validation RMSE {np.sqrt(models['mlp'][s].val_loss):.3f} (x nominal)", flush=True)
    return models


def as_forecaster(models: dict, lags: int):
    def f(y, s):
        out = models[s].predict(lag_matrix(np.asarray(y, float) / NOMINAL[s], lags)) * NOMINAL[s]
        out = np.maximum(out, 0.0)
        # row t uses y[t-lags..t-1]; epoch 0 has no history
        out[0] = np.nan
        return out
    return f


def surrogate_violation(sur, trace, obs, seed, f, model) -> dict:
    loads = pd.DataFrame({"epoch": trace.epoch, **{s: np.nan_to_num(f(obs[s].to_numpy(float), s))
                                                   for s in al.SLICES}})
    q = al.allocate(loads, model).set_index("epoch")
    x = sens.features(trace.set_index("epoch"), q, model)
    x = x[x.epoch >= 1].assign(p=lambda d: sur.predict(d))
    return x.groupby("slice").p.mean().mul(100).to_dict()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--scenarios", nargs="+", default=["slow", "fast"])
    p.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 5, 6])
    p.add_argument("--train-seeds", type=int, nargs="+", default=TRAIN_SEEDS)
    p.add_argument("--lags", type=int, default=LAGS)
    p.add_argument("--epochs", type=int, default=600)
    p.add_argument("--warmup", type=int, default=20)
    args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    runs = sens.load_runs()
    sur = sens.Surrogate(runs[~runs.policy.str.startswith("synthetic")])
    sim = runs.groupby(["scenario", "policy", "slice"]).violation.mean().mul(100)

    rows, viol = [], []
    for scen in args.scenarios:
        config = tt.SCENARIOS[scen]
        print(f"[{scen}] training on {len(args.train_seeds)} traces", flush=True)
        arima = fc.Arima(config, set(tt.COMPONENTS), args.epochs)
        fcs = {k: v for k, v in fc.forecasters(arima).items() if k in ("naive", "ma5", "ema0.5", "arima", "hybrid")}
        for name, m in train_models(config, args.train_seeds, args.epochs, args.lags).items():
            fcs[name] = as_forecaster(m, args.lags)
        for seed in args.seeds:
            trace = tt.generate(config, args.epochs, seed, set(tt.COMPONENTS))
            obs = fc.observed(trace, seed, "sim", fc.experiments_root(scen))
            model = al.SlaCapacityModel(seed)
            rows += [{"scenario": scen, **r} for r in fc.evaluate(trace, obs, seed, fcs, args.warmup, model)]
            for name, f in fcs.items():
                v = surrogate_violation(sur, trace, obs, seed, f, model)
                viol += [{"scenario": scen, "seed": seed, "method": name, "slice": s, "viol_surrogate": x}
                         for s, x in v.items()]
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "metrics.csv", index=False)
    vdf = pd.DataFrame(viol)
    vdf.to_csv(OUT / "violation_surrogate.csv", index=False)

    pol = {"naive": "reactive", "arima": "predictive", "hybrid": "predictive-hybrid"}
    order = ["oracle", "naive", "ma5", "ema0.5", "arima", "hybrid", f"ar{args.lags}", "mlp", "lstm"]
    pd.set_option("display.width", 220)
    lines = []
    for scen in args.scenarios:
        g = df[df.scenario == scen]
        m = g.groupby(["slice", "method"])[["mae", "bias", "under", "short", "excess", "mae_burst", "mae_onset"]].mean()
        m = m.reindex([(s, k) for s in al.SLICES for k in order]).dropna(how="all")
        lines += [f"== {scen}: forecast error (Mbit/s; under = fraction of epochs; short/excess = RBG), "
                  f"mean over seeds {args.seeds} ==", m.round(3).to_string(), ""]
        v = vdf[vdf.scenario == scen].groupby(["method", "slice"]).viol_surrogate.mean().unstack()[al.SLICES]
        v = v.reindex([k for k in order[1:] if k in v.index])
        v.columns = [f"{c}_sur" for c in v.columns]
        for s in al.SLICES:
            v[f"{s}_ns3"] = [sim.get((scen, pol[k], s), np.nan) if k in pol else np.nan for k in v.index]
        lines += [f"== {scen}: SLA violation (%) estimated by the surrogate (eMBB/URLLC validated; mMTC "
                  f"underestimated when short), and ns-3 where the policy was simulated ==", v.round(1).to_string(), ""]
    text = "\n".join(lines)
    (OUT / "summary.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
