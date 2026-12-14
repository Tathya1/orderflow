# Book engine checks: BTCUSDT

Machine: 13th Gen Intel(R) Core(TM) i7-1360P; Linux 7.0.0-43-generic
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

bench:
```
parse: 129496646 rows in 29.74 s (4.35 M rows/s, gzip + CSV), 3243331 messages
ladder replay: 138.49 M updates/s (129496646 updates in 0.935 s)
ladder per message (apply + top-10 both sides): p50 204 ns, p99 2730 ns, p99.9 6216 ns, max 110683344 ns over 3243331 messages
map    replay: 14.24 M updates/s (129496646 updates in 9.092 s)
map    per message (apply + top-10 both sides): p50 1591 ns, p99 29898 ns, p99.9 65314 ns, max 166489 ns over 3243331 messages
```
