"""Fixed choices from docs/PLAN.md, in one place."""
from __future__ import annotations

EXCHANGE = "binance-futures"
SYMBOLS = {"BTCUSDT": 0.1, "ETHUSDT": 0.01}  # tick sizes; the extractor rejects any price off this grid
DEV_MONTHS = [f"2024-{m:02d}" for m in range(1, 13)]
HOLDOUT_MONTHS = [f"2025-{m:02d}" for m in range(1, 13)]
FIRST_TEST = 6  # dev walk-forward: train on months 1..k, test on month k+1, k = 6..11
GRID_MS = 100
OFFSETS_MS = [10, 50, 1010, 1050, 5010, 5050, 30010, 30050]  # entry/exit lookups for 10 and 50 ms latency
TYPES = ["incremental_book_L2", "trades"]
VERIFY_TYPE = "book_snapshot_25"


def day_of(month: str) -> str:
    return f"{month}-01"  # Tardis serves the first day of each month without an API key


def url(data_type: str, symbol: str, day: str) -> str:
    y, m, d = day.split("-")
    return f"https://datasets.tardis.dev/v1/{EXCHANGE}/{data_type}/{y}/{m}/{d}/{symbol}.csv.gz"
