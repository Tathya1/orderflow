"""The full pre-registered analysis for one symbol and one fold scheme (dev walk-forward or hold-out).

The same function runs both, so the hold-out cannot use a different method from the one developed.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from orderflow.costs import trade_stats
from orderflow.dataset import FEATURES, HORIZONS_S
from orderflow.evaluate import Fold, Spec, choose_ridge_alpha, leak_canary, summarise, walk_forward


def _row(name: str, per_day: pd.DataFrame, metrics: list[str]) -> dict:
    out = {"model": name}
    for m in metrics:
        if m in per_day:
            s = summarise(per_day, m)
            out.update({m: s["mean"], f"{m}_lo": s["lo"], f"{m}_hi": s["hi"], f"{m}_p": s["p"]})
            out["days"] = s["days"]
    return out


def run(df: pd.DataFrame, folds: list[Fold], alpha_days: list[str], lgbm: bool = True, log=print) -> dict:
    """alpha_days: the days the ridge penalty may be tuned on (dev: first training window; hold-out:
    all dev days)."""
    res: dict[str, object] = {}

    # ---- 1. direction of the next mid-price move ----
    rows = []
    for f in FEATURES:
        r = walk_forward(df, folds, Spec("dir", "y_dir", [f]))
        rows.append(_row(f, r, ["auc"]))
    for kind in ["linear"] + (["lgbm"] if lgbm else []):
        r = walk_forward(df, folds, Spec("dir", "y_dir", model=kind))
        r["logloss_gain"] = r["logloss_base"] - r["logloss"]
        rows.append(_row(f"all ({kind})", r, ["auc", "logloss_gain"]))
        res[f"dir_per_day_{kind}"] = r.to_dict("records")
    res["direction"] = rows
    log(pd.DataFrame(rows)[["model", "auc", "auc_lo", "auc_hi"]].round(4).to_string(index=False))

    # ---- 2. returns over 1 s / 5 s / 30 s ----
    alpha = {}
    ret_rows = []
    for h in HORIZONS_S:
        target = f"y_ret_{h}s_lat0"
        alpha[h] = choose_ridge_alpha(df, alpha_days, Spec("ret", target))
        for f in FEATURES:
            r = walk_forward(df, folds, Spec("ret", target, [f], ridge_alpha=alpha[h]))
            ret_rows.append({"horizon_s": h, **_row(f, r, ["ic"])})
        for kind in ["linear"] + (["lgbm"] if lgbm else []):
            r = walk_forward(df, folds, Spec("ret", target, model=kind, ridge_alpha=alpha[h]))
            ret_rows.append({"horizon_s": h, **_row(f"all ({kind})", r, ["ic", "r2_vs_zero", "hit_top10"])})
    res["returns"] = ret_rows
    res["ridge_alpha"] = alpha
    log(pd.DataFrame([r for r in ret_rows if r["model"].startswith("all")])[["horizon_s", "model", "ic", "ic_lo", "ic_hi", "r2_vs_zero"]]
        .round(4).to_string(index=False))

    # ---- 3. null checks (must come out at chance) ----
    null_dir = walk_forward(df, folds, Spec("dir", "y_dir"), shuffle_labels=True)
    null_ret = walk_forward(df, folds, Spec("ret", "y_ret_5s_lat0", ridge_alpha=alpha[5]), shuffle_labels=True)
    res["null"] = {"shuffled_dir": _row("shuffled labels", null_dir, ["auc"]),
                   "shuffled_ret5s": _row("shuffled labels", null_ret, ["ic"]),
                   "leak_canary_ic_5s": leak_canary(df, folds, "y_ret_5s_lat0"),
                   "leak_canary_auc_dir": leak_canary(df, folds, "y_dir")}
    log(f"null: shuffled AUC {res['null']['shuffled_dir']['auc']:.4f}, shuffled IC {res['null']['shuffled_ret5s']['ic']:.4f}, "
        f"leak canary IC {res['null']['leak_canary_ic_5s']:.3f}")

    # ---- 4. costs and latency ----
    cost_rows = []
    for h in HORIZONS_S:
        t = trade_stats(df, folds, Spec("ret", f"y_ret_{h}s_lat0", ridge_alpha=alpha[h]), h)
        for lat, g in t.groupby("latency_ms"):
            row = {"horizon_s": h, "latency_ms": int(lat), "trades_per_day": float(g["trades"].mean())}
            for m in ["ic", "gross_bp", "spread_bp", "breakeven_fee_bp"]:
                s = summarise(g, m)
                row.update({m: s["mean"], f"{m}_lo": s["lo"], f"{m}_hi": s["hi"]})
            cost_rows.append(row)
    res["costs"] = cost_rows
    log(pd.DataFrame(cost_rows)[["horizon_s", "latency_ms", "ic", "gross_bp", "breakeven_fee_bp"]].round(3).to_string(index=False))
    return res


def describe(df: pd.DataFrame) -> dict:
    """Descriptive facts about the data (no model): share of samples with a 1-tick spread, the
    empirical P(next move up) by level-1 imbalance decile, and the typical time to the next move."""
    d = df.dropna(subset=["qi1", "y_dir"])
    bins = pd.qcut(d["qi1"], 10, duplicates="drop")
    calib = d.groupby(bins, observed=True).agg(qi1_mid=("qi1", "median"), p_up=("y_dir", "mean"), n=("y_dir", "size"))
    return {"rows": int(len(df)), "one_tick_spread_share": float((df["spread"] == 1).mean()),
            "median_ms_to_next_move": float(np.nanmedian(df["y_next_dt_ms"])),
            "p_up_by_qi1_decile": calib.reset_index(drop=True).to_dict("records")}
