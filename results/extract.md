# Feature extraction (step 4)

`python scripts/extract_all.py --jobs 2`, 2026-12-15, build at 1b5ec9e. One line per day as printed (output paths removed).
Snapshots = feed resets (1 = the day's opening snapshot). Days with more resets have the same count on both symbols, so they come from the Tardis collector, not the market. Each reset starts a new epoch: no feature window or label crosses one.

```
BTCUSDT 2026-11-01: extract: 863999 grid rows from 79438130 book rows and 1190743 trades in 19.9 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-02: extract: 863999 grid rows from 136571041 book rows and 2896620 trades in 35.0 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-03: extract: 863987 grid rows from 129496646 book rows and 2629271 trades in 34.2 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-04: extract: 863999 grid rows from 176706122 book rows and 4886573 trades in 46.2 s (6 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-05: extract: 863999 grid rows from 186689186 book rows and 5187011 trades in 48.6 s (13 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-06: extract: 863999 grid rows from 164516682 book rows and 3629267 trades in 42.9 s (4 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-07: extract: 863988 grid rows from 65088606 book rows and 790386 trades in 18.3 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-08: extract: 863999 grid rows from 88964084 book rows and 1811142 trades in 23.8 s (2 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-09: extract: 863999 grid rows from 182623308 book rows and 3855358 trades in 47.4 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
BTCUSDT 2026-11-10: extract: 863999 grid rows from 168467610 book rows and 3661730 trades in 45.1 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-01: extract: 863999 grid rows from 77373569 book rows and 1580258 trades in 22.5 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-02: extract: 863999 grid rows from 134494956 book rows and 4137462 trades in 38.4 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-03: extract: 863986 grid rows from 112950628 book rows and 3147140 trades in 31.8 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-04: extract: 863999 grid rows from 160976457 book rows and 6336739 trades in 47.8 s (6 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-05: extract: 863986 grid rows from 183781571 book rows and 6748842 trades in 53.8 s (13 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-06: extract: 863988 grid rows from 152759402 book rows and 4723307 trades in 41.9 s (4 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-07: extract: 863989 grid rows from 59624952 book rows and 1167124 trades in 16.7 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-08: extract: 863997 grid rows from 85721900 book rows and 2915039 trades in 24.9 s (2 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-09: extract: 863999 grid rows from 159543777 book rows and 5558492 trades in 46.0 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
ETHUSDT 2026-11-10: extract: 863999 grid rows from 157154564 book rows and 5843056 trades in 43.7 s (1 snapshots, 0 crossed batches, 0 out-of-order rows)
```
