# Book engine checks: BTCUSDT

Machine: 13th Gen Intel(R) Core(TM) i7-1360P; Linux 7.0.0-43-generic
Power (battery status; platform profile): Discharging/Not charging; balanced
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
parse: 129496646 rows in 50.32 s (2.57 M rows/s, gzip + CSV), 3243331 messages
ladder replay: 71.51 M updates/s (129496646 updates in 1.811 s)
ladder per message (apply + top-10 both sides): p50 386 ns, p99 5331 ns, p99.9 12222 ns, max 200674416 ns over 3243331 messages
ladder slowest message: #94549 of 3243331 (38 updates, local_ts 1793666505019546)
map    replay: 8.12 M updates/s (129496646 updates in 15.952 s)
map    per message (apply + top-10 both sides): p50 2751 ns, p99 52300 ns, p99.9 114938 ns, max 301815 ns over 3243331 messages
map    slowest message: #394431 of 3243331 (681 updates, local_ts 1793674450636840)
ladder grow: tick 767983 outside [0, 0) (0 ticks) -> [763887, 772080) (8193 ticks), 0.1 MiB for both sides, 14 us
ladder grow: tick 775663 outside [763887, 772080) (8193 ticks) -> [757999, 781552) (23553 ticks), 0.4 MiB for both sides, 36 us
ladder grow: tick 783272 outside [757999, 781552) (23553 ticks) -> [745362, 795910) (50548 ticks), 0.8 MiB for both sides, 81 us
ladder grow: tick 262912 outside [745362, 795910) (50548 ticks) -> [-3587, 1062409) (1065996 ticks), 16.3 MiB for both sides, 1383 us
ladder grow: tick 1536045 outside [-3587, 1062409) (1065996 ticks) -> [-773403, 2305862) (3079265 ticks), 47.0 MiB for both sides, 33682 us
ladder grow: tick 7711550 outside [-773403, 2305862) (3079265 ticks) -> [-5015880, 11954028) (16969908 ticks), 258.9 MiB for both sides, 193879 us
ladder grow: tick 767983 outside [0, 0) (0 ticks) -> [763887, 772080) (8193 ticks), 0.1 MiB for both sides, 10 us
ladder grow: tick 775663 outside [763887, 772080) (8193 ticks) -> [757999, 781552) (23553 ticks), 0.4 MiB for both sides, 52 us
ladder grow: tick 783272 outside [757999, 781552) (23553 ticks) -> [745362, 795910) (50548 ticks), 0.8 MiB for both sides, 88 us
ladder grow: tick 262912 outside [745362, 795910) (50548 ticks) -> [-3587, 1062409) (1065996 ticks), 16.3 MiB for both sides, 5927 us
ladder grow: tick 1536045 outside [-3587, 1062409) (1065996 ticks) -> [-773403, 2305862) (3079265 ticks), 47.0 MiB for both sides, 30767 us
ladder grow: tick 7711550 outside [-773403, 2305862) (3079265 ticks) -> [-5015880, 11954028) (16969908 ticks), 258.9 MiB for both sides, 200655 us
```
## Ladder worst case: measured cause (added by hand, 2026-12-15)

The ladder's slowest message (#94549, local time 2026-11-03 00:41:45 UTC, 38 updates) is the one that
adds a level at tick 7,711,550, i.e. 771,155.0 USDT, about ten times the market price. To address it,
`LadderBook::ensure()` grows both sides' arrays from 3,079,265 to 16,969,908 ticks (258.9 MiB for
both sides) and copies the old contents across. The growth log above times that growth at 200,655 us,
against a 200,674 us maximum for the whole message. Earlier growths are triggered by a bid at tick
262,912 (26,291.2 USDT) and an ask at 1,536,045 (153,604.5 USDT): 16.3 MiB and 47.0 MiB, 1.4-44 ms.
Growth happens a few times per book (twice above because the benchmark replays the day twice). The
grid keeps a margin of half its width on each side, so its lower end runs below tick 0. The
slowest message has measured 111 ms (2026-12-15, earlier run, same machine) and 194-351 ms in later
runs. The difference is machine state: this run was on battery ("balanced" profile), which also
explains why its p50 and parse speed are slower than the earlier run's (commit 1b5ec9e).
The verify results do not depend on it: growth changes where levels are stored, not their sizes.
