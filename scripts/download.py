#!/usr/bin/env python3
"""Downloads the Tardis files for the planned days into data/raw/ (never committed).

The data window is the Tardis free trial (PLAN.md change log, 2026-12-14): days 1-10 of the previous
calendar month, with 60 GB of data transfer for the whole trial (no reset). The trial's Data API key
is read from the TARDIS_API_KEY environment variable and sent only to datasets.tardis.dev (never to
the storage links, and never written to a file).

    export TARDIS_API_KEY=...                           # in your shell; never in the repo
    python scripts/download.py                          # BTCUSDT book + trades, 2026-11-01..10
    python scripts/download.py --types book_snapshot_25 --days 2026-11-03     # verification day
    python scripts/download.py --symbols ETHUSDT        # only if the budget allows (see --budget-gib)

Every link issued is recorded in data/raw/charged.jsonl with the size charged, and the script stops
before a new link could take the total past --budget-gib (default 55 of the trial's 60 GB).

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
signed URL, never back to datasets.tardis.dev; files are never sized before downloading (sizing costs
as much as downloading); every charge is logged and a budget stops the run; and an HTTP 429 stops
the run instead of being treated as a missing file. On 2026-12-14 a probe that sized every file
charged 66 files (18 GiB) of the keyless allowance and saved nothing: never repeat that.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from orderflow.config import DEV_DAYS, HOLDOUT_DAYS, TYPES, url  # noqa: E402

UA = {"User-Agent": "orderflow-research (github.com/Tathya1/orderflow)"}
LEDGER_NAME = "charged.jsonl"


def tardis_headers() -> dict:
    """Headers for datasets.tardis.dev only. The signed storage URLs carry their own signature; an
    Authorization header there would be rejected."""
    key = os.environ.get("TARDIS_API_KEY", "").strip()
    return {**UA, **({"Authorization": f"Bearer {key}"} if key else {})}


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
        with _no_redirect.open(urllib.request.Request(u, headers=tardis_headers()), timeout=60) as r:
            status = r.status
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
            return e.headers["Location"]
        _raise_for(e, u)
        # 401/403 (key), 404 (no such file) or anything else: stop rather than try the next file.
        raise SystemExit(f"HTTP {e.code} from Tardis for {u}: unexpected, stopping (nothing retried).")
    raise SystemExit(f"expected a redirect from {u}, got HTTP {status}: unexpected, stopping.")


def fetch(u: str, dest: Path, ledger: Path) -> int | None:
    """Downloads u to dest. The link is requested once; retries resume from the signed URL with a
    Range request, and the result is checked against the Content-Range total. The charge (the whole
    file, as soon as the link is issued) is written to the ledger on the first response."""
    signed = resolve(u)
    if signed is None:
        return None
    charged = False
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
                if not charged:
                    with open(ledger, "a") as lf:
                        lf.write(json.dumps({"url": u, "bytes": total, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
                    charged = True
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


def charged_so_far(ledger: Path) -> tuple[int, int]:
    """(total bytes charged, largest single file) according to the ledger."""
    if not ledger.exists():
        return 0, 0
    sizes = [json.loads(line)["bytes"] for line in ledger.read_text().splitlines() if line.strip()]
    return sum(sizes), max(sizes, default=0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", nargs="+", default=["BTCUSDT"])
    ap.add_argument("--days", nargs="+", default=DEV_DAYS + HOLDOUT_DAYS)
    ap.add_argument("--types", nargs="+", default=TYPES)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "raw")
    ap.add_argument("--budget-gib", type=float, default=55.0, help="stop before the ledger total could pass this")
    ap.add_argument("--stop-above-gib", type=float, default=3.0, help="stop after any single file larger than this")
    a = ap.parse_args()
    if not os.environ.get("TARDIS_API_KEY") and any(not d.endswith("-01") for d in a.days):
        raise SystemExit("set TARDIS_API_KEY (the trial's Data API key) in your shell: days other than the 1st need it")
    a.out.mkdir(parents=True, exist_ok=True)
    ledger = a.out / LEDGER_NAME
    budget = a.budget_gib * 2**30

    plan = [(url(t, sym, d), a.out / sym / t / f"{d}.csv.gz") for sym in a.symbols for d in a.days for t in a.types]
    for i, (u, dest) in enumerate(plan, 1):
        if dest.exists():
            continue  # finished earlier: no request
        total, largest = charged_so_far(ledger)
        guess = max(largest, 2 * 2**30) if largest == 0 else largest * 1.5  # next file's size is unknown until charged
        if total + guess > budget:
            raise SystemExit(f"stopping before {dest.relative_to(a.out)}: {total / 2**30:.2f} GiB charged so far, a new file "
                             f"could take it past the {a.budget_gib} GiB budget (raise --budget-gib only if you are sure)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        print(f"[{i}/{len(plan)}] {dest.relative_to(a.out)} (charged so far {total / 2**30:.2f} GiB)", flush=True)
        n = fetch(u, dest, ledger)
        print(f"    charged {n / 2**30:.3f} GiB", flush=True)
        if n > a.stop_above_gib * 2**30:
            raise SystemExit(f"stopping: {dest.relative_to(a.out)} was {n / 2**30:.2f} GiB, above --stop-above-gib "
                             f"{a.stop_above_gib}; check sizes before going on")
    total, _ = charged_so_far(ledger)
    print(f"done; {total / 2**30:.2f} GiB charged in total according to {ledger}")


if __name__ == "__main__":
    main()
