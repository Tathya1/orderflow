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

from orderflow.dataset import LATENCIES_MS
from orderflow.evaluate import Spec, make_model, usable


def trade_stats(df: pd.DataFrame, days: list[str], spec: Spec, first_test: int, horizon_s: int, q: float = 0.05,
                latencies_ms=LATENCIES_MS) -> pd.DataFrame:
    rows = []
    data = usable(df, spec)
    for k in range(first_test, len(days)):
        train = data[data["day"].isin(days[:k])]
        test = data[data["day"] == days[k]]
        if len(train) == 0 or len(test) == 0:
            continue
        if len(train) > spec.max_train_rows:
            train = train.iloc[np.linspace(0, len(train) - 1, spec.max_train_rows).astype(int)]
        m = make_model(spec.model, spec.task, spec.features, spec.ridge_alpha).fit(train, train[spec.target].to_numpy(float))
        thr = np.quantile(np.abs(m.predict(train)), 1 - q)  # threshold fixed on training data
        p = m.predict(test)
        pick = np.abs(p) >= thr
        side = np.sign(p[pick])
        tick_bp = test["mid_bp_per_tick"].to_numpy()[pick]
        spread_bp = test["spread"].to_numpy()[pick] * tick_bp  # half on entry + half on exit
        for lat in latencies_ms:
            col = f"y_ret_{horizon_s}s_lat{lat}"
            if col not in test:
                continue
            r = test[col].to_numpy()[pick]
            ok = ~np.isnan(r)
            if not ok.any():
                continue
            gross = float(np.mean(side[ok] * r[ok]))
            spr = float(np.mean(spread_bp[ok]))
            rows.append({"day": days[k], "latency_ms": lat, "trades": int(ok.sum()), "gross_bp": gross, "spread_bp": spr,
                         "breakeven_fee_bp": (gross - spr) / 2})
    return pd.DataFrame(rows)
