#!/usr/bin/env python3
"""Downloads the Tardis free first-of-month files into data/raw/ (never committed).

    python scripts/download.py --probe                 # size estimate only: run this first (PLAN.md size gate)
    python scripts/download.py                         # book + trades for every planned day
    python scripts/download.py --types book_snapshot_25 --months 2024-03 2025-03   # for verification

Quota: the free tier has a monthly data-transfer limit (about 20 GB per month, measured 2026-12-14),
and Tardis charges a file's full size against it whenever it hands out the file's download link,
even if only one byte is then read. So every request counts. The probe therefore sizes one day per
symbol and type and extrapolates (PLAN.md: "download one day first and measure it"), the download
does not size files first, and an HTTP 429 stops the run instead of being treated as a missing file.

Files already present are skipped without a request (a file only gets its final name after its
size has been checked), so an interrupted run can be restarted.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import DEV_MONTHS, HOLDOUT_MONTHS, SYMBOLS, TYPES, day_of, url  # noqa: E402

UA = {"User-Agent": "orderflow-research (github.com/Tathya1/orderflow)"}


class QuotaExceeded(SystemExit):
    pass


def _raise_for(e: urllib.error.HTTPError, u: str):
    if e.code == 429:
        try:
            body = json.loads(e.read().decode())
            msg, wait = body.get("message", ""), body.get("retryAfterSeconds") or e.headers.get("Retry-After")
        except Exception:  # noqa: BLE001
            msg, wait = "", e.headers.get("Retry-After")
        raise QuotaExceeded(f"HTTP 429 from Tardis for {u}: {msg} (retry after {wait} s). Stopping: do not retry, "
                            "every request counts against the quota.")
    return None


def size_of(u: str) -> int | None:
    """Total size of one file. Tardis answers HEAD with 404 (GET redirects to storage), so ask for
    one byte and read the total from Content-Range. Counts the whole file against the quota."""
    req = urllib.request.Request(u, headers={**UA, "Range": "bytes=0-0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            cr = r.headers.get("Content-Range")  # "bytes 0-0/<total>"
            return int(cr.rsplit("/", 1)[1]) if cr and "/" in cr else int(r.headers.get("Content-Length") or 0)
    except urllib.error.HTTPError as e:
        _raise_for(e, u)
        print(f"  {e.code} for {u}")
        return None


def fetch(u: str, dest: Path) -> int | None:
    """Downloads u to dest, checking the byte count against the response's Content-Length."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=120) as r, open(tmp, "wb") as f:
                expected = int(r.headers.get("Content-Length") or 0)
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if expected and tmp.stat().st_size != expected:
                raise IOError(f"size {tmp.stat().st_size} != {expected}")
            tmp.rename(dest)
            return dest.stat().st_size
        except urllib.error.HTTPError as e:
            _raise_for(e, u)
            print(f"  {e.code} for {u}: skipped")
            return None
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
    ap.add_argument("--probe", action="store_true",
                    help="size one day per symbol and type (--probe-month) and extrapolate; download nothing")
    ap.add_argument("--probe-month", default="2024-03")
    a = ap.parse_args()

    if a.probe:
        total = 0.0
        for sym in a.symbols:
            for t in a.types:
                n = size_of(url(t, sym, day_of(a.probe_month)))
                if n is None:
                    continue
                est = n * len(a.months)
                total += est
                print(f"{sym} {t} {day_of(a.probe_month)}: {n / 2**30:.2f} GiB; x {len(a.months)} days ~ {est / 2**30:.1f} GiB", flush=True)
        print(f"estimated total: {total / 2**30:.1f} GiB (one sampled day per symbol and type; days vary by about 2x)")
        return

    plan = [(url(t, sym, day_of(m)), a.out / sym / t / f"{day_of(m)}.csv.gz") for sym in a.symbols for m in a.months for t in a.types]
    got = 0
    for i, (u, dest) in enumerate(plan, 1):
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{i}/{len(plan)}] {dest.relative_to(a.out)}", flush=True)
        n = fetch(u, dest)
        got += n or 0
    print(f"downloaded {got / 2**30:.2f} GiB this run")


if __name__ == "__main__":
    main()
