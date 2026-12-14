"""Loads one day of C++ extractor output and builds the pre-registered features and labels.

Every feature at row i uses only rows <= i (the extractor's columns are causal), and every window or
difference is taken within one feed epoch and across valid rows only; otherwise it is NaN. Labels
look forward and are kept in separate columns prefixed with `y_`.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

FEATURES = ["qi1", "qi5", "qi10", "ofi_1s", "ofi_5s", "tfi_1s", "tfi_5s", "micro_dev", "spread", "ret_5s", "vol_30s"]
HORIZONS_S = [1, 5, 30]
LATENCIES_MS = [0, 10, 50, 100, 500]


def load_columns(day_dir: Path) -> tuple[pd.DataFrame, dict]:
    day_dir = Path(day_dir)
    meta = json.loads((day_dir / "meta.json").read_text())
    cols = {p.stem: np.load(p) for p in sorted(day_dir.glob("*.npy"))}
    return pd.DataFrame(cols), meta


def _lag(s: pd.Series, k: int, ok: pd.Series, epoch: pd.Series) -> pd.Series:
    """s shifted by k rows (k > 0: past, k < 0: future), NaN where either end is invalid or the
    epoch differs."""
    shifted = s.shift(k)
    good = ok & ok.shift(k, fill_value=False) & (epoch == epoch.shift(k))
    return shifted.where(good)


def build(day_dir: Path, day: str | None = None) -> pd.DataFrame:
    raw, meta = load_columns(day_dir)
    grid_ms = meta["grid_us"] / 1000
    steps = lambda seconds: int(round(seconds * 1000 / grid_ms))  # noqa: E731
    ok = raw["valid"] == 1
    ep = raw["epoch"]
    df = pd.DataFrame({"t": raw["t"], "epoch": ep, "valid": ok})
    df["day"] = day if day is not None else Path(day_dir).name

    bid, ask = raw["bid"].astype(float), raw["ask"].astype(float)
    mid2 = (bid + ask).where(ok)
    df["mid2"] = mid2
    bsz, asz = raw["bid_sz"], raw["ask_sz"]

    def imb(b: pd.Series, a: pd.Series) -> pd.Series:
        return ((b - a) / (b + a)).where(ok & ((b + a) > 0))

    df["qi1"] = imb(bsz, asz)
    df["qi5"] = imb(raw["bid_sz5"], raw["ask_sz5"])
    df["qi10"] = imb(raw["bid_sz10"], raw["ask_sz10"])
    # microprice - mid in ticks: ((ask*bsz + bid*asz)/(bsz+asz)) - (bid+ask)/2 = (ask-bid)/2 * qi1
    df["micro_dev"] = ((ask - bid) / 2 * df["qi1"]).where(ok)
    df["spread"] = (ask - bid).where(ok)

    for sec in (1, 5):
        k = steps(sec)
        df[f"ofi_{sec}s"] = raw["cum_ofi"] - _lag(raw["cum_ofi"], k, ok, ep)
        flow = raw["cum_buy"] - raw["cum_sell"]
        df[f"tfi_{sec}s"] = flow - _lag(flow, k, ok, ep)

    logmid = np.log(mid2)
    df["ret_5s"] = (logmid - _lag(logmid, steps(5), ok, ep)) * 1e4
    r1 = (logmid - _lag(logmid, 1, ok, ep)) * 1e4  # one-grid-step returns, bp
    k30 = steps(30)
    sq = (r1**2).fillna(0.0)
    n_ok = r1.notna().astype(float)
    # realised vol over the last 30 s; require the whole window to be usable
    df["vol_30s"] = np.sqrt(sq.rolling(k30, min_periods=k30).sum()).where(n_ok.rolling(k30, min_periods=k30).sum() == k30)

    # ---- labels (forward-looking) ----
    nd = raw["next_dir"]
    df["y_dir"] = nd.where(ok & (nd != 0)).map({1: 1.0, -1: 0.0})
    df["y_next_dt_ms"] = (raw["next_dt"] / 1000).where(nd != 0)
    offs = {int(c[len("mid2_off"):-2]): c for c in raw.columns if c.startswith("mid2_off")}

    def off(ms: int) -> pd.Series:
        col = raw[offs[ms]].astype(float)
        return col.where(col > np.iinfo(np.int64).min)

    for h in HORIZONS_S:
        for lat in LATENCIES_MS:
            if lat == 0:
                entry, exit_ = mid2, _lag(mid2, -steps(h), ok, ep)
            elif lat % grid_ms == 0:
                entry = _lag(mid2, -steps(lat / 1000), ok, ep)
                exit_ = _lag(mid2, -steps(h + lat / 1000), ok, ep)
            else:
                if lat not in offs or h * 1000 + lat not in offs:
                    continue
                entry, exit_ = off(lat), off(h * 1000 + lat)
            df[f"y_ret_{h}s_lat{lat}"] = (np.log(exit_) - np.log(entry)) * 1e4
    df["mid_bp_per_tick"] = (2 / mid2) * 1e4  # one tick of price, in bp of the mid
    return df


def load_days(root: Path, days: list[str]) -> pd.DataFrame:
    """Concatenates days; features and labels are stored as float32 to keep a year of 100 ms samples
    (about 10M rows) in memory."""
    parts = []
    for d in days:
        df = build(Path(root) / d, d)
        for c in df.columns:
            if df[c].dtype == np.float64 and c != "mid2":
                df[c] = df[c].astype(np.float32)
        parts.append(df)
    out = pd.concat(parts, ignore_index=True)
    out["day"] = out["day"].astype("category")
    return out
