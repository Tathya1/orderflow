#!/usr/bin/env python3
"""Runs the pre-registered analysis.

    python scripts/run_eval.py dev --symbol BTCUSDT          # 2024 walk-forward; all method decisions here
    python scripts/run_eval.py holdout --symbol BTCUSDT --i-froze-the-method
                                                             # 2025, once, models trained on all of 2024

Writes results/<split>/<SYMBOL>.json and .md. The hold-out refuses to run from a git tree with
uncommitted changes, and records the commit it ran from, so the result can be traced to the code.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow import analysis  # noqa: E402
from orderflow.config import DEV_MONTHS, FIRST_TEST, HOLDOUT_MONTHS, day_of  # noqa: E402
from orderflow.dataset import load_days  # noqa: E402
from orderflow.evaluate import fixed_folds, walk_folds  # noqa: E402


def git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def table(rows, cols) -> str:
    df = pd.DataFrame(rows)
    cols = [c for c in cols if c in df]
    return df[cols].round(4).to_markdown(index=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("split", choices=["dev", "holdout"])
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--features", type=Path, default=ROOT / "data" / "features")
    ap.add_argument("--no-lgbm", action="store_true")
    ap.add_argument("--i-froze-the-method", action="store_true")
    a = ap.parse_args()

    root = a.features / a.symbol
    dev = [day_of(m) for m in DEV_MONTHS if (root / day_of(m) / "meta.json").exists()]
    if a.split == "dev":
        days, folds, alpha_days = dev, walk_folds(dev, FIRST_TEST), dev[:FIRST_TEST]
    else:
        if not a.i_froze_the_method:
            raise SystemExit("the hold-out runs once, after the method is frozen: pass --i-froze-the-method")
        if git("status", "--porcelain", "--untracked-files=no"):
            raise SystemExit("commit your changes first: the hold-out result must point to an exact commit")
        hold = [day_of(m) for m in HOLDOUT_MONTHS if (root / day_of(m) / "meta.json").exists()]
        days, folds, alpha_days = dev + hold, fixed_folds(dev, hold), dev
    missing = [m for m in (DEV_MONTHS if a.split == "dev" else HOLDOUT_MONTHS) if day_of(m) not in days]
    print(f"{a.symbol} {a.split}: {len(days)} days loaded; missing: {missing or 'none'}", flush=True)

    t0 = time.time()
    df = load_days(root, days)
    print(f"loaded {len(df):,} rows in {time.time() - t0:.0f} s", flush=True)
    res = analysis.run(df, folds, alpha_days, lgbm=not a.no_lgbm)
    test_days = [f[1] for f in folds]
    res["describe_test_days"] = analysis.describe(df[df["day"].isin(test_days)])
    res["meta"] = {"symbol": a.symbol, "split": a.split, "days": days, "test_days": test_days, "missing_months": missing,
                   "commit": git("rev-parse", "HEAD"), "seconds": round(time.time() - t0)}

    out = ROOT / "results" / a.split
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{a.symbol}.json").write_text(json.dumps(res, indent=2, default=float) + "\n")
    md = [f"# {a.symbol}, {a.split}", "",
          f"Test days: {', '.join(test_days)} ({len(test_days)}). Missing months: {missing or 'none'}. Commit {res['meta']['commit'][:10]}.", "",
          "Means over test days with a 95% bootstrap interval over days; p is a t-test across days.", "",
          "## Direction of the next mid-price move (AUC; 0.5 = no information)", "",
          table(res["direction"], ["model", "auc", "auc_lo", "auc_hi", "auc_p", "logloss_gain", "days"]), "",
          "## Returns (information coefficient, Spearman)", "",
          table(res["returns"], ["horizon_s", "model", "ic", "ic_lo", "ic_hi", "ic_p", "r2_vs_zero", "hit_top10", "days"]), "",
          "## Null checks", "", "```", json.dumps(res["null"], indent=2, default=float), "```", "",
          "## Costs and latency (top 5% of predictions, crossing the spread)", "",
          table(res["costs"], ["horizon_s", "latency_ms", "ic", "trades_per_day", "gross_bp", "spread_bp", "breakeven_fee_bp",
                               "breakeven_fee_bp_lo", "breakeven_fee_bp_hi"]), ""]
    (out / f"{a.symbol}.md").write_text("\n".join(md))
    print(f"wrote {out / a.symbol}.json and .md")
    if a.split == "holdout":
        print("now tag this commit: git tag holdout-run && git push --tags")


if __name__ == "__main__":
    main()
