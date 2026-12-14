#!/usr/bin/env python3
"""Runs the C++ extractor on every downloaded day: data/raw/<SYM>/... -> data/features/<SYM>/<day>/.

    python scripts/extract_all.py [--jobs 2] [--symbols BTCUSDT]
"""
import argparse
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import GRID_MS, OFFSETS_MS, SYMBOLS  # noqa: E402

BIN = ROOT / "build" / "orderflow_cpp"


def run(sym: str, day: str, raw: Path, out: Path) -> str:
    dest = out / sym / day
    if (dest / "meta.json").exists():
        return f"{sym} {day}: already extracted"
    book = raw / sym / "incremental_book_L2" / f"{day}.csv.gz"
    trades = raw / sym / "trades" / f"{day}.csv.gz"
    cmd = [str(BIN), "extract", "--book", str(book), "--tick", str(SYMBOLS[sym]), "--out", str(dest), "--grid-ms", str(GRID_MS),
           "--offsets-ms", ",".join(map(str, OFFSETS_MS))]
    if trades.exists():
        cmd += ["--trades", str(trades)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"{sym} {day}: {r.stderr.strip()}")
    return f"{sym} {day}: {r.stdout.strip()}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=list(SYMBOLS))
    ap.add_argument("--raw", type=Path, default=ROOT / "data" / "raw")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "features")
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    if not BIN.exists():
        raise SystemExit("build the C++ tool first: cmake -S . -B build && cmake --build build -j")
    work = [(s, p.name[: -len(".csv.gz")]) for s in a.symbols for p in sorted((a.raw / s / "incremental_book_L2").glob("*.csv.gz"))]
    with ThreadPoolExecutor(a.jobs) as ex:
        for line in ex.map(lambda w: run(w[0], w[1], a.raw, a.out), work):
            print(line, flush=True)


if __name__ == "__main__":
    main()
