#!/usr/bin/env python3
"""Downloads the Tardis free first-of-month files into data/raw/ (never committed).

    python scripts/download.py --probe                 # sizes only: run this first (PLAN.md size gate)
    python scripts/download.py                         # book + trades for every planned day
    python scripts/download.py --types book_snapshot_25 --months 2024-03 2025-03   # for verification

Existing files with the expected size are skipped, so an interrupted run can be restarted.
"""
import argparse
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import DEV_MONTHS, HOLDOUT_MONTHS, SYMBOLS, TYPES, day_of, url  # noqa: E402

UA = {"User-Agent": "orderflow-research (github.com/Tathya1/orderflow)"}


def size_of(u: str) -> int | None:
    req = urllib.request.Request(u, method="HEAD", headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return int(r.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as e:
        print(f"  {e.code} for {u}")
        return None


def fetch(u: str, dest: Path, expected: int | None) -> None:
    if dest.exists() and expected and dest.stat().st_size == expected:
        return
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=120) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if expected and tmp.stat().st_size != expected:
                raise IOError(f"size {tmp.stat().st_size} != {expected}")
            tmp.rename(dest)
            return
        except (urllib.error.URLError, IOError, TimeoutError) as e:
            wait = 10 * 2**attempt
            print(f"  retry {attempt + 1} after {wait}s: {e}")
            time.sleep(wait)
    raise SystemExit(f"failed to download {u}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=list(SYMBOLS))
    ap.add_argument("--months", nargs="+", default=DEV_MONTHS + HOLDOUT_MONTHS)
    ap.add_argument("--types", nargs="+", default=TYPES)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "raw")
    ap.add_argument("--probe", action="store_true", help="print sizes and the total, download nothing")
    a = ap.parse_args()
    total, plan = 0, []
    for sym in a.symbols:
        for m in a.months:
            for t in a.types:
                u = url(t, sym, day_of(m))
                n = size_of(u)
                if n is None:
                    continue
                total += n
                plan.append((u, a.out / sym / t / f"{day_of(m)}.csv.gz", n))
                print(f"{sym} {t} {day_of(m)}: {n / 2**30:.2f} GiB", flush=True)
    print(f"total: {total / 2**30:.1f} GiB in {len(plan)} files")
    if a.probe:
        return
    for i, (u, dest, n) in enumerate(plan, 1):
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{i}/{len(plan)}] {dest.relative_to(a.out)}", flush=True)
        fetch(u, dest, n)


if __name__ == "__main__":
    main()
