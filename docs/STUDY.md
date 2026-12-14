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
