#!/usr/bin/env python3
"""Figures for the README from results/<split>/<SYMBOL>.json.

    python scripts/make_figures.py --split dev --symbol BTCUSDT [--taker-fee-bp 4.0]

--taker-fee-bp draws the published taker fee (look it up on Binance's fee page and give its date in
the README); it is only a reference line, nothing is computed from it.
"""
import argparse
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="dev")
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--taker-fee-bp", type=float, default=None)
    a = ap.parse_args()
    res = json.loads((ROOT / "results" / a.split / f"{a.symbol}.json").read_text())
    out = ROOT / "results" / a.split / "figures"
    out.mkdir(parents=True, exist_ok=True)
    tag = f"{a.symbol}, {a.split} test days"

    cal = pd.DataFrame(res["describe_test_days"]["p_up_by_qi1_decile"])
    fig, ax = plt.subplots(figsize=(5, 4))
    ax.plot(cal["qi1_mid"], cal["p_up"], "o-")
    ax.axhline(0.5, color="grey", lw=0.8)
    ax.set_xlabel("level-1 queue imbalance (decile median)")
    ax.set_ylabel("P(next mid move is up)")
    ax.set_title(f"Queue imbalance vs next move\n{tag}", fontsize=10)
    fig.tight_layout()
    fig.savefig(out / f"{a.symbol}_imbalance.png", dpi=150)

    c = pd.DataFrame(res["costs"])
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    for h, g in c.groupby("horizon_s"):
        axes[0].errorbar(g["latency_ms"], g["ic"], yerr=[g["ic"] - g["ic_lo"], g["ic_hi"] - g["ic"]], marker="o", capsize=3, label=f"{h} s")
        axes[1].errorbar(g["latency_ms"], g["breakeven_fee_bp"], yerr=[g["breakeven_fee_bp"] - g["breakeven_fee_bp_lo"],
                         g["breakeven_fee_bp_hi"] - g["breakeven_fee_bp"]], marker="o", capsize=3, label=f"{h} s")
    axes[0].set_xscale("symlog", linthresh=10)
    axes[1].set_xscale("symlog", linthresh=10)
    axes[0].set_xlabel("latency (ms)")
    axes[1].set_xlabel("latency (ms)")
    axes[0].set_ylabel("IC (Spearman)")
    axes[1].set_ylabel("breakeven fee per side (bp)")
    if a.taker_fee_bp is not None:
        axes[1].axhline(a.taker_fee_bp, color="red", ls="--", lw=1, label=f"taker fee {a.taker_fee_bp} bp")
    axes[1].axhline(0, color="grey", lw=0.8)
    for ax in axes:
        ax.legend(title="horizon")
    fig.suptitle(f"Signal decay with latency, and what it could pay for ({tag})", fontsize=10)
    fig.tight_layout()
    fig.savefig(out / f"{a.symbol}_latency_costs.png", dpi=150)
    print(f"wrote figures to {out}")


if __name__ == "__main__":
    main()
