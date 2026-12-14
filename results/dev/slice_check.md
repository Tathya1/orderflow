# Slice check (PLAN.md: Python reference rebuild vs the C++ extractor, on real data)

Run 2026-12-15 because the dev 1 s IC came out above 0.3 (BTCUSDT 0.319, ETHUSDT 0.318), which the runbook treats as a possible bug. Output of:

```
python scripts/slice_check.py --symbol BTCUSDT --day 2026-11-05 --start-line 64359447 --rows 2500000
python scripts/slice_check.py --symbol ETHUSDT --day 2026-11-05 --start-line 2 --rows 2500000
```

```
BTCUSDT 2026-11-05: slice of 2500000 book rows from line 64359447, local time 1793883740472664..1793885020899099 (1280 s), 59261 trades
C++: extract: 12804 grid rows from 2500000 book rows and 59261 trades in 1.1 s (1 snapshots, 1 crossed batches, 0 out-of-order rows)
Python reference: 12804 grid rows in 87 s
  t                match (exact)
  epoch            match (exact)
  valid            match (exact)
  bid              match (exact)
  ask              match (exact)
  bid_sz           match (max|diff| 0.0e+00)
  ask_sz           match (max|diff| 0.0e+00)
  bid_sz5          match (max|diff| 7.1e-15)
  ask_sz5          match (max|diff| 1.4e-14)
  bid_sz10         match (max|diff| 1.4e-14)
  ask_sz10         match (max|diff| 2.1e-14)
  cum_ofi          match (max|diff| 0.0e+00)
  cum_buy          match (max|diff| 0.0e+00)
  cum_sell         match (max|diff| 0.0e+00)
  n_buy            match (exact)
  n_sell           match (exact)
  next_dir         match (exact)
  next_dt          match (exact)
  mid2_off10ms     match (exact)
  mid2_off50ms     match (exact)
  mid2_off1010ms   match (exact)
  mid2_off1050ms   match (exact)
  mid2_off5010ms   match (exact)
  mid2_off5050ms   match (exact)
  mid2_off30010ms  match (exact)
  mid2_off30050ms  match (exact)
columns: 26 of 26 match
   1 s return: 12794 rows, same NaN pattern True, max|diff| 1.7e-11 bp; share exactly zero 0.64; in-slice Spearman(qi1, return) 0.437
   5 s return: 12754 rows, same NaN pattern True, max|diff| 1.7e-11 bp; share exactly zero 0.18; in-slice Spearman(qi1, return) 0.297
  30 s return: 12504 rows, same NaN pattern True, max|diff| 1.8e-11 bp; share exactly zero 0.01; in-slice Spearman(qi1, return) -0.010
labels: match

ETHUSDT 2026-11-05: slice of 2500000 book rows from line 2, local time 1793836801375757..1793838795415776 (1994 s), 70101 trades
C++: extract: 19941 grid rows from 2500000 book rows and 70101 trades in 0.9 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
Python reference: 19941 grid rows in 108 s
  t                match (exact)
  epoch            match (exact)
  valid            match (exact)
  bid              match (exact)
  ask              match (exact)
  bid_sz           match (max|diff| 0.0e+00)
  ask_sz           match (max|diff| 0.0e+00)
  bid_sz5          match (max|diff| 1.1e-13)
  ask_sz5          match (max|diff| 1.1e-13)
  bid_sz10         match (max|diff| 4.5e-13)
  ask_sz10         match (max|diff| 2.3e-13)
  cum_ofi          match (max|diff| 0.0e+00)
  cum_buy          match (max|diff| 0.0e+00)
  cum_sell         match (max|diff| 0.0e+00)
  n_buy            match (exact)
  n_sell           match (exact)
  next_dir         match (exact)
  next_dt          match (exact)
  mid2_off10ms     match (exact)
  mid2_off50ms     match (exact)
  mid2_off1010ms   match (exact)
  mid2_off1050ms   match (exact)
  mid2_off5010ms   match (exact)
  mid2_off5050ms   match (exact)
  mid2_off30010ms  match (exact)
  mid2_off30050ms  match (exact)
columns: 26 of 26 match
   1 s return: 19931 rows, same NaN pattern True, max|diff| 1.8e-11 bp; share exactly zero 0.72; in-slice Spearman(qi1, return) 0.403
   5 s return: 19891 rows, same NaN pattern True, max|diff| 1.8e-11 bp; share exactly zero 0.28; in-slice Spearman(qi1, return) 0.341
  30 s return: 19641 rows, same NaN pattern True, max|diff| 1.8e-11 bp; share exactly zero 0.02; in-slice Spearman(qi1, return) 0.109
labels: match
```

Both slices start at a snapshot. The BTCUSDT one is a 13:02 UTC feed reset, a busy part of a dev test day. Every C++ column, labels included, equals the independent Python rebuild. The returns built by row shifts equal returns looked up by timestamp. The 1 s target is exactly zero in 64-72% of rows, so at 1 s the IC mostly measures the direction of the next mid move (the queue-imbalance effect).
