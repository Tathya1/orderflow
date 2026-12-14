"""Is the signal tradeable? Breakeven fee and decay with latency.

Rule: at each sample time where |predicted h-second return| is in the top `q` of the *training*
predictions, cross the spread in the predicted direction, entering `latency` after the signal and
exiting h seconds later. Per test day we report:

    gross_bp        mean signed mid-to-mid move captured per trade
    spread_bp       mean round-trip spread cost (half the spread on entry and on exit)
    breakeven_fee   fee per side, in bp, at which the rule breaks even: (gross - spread) / 2

Fees are not assumed: compare breakeven_fee with the exchange's published taker fee.
Passive (maker) execution is out of scope: it needs a queue-position model.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from orderflow.dataset import LATENCIES_MS
from orderflow.evaluate import Fold, Spec, _fit, usable


def trade_stats(df: pd.DataFrame, folds: list[Fold], spec: Spec, horizon_s: int, q: float = 0.05,
                latencies_ms=LATENCIES_MS) -> pd.DataFrame:
    """Per test day and latency: IC of the prediction against the return actually available after the
    delay, and the trading statistics of the rule above."""
    rows = []
    data = usable(df, spec)
    cache: dict[tuple, tuple] = {}
    for train_days, test_day in folds:
        test = data[data["day"] == test_day]
        key = tuple(train_days)
        if key not in cache:
            if not data["day"].isin(train_days).any():
                continue
            m, train, _ = _fit(data, train_days, spec)
            cache = {key: (m, np.quantile(np.abs(m.predict(train)), 1 - q))}  # threshold fixed on training data
        if len(test) == 0:
            continue
        m, thr = cache[key]
        p = m.predict(test)
        pick = np.abs(p) >= thr
        side = np.sign(p[pick])
        tick_bp = test["mid_bp_per_tick"].to_numpy()[pick]
        spread_bp = test["spread"].to_numpy()[pick] * tick_bp  # half on entry + half on exit
        for lat in latencies_ms:
            col = f"y_ret_{horizon_s}s_lat{lat}"
            if col not in test:
                continue
            y_all = test[col].to_numpy()
            fin = ~np.isnan(y_all)
            ic = stats.spearmanr(p[fin], y_all[fin]).statistic if fin.sum() > 2 else np.nan
            r = y_all[pick]
            ok = ~np.isnan(r)
            if not ok.any():
                continue
            gross = float(np.mean(side[ok] * r[ok]))
            spr = float(np.mean(spread_bp[ok]))
            rows.append({"day": test_day, "latency_ms": lat, "ic": ic, "trades": int(ok.sum()), "gross_bp": gross,
                         "spread_bp": spr, "breakeven_fee_bp": (gross - spr) / 2})
    return pd.DataFrame(rows)
