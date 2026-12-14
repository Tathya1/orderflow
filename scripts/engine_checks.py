#!/usr/bin/env python3
"""Book-engine correctness and speed on real data; writes results/engine.md.

    python scripts/download.py --types book_snapshot_25 --months 2024-03 2025-03   # once
    python scripts/engine_checks.py --symbol BTCUSDT --days 2024-03-01 2025-03-01

1. verify: the rebuilt top 25 levels must equal every book_snapshot_25 row of the day (ladder and
   map books).
2. bench: parse speed, replay throughput and per-message latency of both books on one day, with the
   machine and compiler recorded so the numbers can be reproduced.
"""
import argparse
import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import SYMBOLS  # noqa: E402

BIN = ROOT / "build" / "orderflow_cpp"


def sh(cmd, env=None) -> tuple[int, str]:
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return r.returncode, (r.stdout + r.stderr).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--days", nargs="+", required=True)
    ap.add_argument("--raw", type=Path, default=ROOT / "data" / "raw")
    a = ap.parse_args()
    tick = str(SYMBOLS[a.symbol])
    lines = [f"# Book engine checks: {a.symbol}", ""]
    cpu = sh(["sh", "-c", "lscpu | grep 'Model name' | head -1"])[1] or platform.processor()
    cxx = sh(["sh", "-c", "grep CMAKE_CXX_COMPILER: build/CMakeCache.txt; c++ --version | head -1"])[1]
    power = sh(["sh", "-c", "cat /sys/class/power_supply/*/status 2>/dev/null | paste -sd/; cat /sys/firmware/acpi/platform_profile 2>/dev/null"])[1]
    lines += [f"Machine: {cpu.replace('Model name:', '').strip()}; {platform.system()} {platform.release()}",
              f"Power (battery status; platform profile): {'; '.join(power.splitlines()) or 'unknown'}", f"Compiler: {cxx}", ""]
    ok_all = True
    for day in a.days:
        book = a.raw / a.symbol / "incremental_book_L2" / f"{day}.csv.gz"
        snap = a.raw / a.symbol / "book_snapshot_25" / f"{day}.csv.gz"
        lines += [f"## {day}", ""]
        for impl in ("ladder", "map"):
            if snap.exists():
                code, out = sh([str(BIN), "verify", "--book", str(book), "--snap25", str(snap), "--tick", tick, "--impl", impl])
                ok_all &= code == 0
                lines += [f"verify ({impl}):", "```", out, "```", ""]
        # ORDERFLOW_DEBUG=1: the ladder logs each array growth (range, size, time) to stderr, printed
        # after the bench lines, so the slowest message can be matched to a growth.
        code, out = sh([str(BIN), "bench", "--book", str(book), "--tick", tick], env={**os.environ, "ORDERFLOW_DEBUG": "1"})
        lines += ["bench (ladder growth log at the end):", "```", out, "```", ""]
    out = ROOT / "results" / "engine.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines))
    print("\n".join(lines))
    if not ok_all:
        raise SystemExit("verify FAILED on at least one day: do not use the features until this is understood")


if __name__ == "__main__":
    main()
