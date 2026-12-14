# orderflow

**How much does the limit order book predict the next few seconds of price moves, and could you
trade on it?** Measured out of sample on Binance's BTC and ETH perpetual futures, with a C++20
order-book engine rebuilding the full book from tick data.

> Status: **development results (1-7 Nov 2026) are in; the hold-out (8-10 Nov) has not been run.** The
> method was fixed in [docs/PLAN.md](docs/PLAN.md) before any real data was downloaded (see that
> file's commit date and change log).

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
market regime. The hold-out (8-10 Nov) has not been run yet. Full tables for every feature, horizon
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

### What this does not show

- It does not show that passive (maker) orders could profit from the signal: that needs a model of
  queue position and fills, which is out of scope.
- Seven development days in one ten-day window (including two weekend days, 1 and 7 Nov); the intervals are over 4 test days. The hold-out
  (8-10 Nov; 8 Nov is a Sunday) will be run once, with the method frozen, and reported here whatever it
  shows.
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
