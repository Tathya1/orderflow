# Study guide: what each part of orderflow means

Read this before any interview where this project is on your resume. Each section ends with
questions you should be able to answer without notes.

## 1. The limit order book

A **limit order** rests on the book at a price; a **market order** (the *aggressor*, or *taker*)
trades immediately against resting orders. The book has a **bid** side (buyers, highest price best)
and an **ask** side (sellers, lowest best). **Spread** = best ask - best bid; **mid** = their
average. A **tick** is the minimum price increment (0.1 USDT for BTCUSDT perpetuals).

The data is **L2**: total size per price level, not individual orders (that would be L3). Each
update row gives a level's *new absolute size*; 0 removes the level. A snapshot row resets the book.

*Questions:* Why can the mid move without any trade? What does a 1-tick spread imply about
how often the mid changes? What is the difference between L2 and L3 data, and what can't you do
with L2?

## 2. The book engine (C++)

- **Ladder book:** an array indexed by price tick. Setting a level is O(1). When the best level
  empties, the next best is found by scanning outward, which is short near the top of a liquid book.
- **Map book:** `std::map` per side, O(log n) per update. Used as the reference; the randomised test
  applies identical updates to both and compares after every one.
- **Why `local_timestamp`:** the exchange timestamp says when the event happened at Binance; the
  local timestamp says when it reached the collector. A strategy can only act on what has arrived,
  so features use arrival time. Using exchange time would leak information you would not yet have.
- **Batches:** rows that arrived in the same microsecond are one message; features are computed
  after the whole message is applied (intermediate states never existed for an observer).
- **Feed restarts:** a new snapshot after normal updates means the collector reconnected; the book is
  rebuilt and no feature or label spans the restart (the `epoch` column).
- **Verification:** Tardis publishes the top 25 levels whenever they change; the rebuilt book must
  equal every one of those rows.

*Questions:* Why is a flat array faster than a map here, and when would it be worse? What happens
to your ladder if the price moves 20% in a day? Why do sanitizer (ASan/UBSan) builds matter for this
code? How would you make the engine faster still (data layout, parsing, branch prediction)?

## 3. The features

- **Queue imbalance** `qi1 = (bid size - ask size) / (bid size + ask size)` at the best level. If
  the ask queue is thin, it is more likely to be eaten through first, so the next move is more
  likely up (Gould & Bonart). `qi5`, `qi10` use more levels.
- **Microprice** - mid = half-spread x qi1 (in ticks): a size-weighted fair price (Stoikov
  refines it).
- **Order-flow imbalance (OFI)** (Cont, Kukanov & Stoikov): for each message, how much the best
  bid queue grew (or its price rose) minus how much the best ask queue grew (or its price fell).
  Summed over a window, it is close to linearly related to the price change over that window.
- **Trade-flow imbalance:** aggressive buy volume minus sell volume over the window.
- **Recent return and volatility:** short-term reversal/momentum and regime.

*Questions:* Write the OFI formula for one event and explain each of its four terms. Why is OFI
over a window related to the *same-window* price change, and why is that not a forecast? Why might
deeper levels (qi10) add less than qi1?

## 4. Targets and evaluation

- **Next mid move (up/down):** classification; AUC 0.5 means no information. Evaluated with AUC and
  log-loss against always predicting the base rate.
- **h-second return:** regression; **IC** = rank correlation between prediction and outcome.
  **R² against zero** compares with predicting no move (the right baseline for returns, not the mean).
- **Walk-forward:** train on earlier months, test on later ones, never the reverse. The model and
  the standardisation are fitted on training days only.
- **Why inference is over days:** consecutive 100 ms samples overlap (a 30 s return shares 299 of
  300 steps with the next one) and their errors are correlated. Treating 800,000 rows as independent
  would make any effect look "significant". Each test day gives one number; the uncertainty comes
  from how those numbers vary across days (bootstrap over days, t-test).
- **Pre-registration and the hold-out:** choosing features or models after looking at test results
  is overfitting by the researcher. Fixing the plan first, developing on 2024 only, and touching 2025
  once makes the 2025 numbers honest.

*Questions:* Why is AUC a better headline than accuracy here? Explain a leak you could create by
standardising features on all days. Why does an IC of 0.05 matter at this frequency but would be
tiny for a daily cross-sectional signal? What is the effective sample size of one test day?

## 5. The null checks

- **Shuffled labels** must give AUC about 0.5: if not, the pipeline invents signal.
- **Leak canary:** a feature equal to the label plus noise must look absurdly good; this shows the
  evaluation would expose a leak rather than hide it.
- **Planted signal:** on synthetic markets where P(up) = 0.5 + 0.4 x qi1, the method must find a
  slope near 0.4 when the move is imminent, and nothing when the effect is 0. The slope over all
  rows is flatter, because qi1 keeps changing before the move: that is attenuation, not an error.
- **Truncation:** cutting the day short must not change any earlier feature.

*Questions:* Which of these would catch using the exchange timestamp instead of arrival time? Why
can a model show a "significant" result on null data with only 3 test days (it did once here)?

## 6. Costs and latency

- To act on a prediction as a taker you cross the spread twice and pay the fee twice. The
  **breakeven fee** is the fee per side at which the average captured move just pays for that.
- **Latency decay:** the signal is measured again acting 10-500 ms after it; for HFT this curve is
  the point (who is fast enough to use it).
- Market making could capture the spread instead of paying it, but whether a passive order fills
  depends on its place in the queue; without modelling that, claiming maker profits would be wrong.

*Questions:* If the breakeven fee is 0.5 bp and the taker fee is about 4-5 bp, what does that say
about who can use this signal? How would a market maker use queue imbalance? Why does a signal that
cannot be traded as a taker still matter (execution timing, inventory, adverse selection)?

## 7. Results: the five numbers to know

All from the hold-out (8-10 Nov 2026, run once), with dev (1-7 Nov) in brackets; BTCUSDT unless
ETHUSDT is named. Sources: `results/holdout/*.json`, `results/dev/*.json`, `results/engine.md`.

1. **AUC 0.70 for the direction of the next mid-price move** (BTCUSDT 0.702, ETHUSDT 0.697; dev 0.701
   / 0.697). Level-1 queue imbalance alone gives this: when one side's queue is much thinner, the
   price usually moves toward it next (P(up) goes from 0.19 to 0.82 across imbalance deciles).
2. **IC 0.32 at 1 s, 0.27 at 5 s, 0.14 at 30 s** (dev 0.32 / 0.27 / 0.14). Rank correlation between
   prediction and realised return. It is high at 1 s because most 1 s returns are exactly zero, so
   it mostly measures the next move's direction, and it fades with horizon as other news arrives.
3. **Best breakeven fee 0.37 bp per side vs a 5 bp taker fee** (dev 0.34 bp). A spread-crossing rule
   on the top 5% of predictions captures 0.4-0.8 bp per trade before costs, about 14 times too little
   for Binance's regular taker fee and about 4 times too little for its lowest USDT taker rate
   (1.53 bp).
4. **Latency: 1 s IC 0.320 with no delay, 0.280 at 100 ms, 0.204 at 500 ms; the captured move falls
   faster, from 0.45 to 0.17 bp.** The signal is about the next few hundred milliseconds of queue
   depletion, so whoever reacts first gets most of it.
5. **The rebuilt book matches all 2,413,701 Tardis top-25 snapshots of a day (1.000000).** The flat
   tick ladder runs at 110 M updates/s (p50 291 ns per message) vs 14.6 M/s (p50 1.6 us) for the
   `std::map` book.

*Likely follow-ups (with short answers):*
- *An IC above 0.3 sounds too good. How do you know it isn't a leak?* An independent Python rebuild
  matches every C++ column on real slices. The labels match a timestamp lookup. Shuffled labels give
  0, and a planted leak is caught. `qi1` alone, with no model, gives the same IC. A 10 ms entry delay
  barely changes it, which a look-ahead bug would not survive.
- *Why did LightGBM not beat the linear model?* Almost all the information is in one monotone
  feature (level-1 imbalance); depth, order flow and trade flow add nothing on top of it.
- *What did not replicate?* ETHUSDT at 30 s: the rule lost 0.09 bp per trade before fees on the
  hold-out, although its IC stayed positive. Over 3 days the interval (-1.03 to +0.62 bp) is too
  wide to call it either way.
- *Why compute statistics over days, not rows?* Rows 100 ms apart overlap and are autocorrelated;
  millions of rows would give falsely tiny intervals. With 4 dev and 3 hold-out days the intervals
  are honest but wide.
- *What did you change after seeing data, and how did you guard it?* The data window (before any
  book data was downloaded) and the ridge grid, extended on dev because the inner IC was still rising
  at its top. Both were logged in PLAN.md before their results were computed, and the hold-out ran
  once from a tagged commit.
- *So is it useless?* Not for a taker strategy on its own, but it is the kind of signal used for
  execution timing (when to cross the spread), quoting and inventory decisions. Using it as a maker
  needs a queue-position model, which this project does not have.
- *What is the ladder's worst case?* About 157 ms on one message, when a stray order roughly ten
  times the price makes the array grow to 259 MiB. Fix: cap the ladder range and keep far-away
  levels in a side map.
