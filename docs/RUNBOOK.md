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
3. All method decisions happen on 1-7 Nov (`dev`). The 8-10 Nov hold-out runs **once**, after Tathya says
   the method is frozen, from a clean commit. Do not rerun it to get a better number.
4. Commit after each step with a clear message and push; tests must pass before every commit.

## Steps

0. **Build and test.** `cmake -S . -B build && cmake --build build -j && ./build/orderflow_tests`,
   then `pip install -e ".[dev]" && python -m pytest -q` (about 3 minutes). All must pass.
1. **Trial key and budget.** Tathya starts the Tardis free trial in his own account (one trial per
   person; 60 GB of transfer for the whole trial; covers 1-10 Nov 2026) and creates a Data API key.
   He sets it in the shell (`export TARDIS_API_KEY=...`); it is never written to a file, a commit or
   the chat. The key works from one IP address at a time.
   **Quota rules (read before any request).** From Tardis's docs (docs.tardis.dev/downloadable-csv-files/api,
   /api/rate-limits, /faq/billing-and-subscriptions):
   - datasets.tardis.dev answers either with a **redirect** (302 to a signed storage URL: "valid for
     two hours and counts the whole file toward data transfer limits", even if you read 1 byte) or
     **directly** with the file (206 for a Range request, 200 otherwise, plus an `x-md5` header).
     The docs don't say which account gets which; Tardis's official client (tardis-dev 5.1.3) says
     low-cost accounts get the redirect. Keyless requests were redirected; the trial key is answered
     directly. Transfer limits count "compressed data sent".
   - "HEAD requests return HTTP 404", so file sizes can't be checked for free. Do not size files.
   - Over the limit, requests get HTTP 429 "This account has reached its data transfer limit".
   What happened before (2026-12-14): a keyless probe that sized every first-of-month file issued 66
   links (18 GiB charged) and saved nothing. Later the same day the first keyed request (BTCUSDT
   book, 1 Nov) was answered directly with HTTP 200, which the downloader didn't expect, so it
   stopped after the headers; check the trial's usage page for what that request cost.
   `download.py` now handles both answers: it always asks for a byte range, follows a redirect once
   and retries only from that signed URL, resumes a direct transfer from the last byte received,
   checks the gzip header and Tardis's MD5, logs each file once in `data/raw/charged.jsonl`, stops
   before passing `--budget-gib` (default 50 GiB = 53.7 GB; the trial's
   60 GB is decimal, about 55.9 GiB), and stops on any 4xx/429 or unexpected answer. Never
   rerun it blindly.
2. **Download, in this order, checking the ledger total after each command.**
   - `python scripts/download.py` (BTCUSDT book + trades, 1-10 Nov).
   - `python scripts/download.py --types book_snapshot_25 --days 2026-11-03` (verification).
   - Only if the ledger shows room for it: `python scripts/download.py --symbols ETHUSDT`. If it does
     not fit, BTCUSDT alone is the study (PLAN.md already allows this); write that in the change log.
3. **Engine checks.** `python scripts/engine_checks.py --symbol BTCUSDT --days 2026-11-03`.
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
   the cost/latency table and both figures, each labelled as dev (1-7 Nov 2026, walk-forward). Plain words on
   what it shows and what it does not. Commit.
8. **Ask Tathya** whether the method is frozen. Only with his yes:
   `python scripts/run_eval.py holdout --symbol BTCUSDT --i-froze-the-method` (and ETHUSDT), commit the
   results, then tag the commit the hold-out ran from (printed in the output) `holdout-run` and push
   the tag. Add a hold-out section to the README next to dev, whatever it shows.
9. **Study guide.** Add a "Results" section to docs/STUDY.md: the five numbers Tathya must know by
   heart, with the one-sentence explanation of each, and the likely interview follow-ups.
10. **Resume line.** Draft one resume bullet from the measured numbers only, and show it to Tathya.
