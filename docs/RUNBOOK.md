# Runbook: the real-data runs

For whoever runs the analysis on a machine with internet access (Claude Code on Tathya's laptop or
the Ada cluster). Read docs/PLAN.md first: it is the contract. Everything there is fixed; anything
you change goes in its change log with the reason, before you look at results it could affect.

## Rules

1. Never commit raw data (`data/` is git-ignored) and never upload it anywhere. Tardis's terms allow
   publishing statistics and charts, not the data.
2. Report only numbers that a script printed or wrote. Say which symbol, split and days each number
   comes from. If a result looks too good (AUC > 0.75, IC > 0.3, a positive breakeven above the taker
   fee), suspect a bug and find it before writing anything.
3. All method decisions happen on 2024 (`dev`). The 2025 hold-out runs **once**, after Tathya says
   the method is frozen, from a clean commit. Do not rerun it to get a better number.
4. Commit after each step with a clear message and push; tests must pass before every commit.

## Steps

0. **Build and test.** `cmake -S . -B build && cmake --build build -j && ./build/orderflow_tests`,
   then `pip install -e ".[dev]" && python -m pytest -q` (about 3 minutes). All must pass.
1. **Size gate.** `python scripts/download.py --probe`. Check free disk (`df -h`). If everything does
   not fit, apply PLAN.md's rule (drop ETHUSDT first, then the oldest months), write the decision in
   the change log and commit it, before downloading.
   **Quota: read before any request.** Tardis's rules (docs.tardis.dev/downloadable-csv-files/api
   and /api/rate-limits):
   - A datasets.tardis.dev request answers with a 302 redirect to a signed Wasabi storage URL. "A
     redirect to storage is valid for two hours and counts the whole file toward data transfer
     limits": the full file is charged when the link is issued, even if you read 1 byte.
   - "HEAD requests return HTTP 404", so file sizes can't be checked for free.
   - Fetching more of a file through an already-issued redirect URL is allowed ("request further
     parts from the redirect URL") and costs nothing extra, because it was already charged.
   - Over the limit, requests get HTTP 429 "This account has reached its data transfer limit" with
     a retry-after. Keyless requests are most likely counted per IP address; the docs don't say.

   What happened (2026-12-14): a probe that sized every file issued 66 links (18 GiB charged), saved
   none of the URLs, and used up the free month (limit hit at about 20 GB; reset about 2027-01-13)
   before any data was downloaded. Only one file (BTCUSDT trades 2024-01-01) was later recovered from
   a signed URL that happened to be saved. So: `--probe` now sizes one day per symbol and type;
   `download.py` requests each file's link once and retries/resumes only from that signed URL; a 429
   stops the run. Never size every file, and never re-run a download blindly: each new link is a new
   full charge. The full plan is about 30 GiB (BTCUSDT alone about 14 GiB), more than one free month.

2. **Download.** `python scripts/download.py` (finished files are skipped without a request; a rerun re-charges any unfinished file, so check the quota first). Also
   `python scripts/download.py --types book_snapshot_25 --months 2024-03 2025-03` for verification.
3. **Engine checks.**
   `python scripts/engine_checks.py --symbol BTCUSDT --days 2024-03-01 2025-03-01` (and ETHUSDT).
   Verify must report a 1.000000 match rate. If it does not, stop and investigate (tick size, ordering,
   snapshot handling) before extracting anything. Commit `results/engine.md`.
4. **Extract.** `python scripts/extract_all.py --jobs 2`. Read each line: the counts of snapshots
   (feed restarts), crossed batches and out-of-order rows should be small; note anything unusual.
5. **Dev analysis.** `python scripts/run_eval.py dev --symbol BTCUSDT`, then ETHUSDT. Needs roughly
   8 GB of RAM per symbol. Check the null section first: shuffled AUC about 0.5, shuffled IC about 0,
   leak canary near 1. Then read the results. Commit `results/dev/`.
6. **Fees.** Look up Binance USDⓈ-M futures' current regular-user (VIP 0) maker and taker fees on
   binance.com, and record the value and the date you read it in the README. Then
   `python scripts/make_figures.py --split dev --symbol BTCUSDT --taker-fee-bp <fee>`.
7. **Write up dev results** in the README: the direction table, the returns table, the null checks,
   the cost/latency table and both figures, each labelled as dev (2024, walk-forward). Plain words on
   what it shows and what it does not. Commit.
8. **Ask Tathya** whether the method is frozen. Only with his yes:
   `python scripts/run_eval.py holdout --symbol BTCUSDT --i-froze-the-method` (and ETHUSDT), commit the
   results, then tag the commit the hold-out ran from (printed in the output) `holdout-run` and push
   the tag. Add a hold-out section to the README next to dev, whatever it shows.
9. **Study guide.** Add a "Results" section to docs/STUDY.md: the five numbers Tathya must know by
   heart, with the one-sentence explanation of each, and the likely interview follow-ups.
10. **Resume line.** Draft one resume bullet from the measured numbers only, and show it to Tathya.
