# orderflow

**How much does the limit order book predict the next few seconds of price moves, and could you
trade on it?** Measured out of sample on Binance's BTC and ETH perpetual futures, with a C++20
order-book engine rebuilding the full book from tick data.

> Status: **done.** Development results (1-7 Nov 2026) and the one-time hold-out (8-10 Nov, tag
> `holdout-run`) are below. The method was fixed in [docs/PLAN.md](docs/PLAN.md) before any real data
> was downloaded (see that file's commit date and change log).

This is research, not a trading bot: no money is traded, and market making (passive orders) is out
of scope because it needs a queue-position model this project does not have.

## What it does

1. **Rebuild the book.** `orderflow_cpp` streams Tardis.dev `incremental_book_L2` files (every
   change to every price level), rebuilds both sides of the book, and every 100 ms of *arrival* time
   writes top-of-book, 5- and 10-level depth, cumulative order-flow imbalance (Cont, Kukanov &
   Stoikov 2014) and aggressive buy/sell volume. Labels (the direction of the next mid-price move, the
   mid at later times) come from a second pass over strictly later events, never across a feed
   restart or a crossed book.
2. **Check the rebuild.** `orderflow_cpp verify` compares the rebuilt top 25 levels with every
   `book_snapshot_25` row Tardis publishes for the same day; a flat tick-indexed ladder book and a
   `std::map` reference book are also checked against each other after every update.
3. **Measure the signal.** Queue imbalance, order-flow and trade-flow imbalance, microprice
   deviation, spread, recent return and volatility predict (a) the direction of the next mid-price
   move and (b) 1 s / 5 s / 30 s returns, with logistic/ridge regression and LightGBM, trained on
   earlier days and tested on later ones.
4. **Ask whether it pays.** The breakeven fee of a simple spread-crossing rule, and how the signal
   decays when you act 10-500 ms late.

## How it guards against fooling itself

- The analysis (features, horizons, models, splits, metrics) was committed before data was loaded.
  1-7 November 2026 is for development; 8-10 November is a hold-out, run once with a frozen method,
  from a clean commit. (The window was moved from monthly 2024-25 samples before any order-book data
  was downloaded; the plan's change log says why.)
- Inference is over days, not rows (rows within a day overlap): bootstrap intervals and t-tests
  across test days.
- Before any real result is believed, the pipeline must pass, on synthetic markets
  ([tests/test_pipeline.py](tests/test_pipeline.py)):
  - a planted queue-imbalance effect is found, at the right size;
  - no effect is found when none is planted;
  - shuffled labels score at chance;
  - a deliberately leaked feature is caught;
  - truncating a day does not change any feature (nothing looks ahead);
  - the C++ extractor matches an independent Python implementation on every column.

## Results: development days (1-7 November 2026)

All numbers below are **dev results**: walk-forward on 1-7 Nov 2026 (train on days 1..k, test on day
k+1, so the test days are 4, 5, 6 and 7 Nov), means over the 4 test days with a 95% bootstrap
interval over days. Four days is few, so the intervals are wide, and ten consecutive days are one
market regime. The hold-out (8-10 Nov) is in the next section. Full tables for every feature, horizon
and model are in [results/dev/BTCUSDT.md](results/dev/BTCUSDT.md) and
[results/dev/ETHUSDT.md](results/dev/ETHUSDT.md).

**In one paragraph.** The order book clearly predicts the next price move: level-1 queue imbalance
alone ranks the direction of the next mid-price change with an AUC of 0.70 on both BTCUSDT and
ETHUSDT, and the 1-second return with a rank correlation (IC) of 0.32. The information fades with
horizon (IC 0.27 / 0.24 at 5 s, 0.14 / 0.10 at 30 s) and with delay. But it is small in money: the
simple rule below captures 0.37-0.73 bp per trade with no delay, so it breaks even at a fee of at most 0.34 bp per
side, about 15 times below Binance's 5 bp taker fee. The signal is real and not tradeable as a
taker, which is what the plan said to expect.

### Did the book rebuild and the pipeline work?

- The rebuilt top 25 levels match **all 2,413,701** `book_snapshot_25` rows of BTCUSDT on 3 Nov
  (match rate 1.000000, both book implementations; [results/engine.md](results/engine.md)).
- An independent Python rebuild matches the C++ extractor on every column, labels included, on a
  2.5M-row slice of each symbol ([results/dev/slice_check.md](results/dev/slice_check.md)).
- Feature extraction: 0 crossed books and 0 out-of-order rows on all 20 days
  ([results/extract.md](results/extract.md)).
- Null checks on the dev test days:

| check | expected | BTCUSDT | ETHUSDT |
|---|---|---|---|
| shuffled labels, AUC (next move) | 0.5 | 0.4997 | 0.5001 |
| shuffled labels, IC (5 s) | 0 | -0.0004 | -0.0006 |
| leak canary, IC (5 s) | near 1 | 0.878 | 0.922 |
| leak canary, AUC (next move) | near 1 | 1.000 | 1.000 |

### Direction of the next mid-price move

AUC (0.5 = no information). Univariate rows use one feature; "all" uses all eleven.

| features | BTCUSDT AUC [95% CI] | ETHUSDT AUC [95% CI] |
|---|---|---|
| qi1 | 0.701 [0.685, 0.713] | 0.697 [0.678, 0.713] |
| qi5 | 0.702 [0.688, 0.712] | 0.695 [0.675, 0.712] |
| qi10 | 0.700 [0.686, 0.710] | 0.692 [0.673, 0.708] |
| ofi_1s | 0.600 [0.564, 0.620] | 0.602 [0.581, 0.613] |
| ofi_5s | 0.595 [0.592, 0.598] | 0.585 [0.572, 0.604] |
| tfi_1s | 0.567 [0.549, 0.577] | 0.561 [0.551, 0.567] |
| tfi_5s | 0.563 [0.557, 0.571] | 0.548 [0.537, 0.562] |
| micro_dev | 0.701 [0.685, 0.713] | 0.697 [0.678, 0.713] |
| spread | 0.500 [0.500, 0.500] | 0.500 [0.500, 0.500] |
| ret_5s | 0.566 [0.562, 0.571] | 0.555 [0.547, 0.565] |
| vol_30s | 0.501 [0.494, 0.512] | 0.505 [0.502, 0.511] |
| all (linear) | 0.701 [0.685, 0.713] | 0.697 [0.678, 0.713] |
| all (lgbm) | 0.701 [0.683, 0.714] | 0.699 [0.680, 0.714] |

By test day, the linear model's AUC is 0.706, 0.715, 0.704 and 0.678 on BTCUSDT (4, 5, 6 and 7 Nov)
and 0.699, 0.718, 0.702 and 0.670 on ETHUSDT. 7 Nov, a Saturday, is the weakest day on both symbols.
1 Nov (a training day) and 8 Nov (in the hold-out) are also weekend days (Sundays); every other day is a
weekday.

Log-loss improves on the base rate by 0.067 (BTCUSDT) and 0.062 (ETHUSDT) nats per prediction with
the linear model. Nearly all of the information is in the size at the best bid and ask: depth to
5 or 10 levels, order flow, trade flow, recent return and volatility add nothing on top of `qi1`,
and LightGBM does no better than the linear model. (`micro_dev` is the same signal as `qi1` with a
one-tick spread; the spread itself is one tick 99.9% of the time, so it carries no information.)

![Queue imbalance vs next move, BTCUSDT dev](results/dev/figures/BTCUSDT_imbalance.png)

Across deciles of level-1 imbalance on BTCUSDT, P(next move up) rises from 0.18 to 0.82.

### Returns over 1, 5 and 30 seconds

IC = Spearman correlation of prediction and realised return; R² is against a zero forecast; hit =
share of correct signs among the 10% largest predictions where the price moved.

| horizon | model | BTCUSDT IC [95% CI] | BTCUSDT R² vs 0 | BTCUSDT hit (top 10%) | ETHUSDT IC [95% CI] | ETHUSDT R² vs 0 | ETHUSDT hit (top 10%) |
|---|---|---|---|---|---|---|---|
| 1 s | qi1 | 0.324 [0.260, 0.366] |  |  | 0.323 [0.292, 0.346] |  |  |
| 1 s | all (linear) | 0.319 [0.257, 0.361] | -0.025 | 0.88 | 0.319 [0.290, 0.343] | 0.012 | 0.87 |
| 1 s | all (lgbm) | 0.327 [0.263, 0.371] | 0.055 | 0.86 | 0.325 [0.299, 0.349] | 0.052 | 0.83 |
| 5 s | qi1 | 0.267 [0.243, 0.312] |  |  | 0.238 [0.198, 0.314] |  |  |
| 5 s | all (linear) | 0.266 [0.239, 0.313] | 0.008 | 0.78 | 0.238 [0.197, 0.315] | 0.022 | 0.74 |
| 5 s | all (lgbm) | 0.263 [0.232, 0.316] | 0.028 | 0.75 | 0.235 [0.189, 0.318] | 0.025 | 0.71 |
| 30 s | qi1 | 0.137 [0.085, 0.234] |  |  | 0.098 [0.070, 0.149] |  |  |
| 30 s | all (linear) | 0.136 [0.083, 0.239] | 0.014 | 0.63 | 0.097 [0.067, 0.153] | 0.007 | 0.58 |
| 30 s | all (lgbm) | 0.128 [0.073, 0.232] | 0.006 | 0.61 | 0.093 [0.062, 0.151] | 0.000 | 0.57 |

The 1 s IC is above the 0.3 this project treats as suspicious, so it was checked before being
reported (slice check above; the same IC from `qi1` alone, with no model; almost unchanged when
entry is delayed 10 ms, which a look-ahead bug would not survive). It is high because 64-72% of
1-second returns are exactly zero (on the checked slices), so at 1 s the IC mostly measures the direction of the next move,
whose AUC is 0.70. R² against a zero forecast stays near zero, and for the BTCUSDT 1 s linear model it is
negative (-0.025): its predicted sizes are worse than predicting no move at all, even though their
ranking is informative. The sign is predictable; the size much less so.

The ridge penalty is chosen by walk-forward inside the first three dev days, from a grid that was
extended from 1e4 to 1e7 on 2026-12-15 (PLAN.md change log) because the inner IC was still rising at
the old top. It now peaks inside the grid: 1e5 for BTCUSDT at every horizon, 1e6 / 1e5 / 1e6 for
ETHUSDT at 1 / 5 / 30 s, with the IC falling again at 1e7. The choice matters little: over the whole
grid the inner IC moves by at most 0.009, and the test-day IC of the linear model changed by at most 0.0012 (ETHUSDT 1 s, 0.3180 to 0.3192)
([ridge_grid_after.txt](results/dev/ridge_grid_after.txt)).

### Is it tradeable? Costs and latency

Rule: when |predicted return| is in the top 5% (threshold set on training days), cross the spread in
the predicted direction, enter after the latency, exit h seconds later. "Gross move" is the mean
mid-to-mid move captured per trade; the breakeven fee is (gross move - spread paid) / 2, per side.
Spread paid is small (0.015 bp BTCUSDT, 0.046 bp ETHUSDT per round trip).

| horizon | latency | BTCUSDT IC | BTCUSDT gross move (bp) | BTCUSDT breakeven fee/side (bp) [95% CI] | ETHUSDT IC | ETHUSDT gross move (bp) | ETHUSDT breakeven fee/side (bp) [95% CI] |
|---|---|---|---|---|---|---|---|
| 1 s | 0 ms | 0.319 | 0.37 | 0.18 [0.12, 0.22] | 0.319 | 0.47 | 0.21 [0.15, 0.25] |
| 1 s | 10 ms | 0.314 | 0.35 | 0.17 [0.11, 0.21] | 0.313 | 0.44 | 0.20 [0.14, 0.24] |
| 1 s | 50 ms | 0.296 | 0.30 | 0.14 [0.09, 0.17] | 0.290 | 0.36 | 0.16 [0.11, 0.18] |
| 1 s | 100 ms | 0.279 | 0.25 | 0.12 [0.08, 0.15] | 0.268 | 0.30 | 0.13 [0.10, 0.15] |
| 1 s | 500 ms | 0.202 | 0.12 | 0.05 [0.04, 0.07] | 0.177 | 0.13 | 0.04 [0.04, 0.05] |
| 5 s | 0 ms | 0.266 | 0.60 | 0.29 [0.22, 0.34] | 0.238 | 0.67 | 0.31 [0.26, 0.34] |
| 5 s | 10 ms | 0.264 | 0.57 | 0.28 [0.21, 0.32] | 0.235 | 0.64 | 0.30 [0.26, 0.32] |
| 5 s | 50 ms | 0.255 | 0.51 | 0.25 [0.20, 0.28] | 0.225 | 0.56 | 0.26 [0.23, 0.28] |
| 5 s | 100 ms | 0.246 | 0.46 | 0.22 [0.18, 0.26] | 0.214 | 0.49 | 0.22 [0.21, 0.24] |
| 5 s | 500 ms | 0.202 | 0.28 | 0.13 [0.12, 0.15] | 0.165 | 0.29 | 0.12 [0.10, 0.15] |
| 30 s | 0 ms | 0.136 | 0.70 | 0.34 [0.25, 0.42] | 0.097 | 0.73 | 0.34 [0.24, 0.44] |
| 30 s | 10 ms | 0.135 | 0.68 | 0.33 [0.24, 0.41] | 0.096 | 0.70 | 0.33 [0.23, 0.43] |
| 30 s | 50 ms | 0.132 | 0.62 | 0.30 [0.20, 0.38] | 0.092 | 0.63 | 0.29 [0.20, 0.38] |
| 30 s | 100 ms | 0.129 | 0.57 | 0.28 [0.17, 0.35] | 0.088 | 0.57 | 0.26 [0.17, 0.34] |
| 30 s | 500 ms | 0.111 | 0.39 | 0.19 [0.08, 0.27] | 0.069 | 0.38 | 0.17 [0.06, 0.24] |

**Reference fee:** Binance's USDⓈ-M futures fee table (binance.com/en/fee/futureFee), read by Tathya
in his logged-in browser on 2026-12-15. USDT-margined, regular user (VIP 0): maker 0.0200%, **taker
0.0500% = 5 bp per side** (0.0180% / 0.0450% with the 10% BNB discount). The 5 bp taker fee is the
reference line in the figure. Nothing above is computed from it: the results are breakeven fees.

![Latency decay and breakeven fee, BTCUSDT dev](results/dev/figures/BTCUSDT_latency_costs.png)

- **Breakeven vs fee:** the best breakeven is 0.34 bp per side (both symbols at 30 s, no delay), about 15
  times below the 5 bp taker fee. Even a zero-latency taker loses money on every horizon, on both
  symbols. No taker tier changes this. The lowest USDT-margined taker rate (VIP 9 with BNB, 0.0153% =
  1.53 bp) is about 4.5 times the best breakeven. The promotional USDC/USD1-margined taker rates (as
  low as 0.0084% = 0.84 bp at VIP 9 with BNB) apply to a different contract from the one studied, and
  are still about 2.5 times it. Maker rates (0% at some tiers) are not evaluated: passive fills need a
  queue-position model, which is out of scope.
- **Latency decay:** at 1 s, IC falls from 0.319 with no delay to 0.296 at 50 ms, 0.279 at 100 ms and
  0.202 at 500 ms (BTCUSDT; ETHUSDT 0.319 to 0.177). The captured move falls faster: at 500 ms it is
  a third of the no-delay value (0.12 vs 0.37 bp). Longer horizons decay more slowly.

## Results: hold-out (8-10 November 2026)

Run **once**, after the method was frozen, from commit `22d9337` (tagged `holdout-run`). Every model,
ridge penalty and trading threshold was fit on all seven dev days (1-7 Nov) and scored on 8, 9 and
10 Nov. 8 Nov is a Sunday. Means are over the 3 hold-out days with a 95% bootstrap interval over days,
so the intervals are wide. Full tables: [results/holdout/BTCUSDT.md](results/holdout/BTCUSDT.md),
[results/holdout/ETHUSDT.md](results/holdout/ETHUSDT.md).

**How it compares with dev.** The signal replicates almost exactly. The next-move AUC is 0.702 on
BTCUSDT and 0.697 on ETHUSDT, against 0.701 and 0.697 in dev. The ICs at 1, 5 and 30 s are within 0.02
of dev, and the decay with latency has the same shape. The conclusion on costs also holds: the best
breakeven fee is 0.37 bp per side (BTCUSDT, 30 s, no delay), still about 14 times below the 5 bp
taker fee and about 4 times below the lowest USDT taker rate (1.53 bp). One thing did not replicate:
for ETHUSDT at 30 s, the rule lost money before any fee (-0.09 bp per trade with no delay), although
the 30 s IC stayed positive (0.101) and the top-10% hit rate above one half (0.59). Its interval over
the three days runs from -1.03 to +0.62 bp. So at 30 s the ETHUSDT rule is not reliably positive even
before costs; at 1 and 5 s it is.

| metric | BTCUSDT dev | BTCUSDT hold-out | ETHUSDT dev | ETHUSDT hold-out |
|---|---|---|---|---|
| next-move AUC (linear) | 0.701 [0.685, 0.713] | 0.702 [0.697, 0.712] | 0.697 [0.678, 0.713] | 0.697 [0.694, 0.701] |
| IC 1 s (linear) | 0.319 [0.257, 0.361] | 0.320 [0.245, 0.361] | 0.319 [0.290, 0.343] | 0.303 [0.250, 0.346] |
| IC 5 s (linear) | 0.266 [0.239, 0.313] | 0.266 [0.241, 0.287] | 0.238 [0.197, 0.315] | 0.232 [0.199, 0.290] |
| IC 30 s (linear) | 0.136 [0.083, 0.239] | 0.140 [0.090, 0.220] | 0.097 [0.067, 0.153] | 0.101 [0.054, 0.167] |
| breakeven fee 1 s, no delay (bp) | 0.18 [0.12, 0.22] | 0.21 [0.17, 0.24] | 0.21 [0.15, 0.25] | 0.22 [0.16, 0.27] |
| breakeven fee 5 s, no delay (bp) | 0.29 [0.22, 0.34] | 0.31 [0.26, 0.36] | 0.31 [0.26, 0.34] | 0.26 [0.11, 0.36] |
| breakeven fee 30 s, no delay (bp) | 0.34 [0.25, 0.42] | 0.37 [0.26, 0.46] | 0.34 [0.24, 0.44] | -0.09 [-0.59, 0.28] |
| IC 1 s at 500 ms delay | 0.202 [0.191, 0.211] | 0.204 [0.177, 0.221] | 0.177 [0.155, 0.211] | 0.165 [0.161, 0.170] |

Null checks on the hold-out days:

| check | expected | BTCUSDT | ETHUSDT |
|---|---|---|---|
| shuffled labels, AUC (next move) | 0.5 | 0.5003 | 0.5012 |
| shuffled labels, IC (5 s) | 0 | -0.0007 | 0.0006 |
| leak canary, IC (5 s) | near 1 | 0.886 | 0.922 |
| leak canary, AUC (next move) | near 1 | 1.000 | 1.000 |

### Direction of the next mid-price move (hold-out)

| features | BTCUSDT AUC [95% CI] | ETHUSDT AUC [95% CI] |
|---|---|---|
| qi1 | 0.702 [0.696, 0.711] | 0.697 [0.694, 0.701] |
| qi5 | 0.700 [0.694, 0.710] | 0.694 [0.690, 0.697] |
| qi10 | 0.699 [0.692, 0.710] | 0.690 [0.685, 0.693] |
| ofi_1s | 0.600 [0.565, 0.618] | 0.596 [0.576, 0.610] |
| ofi_5s | 0.602 [0.591, 0.612] | 0.581 [0.563, 0.603] |
| tfi_1s | 0.576 [0.560, 0.585] | 0.557 [0.552, 0.562] |
| tfi_5s | 0.574 [0.560, 0.585] | 0.544 [0.528, 0.568] |
| micro_dev | 0.702 [0.696, 0.711] | 0.697 [0.694, 0.701] |
| spread | 0.500 [0.500, 0.500] | 0.500 [0.500, 0.500] |
| ret_5s | 0.575 [0.567, 0.587] | 0.548 [0.536, 0.560] |
| vol_30s | 0.517 [0.497, 0.538] | 0.509 [0.504, 0.515] |
| all (linear) | 0.702 [0.697, 0.712] | 0.697 [0.694, 0.701] |
| all (lgbm) | 0.705 [0.699, 0.713] | 0.698 [0.696, 0.701] |

By hold-out day the linear model's AUC is 0.697, 0.698 and 0.712 on BTCUSDT (8, 9 and 10 Nov) and
0.694, 0.696 and 0.701 on ETHUSDT.

### Returns over 1, 5 and 30 seconds (hold-out)

| horizon | model | BTCUSDT IC [95% CI] | BTCUSDT R² vs 0 | BTCUSDT hit (top 10%) | ETHUSDT IC [95% CI] | ETHUSDT R² vs 0 | ETHUSDT hit (top 10%) |
|---|---|---|---|---|---|---|---|
| 1 s | qi1 | 0.320 [0.244, 0.362] |  |  | 0.305 [0.251, 0.349] |  |  |
| 1 s | all (linear) | 0.320 [0.245, 0.361] | 0.036 | 0.89 | 0.303 [0.250, 0.346] | 0.032 | 0.85 |
| 1 s | all (lgbm) | 0.327 [0.258, 0.366] | 0.061 | 0.82 | 0.311 [0.265, 0.351] | 0.043 | 0.79 |
| 5 s | qi1 | 0.266 [0.241, 0.288] |  |  | 0.229 [0.196, 0.289] |  |  |
| 5 s | all (linear) | 0.266 [0.241, 0.287] | 0.023 | 0.78 | 0.232 [0.199, 0.290] | 0.013 | 0.74 |
| 5 s | all (lgbm) | 0.265 [0.239, 0.291] | 0.026 | 0.72 | 0.230 [0.196, 0.291] | 0.014 | 0.70 |
| 30 s | qi1 | 0.142 [0.092, 0.224] |  |  | 0.103 [0.054, 0.170] |  |  |
| 30 s | all (linear) | 0.140 [0.090, 0.220] | 0.009 | 0.63 | 0.101 [0.054, 0.167] | 0.001 | 0.59 |
| 30 s | all (lgbm) | 0.140 [0.086, 0.223] | 0.003 | 0.61 | 0.098 [0.051, 0.167] | -0.002 | 0.57 |

The 1 s IC is again just above 0.3, for the reason explained in the dev section. Unlike in dev, the
BTCUSDT 1 s linear R² is positive here (0.036).

### Costs and latency (hold-out)

| horizon | latency | BTCUSDT IC | BTCUSDT gross move (bp) [95% CI] | BTCUSDT breakeven fee/side (bp) [95% CI] | ETHUSDT IC | ETHUSDT gross move (bp) [95% CI] | ETHUSDT breakeven fee/side (bp) [95% CI] |
|---|---|---|---|---|---|---|---|
| 1 s | 0 ms | 0.320 | 0.44 [0.39, 0.49] | 0.21 [0.17, 0.24] | 0.303 | 0.53 [0.45, 0.58] | 0.22 [0.16, 0.27] |
| 1 s | 10 ms | 0.315 | 0.42 [0.37, 0.47] | 0.20 [0.16, 0.23] | 0.297 | 0.49 [0.42, 0.55] | 0.20 [0.14, 0.25] |
| 1 s | 50 ms | 0.298 | 0.36 [0.32, 0.40] | 0.17 [0.13, 0.19] | 0.274 | 0.39 [0.32, 0.45] | 0.15 [0.09, 0.20] |
| 1 s | 100 ms | 0.280 | 0.31 [0.28, 0.35] | 0.14 [0.11, 0.17] | 0.252 | 0.32 [0.27, 0.38] | 0.12 [0.06, 0.17] |
| 1 s | 500 ms | 0.204 | 0.17 [0.15, 0.18] | 0.07 [0.05, 0.08] | 0.165 | 0.15 [0.14, 0.17] | 0.03 [-0.00, 0.06] |
| 5 s | 0 ms | 0.266 | 0.66 [0.57, 0.73] | 0.31 [0.26, 0.36] | 0.232 | 0.61 [0.34, 0.77] | 0.26 [0.11, 0.36] |
| 5 s | 10 ms | 0.264 | 0.63 [0.55, 0.71] | 0.30 [0.25, 0.35] | 0.229 | 0.58 [0.31, 0.74] | 0.25 [0.09, 0.35] |
| 5 s | 50 ms | 0.256 | 0.56 [0.49, 0.63] | 0.27 [0.22, 0.31] | 0.219 | 0.49 [0.23, 0.65] | 0.20 [0.06, 0.30] |
| 5 s | 100 ms | 0.248 | 0.51 [0.44, 0.57] | 0.24 [0.20, 0.28] | 0.209 | 0.42 [0.18, 0.57] | 0.17 [0.03, 0.26] |
| 5 s | 500 ms | 0.204 | 0.32 [0.31, 0.36] | 0.15 [0.13, 0.17] | 0.162 | 0.24 [0.05, 0.34] | 0.08 [-0.04, 0.13] |
| 30 s | 0 ms | 0.140 | 0.77 [0.54, 0.95] | 0.37 [0.26, 0.46] | 0.101 | -0.09 [-1.03, 0.62] | -0.09 [-0.59, 0.28] |
| 30 s | 10 ms | 0.139 | 0.74 [0.52, 0.94] | 0.36 [0.25, 0.45] | 0.100 | -0.12 [-1.06, 0.59] | -0.11 [-0.60, 0.27] |
| 30 s | 50 ms | 0.136 | 0.68 [0.45, 0.90] | 0.33 [0.21, 0.43] | 0.096 | -0.22 [-1.16, 0.50] | -0.16 [-0.65, 0.22] |
| 30 s | 100 ms | 0.133 | 0.63 [0.39, 0.86] | 0.30 [0.19, 0.41] | 0.092 | -0.30 [-1.24, 0.42] | -0.20 [-0.69, 0.19] |
| 30 s | 500 ms | 0.116 | 0.45 [0.20, 0.73] | 0.21 [0.09, 0.34] | 0.073 | -0.52 [-1.42, 0.16] | -0.30 [-0.78, 0.06] |

Two things differ from dev. First, the mean spread paid per trade is about twice its dev value
(0.029 bp vs 0.015 bp for BTCUSDT, 0.091 bp vs 0.046 bp for ETHUSDT), although the spread is one tick
on 99.9% of hold-out samples, as in dev. The rule's top-5% predictions probably fall more often on
the rare wide-spread moments. This was not examined further, so as not to cut the hold-out again.
Either way it is small next to the gross moves. Second, the ridge penalties chosen on all seven dev
days include both ends of the grid for ETHUSDT (0.1 at 5 s, 1e7 at 30 s). That means the inner IC is
nearly flat in the penalty, as the dev grid search already suggested.

## What this does not show

- It does not show that passive (maker) orders could profit from the signal: that needs a model of
  queue position and fills, which is out of scope.
- Ten consecutive days are one market regime, not a general law. The intervals are over 4 dev test
  days and 3 hold-out days, and both windows include weekend days (1 and 7 Nov in dev, 8 Nov in the
  hold-out).
- "Latency" is the delay between a sample and the mid used as entry price, on Tardis's arrival
  clock; real order-entry latency and queueing at the exchange are not modelled.

## Run it

```bash
cmake -S . -B build && cmake --build build -j && ./build/orderflow_tests
pip install -e ".[dev]" && python -m pytest -q          # synthetic end-to-end checks

export TARDIS_API_KEY=...                                # trial key, in your shell only
python scripts/download.py                               # raw data -> data/ (never committed)
python scripts/extract_all.py --jobs 2
python scripts/run_eval.py dev --symbol BTCUSDT
```

## Data and licence

Tardis.dev's downloadable CSVs for `binance-futures`, 1-10 November 2026, through Tardis's free trial. Their terms allow personal research use and publishing derived statistics and charts,
but not redistributing the data, so this repository contains no raw data. Coinbase data is not used.

## Prior work

- R. Cont, A. Kukanov, S. Stoikov, "The price impact of order book events", *Journal of Financial
  Econometrics* 12(1), 2014.
- S. Stoikov, "The micro-price: a high-frequency estimator of future prices", *Quantitative Finance*
  18(12), 2018.
- M. D. Gould, J. Bonart, "Queue imbalance as a one-tick-ahead price predictor in a limit order
  book", *Market Microstructure and Liquidity* 2(2), 2016.
