#!/usr/bin/env python3
"""Prints the inner walk-forward IC behind choose_ridge_alpha for every penalty in the grid, so the
choice can be judged against the day-to-day spread of the IC.

    python scripts/ridge_grid.py --symbol BTCUSDT [--grid 0.1 1 10 100 1000 10000]

Uses the dev alpha days (the first FIRST_TEST dev days) and the same inner folds and code path as
orderflow.evaluate.choose_ridge_alpha. Prints statistics only.
"""
import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import DEV_DAYS, FIRST_TEST  # noqa: E402
from orderflow.dataset import HORIZONS_S, load_days  # noqa: E402
from orderflow.evaluate import RIDGE_GRID, Spec, choose_ridge_alpha, walk_folds, walk_forward  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--features", type=Path, default=ROOT / "data" / "features")
    ap.add_argument("--grid", type=float, nargs="+", default=list(RIDGE_GRID))
    a = ap.parse_args()
    days = DEV_DAYS[:FIRST_TEST]
    df = load_days(a.features / a.symbol, days)
    inner = walk_folds(days, max(1, len(days) // 2))
    print(f"{a.symbol}: alpha days {days}; inner folds (train -> test): "
          + "; ".join(f"{'+'.join(d[-2:] for d in tr)} -> {te[-2:]}" for tr, te in inner))
    for h in HORIZONS_S:
        spec = Spec("ret", f"y_ret_{h}s_lat0")
        rows = []
        for alpha in a.grid:
            r = walk_forward(df, inner, Spec(**{**spec.__dict__, "ridge_alpha": alpha}))
            rows.append((alpha, r["ic"].to_numpy(float)))
        base = rows[0][1]
        print(f"\n{h} s: inner IC per fold and mean; spread = |fold 2 - fold 1|")
        for alpha, ic in rows:
            print(f"  alpha {alpha:>10g}: folds {', '.join(f'{x:.6f}' for x in ic)}  mean {ic.mean():.6f}  "
                  f"change vs alpha {a.grid[0]:g}: {ic.mean() - base.mean():+.2e}")
        means = np.array([ic.mean() for _, ic in rows])
        spread = float(np.mean([abs(ic[-1] - ic[0]) for _, ic in rows]))
        print(f"  range of means over the grid {means.max() - means.min():.2e}; fold-to-fold spread {spread:.4f}; "
              f"chosen alpha {choose_ridge_alpha(df, days, spec, grid=tuple(a.grid)):g}")


if __name__ == "__main__":
    main()
