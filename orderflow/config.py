"""Fixed choices from docs/PLAN.md, in one place."""
from __future__ import annotations

EXCHANGE = "binance-futures"
SYMBOLS = {"BTCUSDT": 0.1, "ETHUSDT": 0.01}  # tick sizes; the extractor rejects any price off this grid

# Data window (PLAN.md change log, 2026-12-14): the Tardis free trial covers days 1-10 of the previous
# calendar month, i.e. 2026-11-01 .. 2026-11-10 when started in December 2026.
DEV_DAYS = [f"2026-11-{d:02d}" for d in range(1, 8)]       # 1-7 Nov: all method decisions
HOLDOUT_DAYS = [f"2026-11-{d:02d}" for d in range(8, 11)]  # 8-10 Nov: touched once, method frozen
FIRST_TEST = 3  # dev walk-forward: train on days 1..k, test on day k+1, k = 3..6
VERIFY_DAYS = ["2026-11-03"]  # book_snapshot_25 checked against the rebuilt book (one dev day, BTCUSDT)

GRID_MS = 100
OFFSETS_MS = [10, 50, 1010, 1050, 5010, 5050, 30010, 30050]  # entry/exit lookups for 10 and 50 ms latency
TYPES = ["incremental_book_L2", "trades"]
VERIFY_TYPE = "book_snapshot_25"


def url(data_type: str, symbol: str, day: str) -> str:
    y, m, d = day.split("-")
    return f"https://datasets.tardis.dev/v1/{EXCHANGE}/{data_type}/{y}/{m}/{d}/{symbol}.csv.gz"
