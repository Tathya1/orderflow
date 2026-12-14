# orderflow

**How much does the limit order book predict the next few seconds of price moves, and could you
trade on it?** Measured out of sample on Binance's BTC and ETH perpetual futures, with a C++20
order-book engine rebuilding the full book from tick data.

> Status: engine, pipeline and all checks are built and tested on synthetic markets. **No results on
> real data yet**: they will appear here once the pre-registered runs are done. The method was fixed
> in [docs/PLAN.md](docs/PLAN.md) before any real data was downloaded (see that file's commit date).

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

## Results

*Pending the real-data runs.*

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
