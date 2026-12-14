"""Walk-forward evaluation with day-level inference, as fixed in docs/PLAN.md.

Rows within a day overlap and are autocorrelated, so every metric is computed per test day and the
uncertainty comes from the spread across days (block bootstrap over days and a t-test), never from
the row count.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import log_loss, roc_auc_score

from orderflow.dataset import FEATURES


# ------------------------------------------------------------------ models
class Standardised:
    """Fits mean/std on the training rows only and applies them to anything later."""

    def __init__(self, model, features: list[str]):
        self.model, self.features = model, features

    def fit(self, X: pd.DataFrame, y: np.ndarray):
        Z = X[self.features].to_numpy(float)
        self.mu, self.sd = Z.mean(0), Z.std(0)
        self.sd[self.sd == 0] = 1.0
        self.model.fit((Z - self.mu) / self.sd, y)
        return self

    def _z(self, X):
        return (X[self.features].to_numpy(float) - self.mu) / self.sd

    def predict(self, X) -> np.ndarray:
        m = self.model
        if hasattr(m, "predict_proba"):
            return m.predict_proba(self._z(X))[:, 1]
        return m.predict(self._z(X))


def make_model(kind: str, task: str, features: list[str], ridge_alpha: float = 1.0):
    if kind == "linear":
        m = LogisticRegression(C=1.0, max_iter=1000) if task == "dir" else Ridge(alpha=ridge_alpha)
        return Standardised(m, features)
    if kind == "lgbm":
        import lightgbm as lgb

        params = dict(n_estimators=200, learning_rate=0.05, num_leaves=15, min_child_samples=200, subsample=0.8,
                      subsample_freq=1, colsample_bytree=0.8, random_state=0, verbose=-1)
        m = lgb.LGBMClassifier(**params) if task == "dir" else lgb.LGBMRegressor(**params)
        return Standardised(m, features)
    raise ValueError(kind)


# ------------------------------------------------------------------ metrics
def day_metrics(task: str, y: np.ndarray, p: np.ndarray, base_rate: float | None = None) -> dict:
    """Metrics for one test day. task 'dir': y in {0,1}, p = P(up). task 'ret': y and p in bp."""
    if task == "dir":
        if len(np.unique(y)) < 2:
            return {}
        pc = np.clip(p, 1e-6, 1 - 1e-6)
        br = np.clip(base_rate if base_rate is not None else y.mean(), 1e-6, 1 - 1e-6)
        return {"auc": roc_auc_score(y, p), "logloss": log_loss(y, pc, labels=[0, 1]),
                "logloss_base": log_loss(y, np.full_like(pc, br), labels=[0, 1]), "n": len(y)}
    ic = stats.spearmanr(p, y).statistic if np.std(p) > 0 else np.nan
    r2 = 1 - np.sum((y - p) ** 2) / np.sum(y**2)  # against a zero forecast
    big = np.abs(p) >= np.quantile(np.abs(p), 0.9)
    moved = big & (y != 0)
    hit = np.mean(np.sign(p[moved]) == np.sign(y[moved])) if moved.any() else np.nan
    return {"ic": ic, "r2_vs_zero": r2, "hit_top10": hit, "n": len(y)}


def summarise(per_day: pd.DataFrame, metric: str, n_boot: int = 2000, seed: int = 0) -> dict:
    """Mean over days with a day-level bootstrap 95% CI and a one-sample t-test against `null`."""
    v = per_day[metric].dropna().to_numpy(float)
    if len(v) == 0:
        return {"mean": np.nan, "lo": np.nan, "hi": np.nan, "days": 0, "p": np.nan}
    rng = np.random.default_rng(seed)
    boots = rng.choice(v, size=(n_boot, len(v)), replace=True).mean(1)
    null = 0.5 if metric == "auc" else 0.0
    p = stats.ttest_1samp(v, null).pvalue if len(v) > 1 and np.std(v) > 0 else np.nan
    return {"mean": float(v.mean()), "lo": float(np.quantile(boots, 0.025)), "hi": float(np.quantile(boots, 0.975)),
            "days": int(len(v)), "p": float(p)}


# ------------------------------------------------------------------ walk-forward
@dataclass
class Spec:
    task: str                 # "dir" or "ret"
    target: str               # label column
    features: list[str] = field(default_factory=lambda: list(FEATURES))
    model: str = "linear"
    ridge_alpha: float = 1.0
    max_train_rows: int = 2_000_000  # subsample training rows (evenly) to bound memory


def usable(df: pd.DataFrame, spec: Spec) -> pd.DataFrame:
    return df.dropna(subset=spec.features + [spec.target])


def walk_forward(df: pd.DataFrame, days: list[str], spec: Spec, first_test: int, shuffle_labels: bool = False,
                 seed: int = 0) -> pd.DataFrame:
    """Train on days[:k], test on days[k] for k = first_test .. len(days)-1. Returns one row per test day."""
    rows = []
    rng = np.random.default_rng(seed)
    data = usable(df, spec)
    for k in range(first_test, len(days)):
        train = data[data["day"].isin(days[:k])]
        test = data[data["day"] == days[k]]
        if len(train) == 0 or len(test) == 0:
            continue
        if len(train) > spec.max_train_rows:
            train = train.iloc[np.linspace(0, len(train) - 1, spec.max_train_rows).astype(int)]
        y_train = train[spec.target].to_numpy(float)
        y_test = test[spec.target].to_numpy(float)
        if shuffle_labels:  # null check: break the link between features and labels within each day
            y_train = _shuffle_within(train["day"].to_numpy(), y_train, rng)
            y_test = rng.permutation(y_test)
        m = make_model(spec.model, spec.task, spec.features, spec.ridge_alpha).fit(train, y_train)
        p = m.predict(test)
        met = day_metrics(spec.task, y_test, p, base_rate=float(y_train.mean()) if spec.task == "dir" else None)
        rows.append({"day": days[k], **met})
    return pd.DataFrame(rows)


def _shuffle_within(groups: np.ndarray, y: np.ndarray, rng) -> np.ndarray:
    out = y.copy()
    for g in np.unique(groups):
        idx = np.flatnonzero(groups == g)
        out[idx] = rng.permutation(y[idx])
    return out


def choose_ridge_alpha(df: pd.DataFrame, days: list[str], spec: Spec, grid=(0.1, 1.0, 10.0, 100.0, 1000.0)) -> float:
    """Ridge penalty by walk-forward inside the given (training) days only: mean IC over folds."""
    best, best_ic = grid[0], -np.inf
    for a in grid:
        s = Spec(**{**spec.__dict__, "ridge_alpha": a})
        r = walk_forward(df, days, s, first_test=max(1, len(days) // 2))
        ic = r["ic"].mean() if "ic" in r else -np.inf
        if ic > best_ic:
            best, best_ic = a, ic
    return best


def leak_canary(df: pd.DataFrame, days: list[str], target: str, first_test: int) -> float:
    """Adds the label itself (plus noise) as a feature. A pipeline that can see leaks must report an
    absurd score for it; returns the mean IC (or AUC) it got."""
    d = df.copy()
    rng = np.random.default_rng(1)
    d["leak"] = d[target] + rng.normal(0, d[target].std() * 0.1, len(d))
    task = "dir" if target == "y_dir" else "ret"
    r = walk_forward(d, days, Spec(task, target, ["leak"]), first_test)
    return float(r["auc" if task == "dir" else "ic"].mean())
