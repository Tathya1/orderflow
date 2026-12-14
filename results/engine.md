# Book engine checks: BTCUSDT

Machine: 13th Gen Intel(R) Core(TM) i7-1360P; Linux 7.0.0-43-generic
Power (battery status; platform profile): Charging/Charging; performance
Compiler: CMAKE_CXX_COMPILER:FILEPATH=/usr/bin/c++
c++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0

## 2026-11-03

verify (ladder):
```
verify: 2413701 of 2413701 book_snapshot_25 rows match the rebuilt top 25 levels (1.000000); 0 before the first snapshot
```

verify (map):
```
verify: 2413701 of 2413701 book_snapshot_25 rows match the rebuilt top 25 levels (1.000000); 0 before the first snapshot
```

bench (ladder growth log at the end):
```
parse: 129496646 rows in 29.28 s (4.42 M rows/s, gzip + CSV), 3243331 messages
ladder replay: 110.45 M updates/s (129496646 updates in 1.172 s)
ladder per message (apply + top-10 both sides): p50 291 ns, p99 4002 ns, p99.9 9164 ns, max 156994637 ns over 3243331 messages
ladder slowest message: #94549 of 3243331 (38 updates, local_ts 1793666505019546)
map    replay: 14.57 M updates/s (129496646 updates in 8.888 s)
map    per message (apply + top-10 both sides): p50 1589 ns, p99 30239 ns, p99.9 66494 ns, max 13138595 ns over 3243331 messages
map    slowest message: #2431275 of 3243331 (30 updates, local_ts 1793728842279439)
ladder grow: tick 767983 outside [0, 0) (0 ticks) -> [763887, 772080) (8193 ticks), 0.1 MiB for both sides, 14 us
ladder grow: tick 775663 outside [763887, 772080) (8193 ticks) -> [757999, 781552) (23553 ticks), 0.4 MiB for both sides, 25 us
ladder grow: tick 783272 outside [757999, 781552) (23553 ticks) -> [745362, 795910) (50548 ticks), 0.8 MiB for both sides, 65 us
ladder grow: tick 262912 outside [745362, 795910) (50548 ticks) -> [-3587, 1062409) (1065996 ticks), 16.3 MiB for both sides, 1062 us
ladder grow: tick 1536045 outside [-3587, 1062409) (1065996 ticks) -> [-773403, 2305862) (3079265 ticks), 47.0 MiB for both sides, 18889 us
ladder grow: tick 7711550 outside [-773403, 2305862) (3079265 ticks) -> [-5015880, 11954028) (16969908 ticks), 258.9 MiB for both sides, 166619 us
ladder grow: tick 767983 outside [0, 0) (0 ticks) -> [763887, 772080) (8193 ticks), 0.1 MiB for both sides, 10 us
ladder grow: tick 775663 outside [763887, 772080) (8193 ticks) -> [757999, 781552) (23553 ticks), 0.4 MiB for both sides, 30 us
ladder grow: tick 783272 outside [757999, 781552) (23553 ticks) -> [745362, 795910) (50548 ticks), 0.8 MiB for both sides, 69 us
ladder grow: tick 262912 outside [745362, 795910) (50548 ticks) -> [-3587, 1062409) (1065996 ticks), 16.3 MiB for both sides, 4724 us
ladder grow: tick 1536045 outside [-3587, 1062409) (1065996 ticks) -> [-773403, 2305862) (3079265 ticks), 47.0 MiB for both sides, 24429 us
ladder grow: tick 7711550 outside [-773403, 2305862) (3079265 ticks) -> [-5015880, 11954028) (16969908 ticks), 258.9 MiB for both sides, 143889 us
```
## Ladder worst case: measured cause (added by hand, 2026-12-15)

The ladder's slowest message (#94549, local time 2026-11-03 00:41:45 UTC, 38 updates) is the one that
adds a level at tick 7,711,550, i.e. 771,155.0 USDT, about ten times the market price. To address it,
`LadderBook::ensure()` grows both sides' arrays from 3,079,265 to 16,969,908 ticks (258.9 MiB for
both sides) and copies the old contents across. In this run (plugged in, performance profile) the
growth log times that growth at 143,889 us within the per-message timing pass, against a 156,995 us
maximum for the whole message. So the growth accounts for 92% of it; the remaining ~13 ms is not
broken down here. Earlier growths are triggered by a bid at tick 262,912 (26,291.2 USDT) and an ask at
1,536,045 (153,604.5 USDT): 16.3 MiB and 47.0 MiB, 1.1-24 ms. Growth happens a few times per book
(listed twice above because the benchmark replays the day twice). The grid keeps a margin of half its
width on each side, so its lower end runs below tick 0. The same message was slowest in every run
(111-351 ms depending on machine state; the slower runs were on battery). Verify does not depend on
it: growth changes where levels are stored, not their sizes.

The map book's maximum in this run (13.1 ms, message #2431275, 30 updates) is a single outlier
against a p99.9 of 66 us, and is not explained by its data structure. It was 0.17-0.34 ms in earlier
runs, which suggests a pause on the machine rather than the book; this file does not show the cause.
