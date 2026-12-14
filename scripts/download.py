#!/usr/bin/env python3
"""Downloads the Tardis free first-of-month files into data/raw/ (never committed).

    python scripts/download.py --probe                 # size estimate only: run this first (PLAN.md size gate)
    python scripts/download.py                         # book + trades for every planned day
    python scripts/download.py --types book_snapshot_25 --months 2024-03 2025-03   # for verification

Tardis's rules for these files (docs.tardis.dev/downloadable-csv-files/api and /api/rate-limits),
which this script is built around:
- A datasets.tardis.dev request answers with a 302 redirect to a signed Wasabi storage URL. "A
  redirect to storage is valid for two hours and counts the whole file toward data transfer limits":
  the full file is charged when the link is issued, even if only 1 byte is read.
- "HEAD requests return HTTP 404", so file sizes cannot be checked for free.
- Fetching more of a file through an already-issued redirect URL is allowed ("request further parts
  from the redirect URL") and costs nothing extra, because it was already charged.
- Over the limit, requests get HTTP 429 "This account has reached its data transfer limit" with a
  retry-after. Keyless requests are most likely counted per IP address (the docs don't say). The
  free limit was hit at about 20 GB on 2026-12-14 (reset about 2027-01-13).

So: each file's link is requested exactly once per run, and every retry or resume goes to that
signed URL, never back to datasets.tardis.dev; the download does not size files first; the probe
sizes one day per symbol and type and extrapolates (PLAN.md: "download one day first and measure
it"); and an HTTP 429 stops the run instead of being treated as a missing file. Never size every
file: on 2026-12-14 a probe that did so charged 66 files (18 GiB), used up the month and saved
nothing.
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # surface the 302 so its Location (the signed URL) can be kept and reused


_no_redirect = urllib.request.build_opener(_NoRedirect)


def resolve(u: str) -> str | None:
    """The signed storage URL for u (valid 2 h). Charges the whole file against the quota: call it
    once per file."""
    try:
        with _no_redirect.open(urllib.request.Request(u, headers=UA), timeout=60) as r:
            raise IOError(f"expected a redirect from {u}, got HTTP {r.status}")
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            return e.headers["Location"]
        _raise_for(e, u)
        print(f"  {e.code} for {u}")
        return None


def size_of(u: str) -> int | None:
    """Total size of one file, from a 1-byte range read of its signed URL. Charges the whole file."""
    signed = resolve(u)
    if signed is None:
        return None
    with urllib.request.urlopen(urllib.request.Request(signed, headers={"Range": "bytes=0-0"}), timeout=60) as r:
        cr = r.headers.get("Content-Range")  # "bytes 0-0/<total>"
        return int(cr.rsplit("/", 1)[1]) if cr and "/" in cr else int(r.headers.get("Content-Length") or 0)


def fetch(u: str, dest: Path) -> int | None:
    """Downloads u to dest. The link is requested once; retries resume from the signed URL with a
    Range request, and the result is checked against the Content-Range total."""
    signed = resolve(u)
    if signed is None:
        return None
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.unlink(missing_ok=True)  # a .part from an earlier run belongs to an expired link
    for attempt in range(6):
        have = tmp.stat().st_size if tmp.exists() else 0
        try:
            req = urllib.request.Request(signed, headers={"Range": f"bytes={have}-"})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "ab") as f:
                cr = r.headers.get("Content-Range")  # "bytes <have>-<last>/<total>"
                if r.status != 206 or not cr:
                    raise IOError(f"expected a ranged response, got HTTP {r.status}")
                total = int(cr.rsplit("/", 1)[1])
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if tmp.stat().st_size != total:
                raise IOError(f"size {tmp.stat().st_size} != {total}")
            tmp.rename(dest)
            return total
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:  # already complete
                tmp.rename(dest)
                return have
            raise SystemExit(f"HTTP {e.code} from the signed URL for {u} (expired after 2 h?). Not requesting a new link "
                             f"automatically, as that charges the whole file again; {tmp} is kept.")
        except (urllib.error.URLError, IOError, TimeoutError) as e:
            wait = 10 * 2**attempt
            print(f"  retry {attempt + 1} after {wait}s from the same signed URL: {e}")
            time.sleep(wait)
    raise SystemExit(f"failed to download {u}; {tmp} is kept")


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
