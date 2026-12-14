#!/usr/bin/env python3
"""PLAN.md correctness check on real data: the slow Python reference rebuild (orderflow/refbook.py) must
match the C++ extractor on a slice, and the labels built by orderflow/dataset.py (row shifts on the
100 ms grid) must match returns looked up by timestamp.

    python scripts/slice_check.py --symbol BTCUSDT --day 2026-11-05 --start-line 64359447 --rows 2500000

--start-line must be the first row of a snapshot (is_snapshot true after false) so the slice starts
from a full book. The slice is written under data/check/ (git-ignored). Prints statistics only.
"""
import argparse
import gzip
import subprocess
import sys
import time
from itertools import islice
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow import refbook  # noqa: E402
from orderflow.config import GRID_MS, OFFSETS_MS, SYMBOLS  # noqa: E402
from orderflow.dataset import HORIZONS_S, build  # noqa: E402

BIN = ROOT / "build" / "orderflow_cpp"


def cut(src: Path, dst: Path, start_line: int, rows: int) -> tuple[int, int]:
    with gzip.open(src, "rt") as f, gzip.open(dst, "wt", compresslevel=1) as g:
        g.write(next(f))
        first = last = None
        for line in islice(f, start_line - 2, start_line - 2 + rows):
            g.write(line)
            ts = int(line.split(",", 4)[3])
            first = ts if first is None else first
            last = ts
    return first, last


def cut_trades(src: Path, dst: Path, t0: int, t1: int) -> int:
    n = 0
    with gzip.open(src, "rt") as f, gzip.open(dst, "wt", compresslevel=1) as g:
        g.write(next(f))
        for line in f:
            ts = int(line.split(",", 4)[3])
            if ts > t1:
                break
            if ts >= t0:
                g.write(line)
                n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--day", required=True)
    ap.add_argument("--start-line", type=int, required=True, help="1-based line number in the book CSV (header = line 1)")
    ap.add_argument("--rows", type=int, default=2_500_000)
    ap.add_argument("--raw", type=Path, default=ROOT / "data" / "raw")
    a = ap.parse_args()
    raw, d = a.raw / a.symbol, ROOT / "data" / "check" / f"{a.symbol}_{a.day}"
    d.mkdir(parents=True, exist_ok=True)
    t0, t1 = cut(raw / "incremental_book_L2" / f"{a.day}.csv.gz", d / "book.csv.gz", a.start_line, a.rows)
    nt = cut_trades(raw / "trades" / f"{a.day}.csv.gz", d / "trades.csv.gz", t0, t1)
    print(f"{a.symbol} {a.day}: slice of {a.rows} book rows from line {a.start_line}, local time {t0}..{t1} "
          f"({(t1 - t0) / 1e6:.0f} s), {nt} trades")

    tick, grid_us, offs = SYMBOLS[a.symbol], GRID_MS * 1000, [o * 1000 for o in OFFSETS_MS]
    r = subprocess.run([str(BIN), "extract", "--book", str(d / "book.csv.gz"), "--trades", str(d / "trades.csv.gz"), "--tick", str(tick),
                        "--out", str(d / "cpp"), "--grid-ms", str(GRID_MS), "--offsets-ms", ",".join(map(str, OFFSETS_MS))],
                       capture_output=True, text=True, check=True)
    print("C++:", r.stdout.strip().split(" -> ")[0])
    t = time.time()
    ref = refbook.extract(d / "book.csv.gz", d / "trades.csv.gz", tick, grid_us, offs)
    print(f"Python reference: {len(ref['t'])} grid rows in {time.time() - t:.0f} s")

    # 1. every extractor column, C++ vs the reference
    bad = 0
    for k, v in ref.items():
        c = np.load(d / "cpp" / f"{k}.npy")
        if c.shape != v.shape:
            ok, diff = False, f"shape {c.shape} vs {v.shape}"
        elif np.issubdtype(v.dtype, np.floating):
            ok = bool(np.allclose(c.astype(float), v, rtol=1e-9, atol=1e-9))
            diff = f"max|diff| {np.max(np.abs(c.astype(float) - v)) if len(v) else 0:.1e}"
        else:
            ok = bool(np.array_equal(c.astype(np.int64), v))
            diff = "exact" if ok else f"{int(np.sum(c.astype(np.int64) != v))} rows differ"
        bad += not ok
        print(f"  {k:16s} {'match' if ok else 'DIFFER'} ({diff})")
    print(f"columns: {len(ref) - bad} of {len(ref)} match")

    # 2. labels: dataset.py's row shifts vs returns looked up by timestamp; and the raw qi1 IC
    df = build(d / "cpp", a.day)
    tt, m2, okr, ep = ref["t"], (ref["bid"] + ref["ask"]).astype(float), ref["valid"] == 1, ref["epoch"]
    qi1 = (ref["bid_sz"] - ref["ask_sz"]) / (ref["bid_sz"] + ref["ask_sz"])
    lab_bad = 0
    for h in HORIZONS_S:
        j = np.searchsorted(tt, tt + h * 1_000_000)
        jj = np.minimum(j, len(tt) - 1)
        good = (j < len(tt)) & (tt[jj] == tt + h * 1_000_000) & okr & okr[jj] & (ep[jj] == ep)
        mine = np.where(good, np.log(m2[jj] / m2) * 1e4, np.nan)
        theirs = df[f"y_ret_{h}s_lat0"].to_numpy(float)
        both = ~np.isnan(mine) & ~np.isnan(theirs)
        same_nan = bool(np.array_equal(np.isnan(mine), np.isnan(theirs)))
        md = float(np.max(np.abs(mine[both] - theirs[both]))) if both.any() else np.nan
        lab_bad += not (same_nan and md < 1e-6)
        k = good & np.isfinite(qi1)
        print(f"  {h:>2} s return: {both.sum()} rows, same NaN pattern {same_nan}, max|diff| {md:.1e} bp; "
              f"share exactly zero {np.mean(mine[k] == 0):.2f}; in-slice Spearman(qi1, return) {stats.spearmanr(qi1[k], mine[k]).statistic:.3f}")
    print("labels: match" if lab_bad == 0 else f"labels: {lab_bad} horizons differ")
    if bad or lab_bad:
        raise SystemExit("slice check FAILED")


if __name__ == "__main__":
    main()
