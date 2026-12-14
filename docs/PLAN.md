# orderflow: plan and pre-registered analysis

**Question.** How much does the state of the limit order book (how much is queued to buy vs to sell,
and which side has been trading aggressively) tell you about the next few seconds of price moves in
Binance's BTC and ETH perpetual futures, measured strictly out of sample? Is that information large
enough to pay for trading on it, and how fast does it decay with latency?

This is a research project, not a trading bot. No money is traded. The expected and acceptable
outcome is "the signal is real and statistically strong, but smaller than the cost of acting on it as
a taker": the point is to measure it honestly.

This file is written **before any real data is loaded**. The analysis choices below (features,
horizons, models, splits, metrics, hold-out) are fixed here so that results cannot quietly shape the
method. Anything changed later is logged at the bottom with the reason, and anything tried that is
not in this plan is reported as exploratory.

## Data

- Source: [Tardis.dev](https://tardis.dev) downloadable CSVs for `binance-futures`, which are free
  without an API key for the **first day of each month**. Types: `incremental_book_L2` (full-depth
  book updates; `amount` is the new absolute size, 0 removes the level; `is_snapshot` marks a reset),
  `trades` (`side` is the aggressor), and `book_snapshot_25` (used only to verify the book rebuild).
- Instruments: `BTCUSDT` (primary) and `ETHUSDT` (replication).
- Days: ~~the 1st of every month, 2024-01 to 2025-12~~ **superseded on 2026-12-14, before any
  book data was downloaded: 2026-11-01 to 2026-11-10** (10 consecutive days, Tardis free trial). See
  the change log.
- Clock: every feature uses **`local_timestamp`** (when the message reached the collector), never the
  exchange timestamp, so a feature only uses information that had actually arrived.
- Licence: Tardis's terms allow personal research use and publishing derived statistics and charts,
  but not redistributing the data. **Raw data is never committed**; `data/` is git-ignored and
  `scripts/download.py` fetches it. Coinbase data is not used (its terms forbid ML use).
- Size gate: download one day first and measure it. If the full set would not fit the machine, cut
  ETHUSDT first, then the oldest months, and record the decision here before looking at any result.

## Pipeline

1. **C++20 book engine** (`cpp/`): streams the gzipped CSV, rebuilds the book (snapshot resets,
   skips pre-snapshot updates), and on a **100 ms grid of local time** writes the features below to
   NumPy `.npy` files. Two book implementations: a flat tick-indexed ladder (fast path) and a
   `std::map` reference; a randomised test checks they agree after every update.
2. **Correctness checks:** the rebuilt top 25 levels must match `book_snapshot_25` at its timestamps;
   a slow Python reference rebuild must match the C++ output on a slice.
3. **Python research** (`orderflow/`): labels, walk-forward evaluation, statistics, plots.

## Targets (labels)

- **Primary, event time:** the direction of the **next change of the mid price** (up/down), given the
  book now (Gould & Bonart's queue-imbalance setting).
- **Secondary, clock time:** mid-price return over **h = 1 s, 5 s, 30 s**, in basis points.
- Mid = (best bid + best ask) / 2. Labels never use information before their own start time.

## Features (fixed list)

1. `qi1`: level-1 queue imbalance, (bid size - ask size) / (bid size + ask size).
2. `qi5`, `qi10`: the same over the top 5 / 10 levels on each side.
3. `ofi_1s`, `ofi_5s`: order-flow imbalance (Cont, Kukanov & Stoikov 2014) summed over the last 1 s / 5 s.
4. `tfi_1s`, `tfi_5s`: signed aggressor volume (buys minus sells) over the last 1 s / 5 s.
5. `micro_dev`: microprice minus mid, in ticks (level-1 size-weighted price; Stoikov 2018 refines this).
6. `spread`: in ticks.
7. `ret_5s`: mid return over the last 5 s (short-term reversal/momentum).
8. `vol_30s`: realised volatility of mid over the last 30 s.

Features computed on the C++ side are checked against a Python implementation on a slice.

## Models

- Per-feature univariate fits (interpretable effect sizes).
- **Logistic regression** (primary target) and **ridge regression** (secondary targets) on all
  features, standardised on the training days only; the ridge penalty is chosen by walk-forward
  validation inside the training period.
- **LightGBM** with one fixed, small configuration, as a check for non-linearity. It is not tuned on
  test data.

## Splits

- *(Superseded on 2026-12-14, see the change log: development is now 2026-11-01..07 with walk-forward
  train on days 1..k, test on day k+1 for k = 3..6; the hold-out is 2026-11-08..10, models trained on
  all of 1..7 Nov. The original text follows.)*
- **Development:** 2024 (12 days per instrument). Walk-forward: train on months 1..k, test on month
  k+1, for k = 6..11. All method decisions are made here.
- **Hold-out:** 2025 (12 days). Touched **once**, after the method is frozen, with models trained on
  all of 2024. The commit that runs it is tagged `holdout-run`.
- Days are separate calendar days a month apart, so labels never straddle a train/test boundary
  (no purging needed); within a day, nothing from the test day is used to fit anything.

## Metrics and inference

- Primary target: **AUC** and **log-loss** vs the base rate, and a calibration curve
  (predicted vs realised P(up) in deciles).
- Secondary targets: **information coefficient** (Spearman correlation of prediction and realised
  return), out-of-sample R² against a **zero** forecast, and hit rate when |prediction| is large.
- Inference is done **over days**, not over rows: rows within a day overlap and are autocorrelated.
  The per-day metric is averaged and reported with a block bootstrap (resampling days) 95% interval,
  and a t-test across days.
- Every horizon x feature x model result is reported, not only the best.

## Null checks and leak tests (must pass before any real result is believed)

- **Shuffled labels** (within each day): AUC must be ~0.5 and IC ~0.
- **Leak canary:** a deliberately leaked feature (the future return itself) must be detected as
  absurdly predictive, proving the pipeline can see a leak; and every real feature is checked to use
  only data timestamped at or before its sample time.
- **Planted-signal test** on synthetic data: inject a known imbalance effect into simulated books and
  check the pipeline recovers its size; with no effect injected it must find none.

## Is it tradeable? (costs and latency)

- **Breakeven cost:** for a simple rule (cross the spread when |predicted move| > threshold, hold for
  h), the average gross move captured per trade in bp, compared with the round-trip taker cost
  (fees + half the spread on each side). The current Binance fee schedule is read from Binance's
  site at run time and recorded with its date; the result is reported as a breakeven fee, so it does
  not depend on one fee level.
- **Latency decay:** repeat the evaluation acting 0, 10, 50, 100, 500 ms after the signal.
- Market making (passive orders) is **out of scope**: it needs a queue-position model, and claiming
  maker profits without one would be wrong. The README says so.

## Deliverables

- README: question, data, method, results (tables + plots), what it does not show.
- Book engine benchmark: updates/s and per-update latency (p50/p99), flat ladder vs `std::map`,
  with machine details.
- `docs/STUDY.md`: the concepts behind each result, for interviews.

## Prior work (to be cited and verified)

- R. Cont, A. Kukanov, S. Stoikov, "The Price Impact of Order Book Events", *Journal of Financial
  Econometrics*, 2014.
- S. Stoikov, "The micro-price: a high-frequency estimator of future prices", *Quantitative Finance*, 2018.
- M. Gould, J. Bonart, "Queue imbalance as a one-tick-ahead price predictor in a limit order book",
  *Market Microstructure and Liquidity*, 2016.

## Change log

- Before any data: implementation notes (not changes to the analysis).
  - Rows that arrive in the same microsecond are applied together before features are taken; the
    book_snapshot_25 check breaks local-time ties by exchange timestamp.
  - The latency labels at 10 and 50 ms use the mid at exactly t + latency (and t + latency + h),
    looked up from the event stream; 100 and 500 ms use the 100 ms grid.
  - The ridge penalty is chosen by walk-forward inside the first training window (dev) or all of
    2024 (hold-out), from {0.1, 1, 10, 100, 1000, 10000}. (After the 2026-12-14 change: the first 3
    dev days, and all 7 dev days for the hold-out.)
  - The trading rule uses the top 5% of |predicted return|, with the threshold set on training days.
- **2026-12-14: data window changed, before any order-book data was downloaded.**
  - Why: the keyless first-of-month route hit Tardis's data-transfer limit while sizing files (each
    issued link is charged in full; see RUNBOOK step 1). The only file obtained is BTCUSDT trades
    for 2024-01-01, which has not been opened beyond a format check and is not used. No feature,
    label or result has been computed on real data, so this change cannot be shaped by results.
  - New data: the Tardis free trial (one per person; 60 GB of transfer; covers days 1-10 of the
    previous calendar month), i.e. **2026-11-01 to 2026-11-10**, `binance-futures`, BTCUSDT first;
    ETHUSDT only if the transfer budget allows after BTCUSDT and the verification file.
  - New splits: development **1-7 Nov** (walk-forward: train on days 1..k, test day k+1, k = 3..6,
    so 4 test days); hold-out **8-10 Nov** (3 days), run once with models trained on all 7 dev days.
    Ridge penalty chosen on the first 3 dev days (dev) or all 7 (hold-out). book_snapshot_25 is
    checked on 3 Nov (one dev day).
  - Unchanged: features, targets, horizons, models, metrics, inference over days, null and leak
    checks, costs and latency analysis.
  - Consequences, stated now: 10 consecutive days are one market regime rather than two years, and
    with 4 dev and 3 hold-out test days the day-level intervals will be wide. Results will be
    reported as evidence from these 10 days, not as a general law.
- **2026-12-15: ridge penalty grid extended to 1e5, 1e6, 1e7 (a dev decision, before the hold-out).**
  - Why: on the dev alpha days (1-3 Nov), the inner walk-forward IC rose with every step of the grid
    up to its top, 1e4, for all three horizons on both symbols, and each tenfold step added about ten
    times as much as the one before (BTCUSDT 1 s: +3.1e-6 at 1e2, +3.1e-5 at 1e3, +3.3e-4 at 1e4).
    That pattern means the best penalty lies above the grid. The gains are small: at most 3.3e-4 over
    the whole grid, against a fold-to-fold spread of 0.0009-0.030
    (`results/dev/ridge_grid_before.txt`, from `scripts/ridge_grid.py`).
  - Change: the grid becomes {0.1, 1, 10, 100, 1000, 1e4, 1e5, 1e6, 1e7}. The rule is unchanged:
    highest mean inner IC on the first 3 dev days (all 7 for the hold-out). Dev is rerun for both
    symbols and the README tables are regenerated. Logged before computing the IC at the new values.
  - Correction, added after the rerun: the figures quoted are changes relative to alpha 0.1, not
    per-step gains. Per step (BTCUSDT 1 s): +2.8e-6 at 1e2, +2.8e-5 at 1e3, +3.0e-4 at 1e4. Same
    conclusion.
