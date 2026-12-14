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

Every file is recorded once in data/raw/charged.jsonl with its full size, and the script stops
before a new file could take the total past --budget-gib (default 50 GiB = 53.7 GB; the trial's 60 GB
is decimal, about 55.9 GiB, and the usage page may also count the stopped first request).

Tardis's rules for these files (docs.tardis.dev/downloadable-csv-files/api and /api/rate-limits, and
its official client tardis-dev 5.1.3, tardis_dev/_http.py), which this script is built around:
- datasets.tardis.dev answers in one of two ways, and the docs don't say which account gets which.
  The official client's comment: "A low-cost account gets a storage redirect that stays valid for two
  hours, and every redirect counts the whole dataset toward its transfer limit." Keyless requests got
  the redirect; the trial key got the file directly (HTTP 200, 2026-12-14).
  - redirect: a 302 to a signed storage URL. The whole file is charged when the link is issued, even
    if only 1 byte is read; further parts come from that URL at no extra cost.
  - direct: the file itself, 206 for a Range request (200 if the range is ignored), with an x-md5
    header. Transfer limits count "compressed data sent"; the official client resumes and splits
    large files with Range requests to datasets.tardis.dev itself.
- "HEAD requests return HTTP 404", so file sizes cannot be checked for free.
- Over the limit, requests get HTTP 429 "This account has reached its data transfer limit".

So: files are never sized before downloading; every request asks for a range; a redirect is
followed once and every retry goes to that signed URL; a direct transfer resumes from the last byte
received; the file must start like gzip and match Tardis's MD5; and anything unexpected (4xx, 429,
a redirect mid-file, a mismatched range) stops the run instead of moving to the next file.
History: on 2026-12-14 a keyless probe that sized every file charged 66 files (18 GiB) and saved
nothing; later that day the first keyed request was answered directly (200), which the previous
version did not expect, so it stopped after reading the headers.
"""
import argparse
import hashlib
import http.client
import json
import os
import ssl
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


def _open(u: str, start: int, to_tardis: bool):
    """One GET for bytes start.. of u, never following a redirect. The key goes only to Tardis."""
    h = {**(tardis_headers() if to_tardis else UA), "Range": f"bytes={start}-", "Accept-Encoding": "gzip"}
    return _no_redirect.open(urllib.request.Request(u, headers=h), timeout=120)


class _ShortRead(Exception):
    pass


def _charge(ledger: Path, u: str, nbytes: int, path: str):
    with open(ledger, "a") as lf:
        lf.write(json.dumps({"url": u, "bytes": nbytes, "path": path, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")


def fetch(u: str, dest: Path, ledger: Path) -> int:
    """Downloads u to dest. Tardis answers in one of two ways (its official client, tardis-dev 5.1.3,
    handles both the same way):
    - direct: datasets.tardis.dev sends the file itself (206 for our Range request, or 200 if it ignores
      the range), with an x-md5 header. Transfer counts the compressed data sent; an interrupted
      transfer resumes with a Range request to datasets.tardis.dev for the remaining bytes only.
    - redirect: a 302 to a signed storage URL, valid 2 h, which charges the whole file at once; every
      retry goes to that signed URL, never back to Tardis.
    The file is charged once in the ledger (its full size, on the first response). Anything else (a
    redirect mid-file, a mismatched range, not gzip, a wrong MD5, 4xx) stops the run."""
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.unlink(missing_ok=True)  # never append to bytes from an earlier run
    src, to_tardis, path, total, md5, charged = u, True, None, None, None, False
    attempt = 0
    while attempt < 6:
        have = tmp.stat().st_size if tmp.exists() else 0
        try:
            with _open(src, have, to_tardis) as r:
                cr = r.headers.get("Content-Range")
                if r.status == 206 and cr and cr.startswith(f"bytes {have}-"):
                    size = int(cr.rsplit("/", 1)[1])
                elif r.status == 200 and have == 0 and r.headers.get("Content-Length"):
                    size = int(r.headers["Content-Length"])  # range ignored: the whole file
                else:
                    raise SystemExit(f"unexpected answer for {u} at byte {have}: HTTP {r.status}, Content-Range {cr!r}; "
                                     f"stopping ({tmp} kept)")
                # urllib never decompresses, so "gzip" here still means the raw .csv.gz bytes (checked below)
                if r.headers.get("Content-Encoding") not in (None, "", "identity", "gzip"):
                    raise SystemExit(f"unexpected Content-Encoding {r.headers['Content-Encoding']!r} for {u}; stopping")
                if total is not None and size != total:
                    raise SystemExit(f"{u} changed size during the download ({total} -> {size}); stopping")
                total = size
                path = path or "direct"
                md5 = md5 or r.headers.get("x-md5") or r.headers.get("x-amz-meta-md5")
                if not charged:
                    _charge(ledger, u, total, path)
                    charged = True
                with open(tmp, "ab") as f:
                    first = have == 0
                    while chunk := r.read(1 << 20):
                        if first:
                            if chunk[:2] != b"\x1f\x8b":
                                raise SystemExit(f"{u} did not start with a gzip header; stopping")
                            first = False
                        f.write(chunk)
            got = tmp.stat().st_size
            if got != total:
                raise _ShortRead(f"got {got} of {total} bytes")
            if md5 and len(md5.strip('"')) == 32:
                h = hashlib.md5()
                with open(tmp, "rb") as f:
                    while block := f.read(1 << 20):
                        h.update(block)
                actual = h.hexdigest()
                if actual != md5.strip('"').lower():
                    raise SystemExit(f"MD5 mismatch for {u} ({actual} != {md5}); stopping ({tmp} kept)")
                print(f"    md5 ok ({actual})", flush=True)
            else:
                print("    no md5 sent by Tardis; size and gzip header checked only", flush=True)
            tmp.rename(dest)
            return total
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 303, 307, 308) and loc and src == u and path is None:
                src, to_tardis, path = loc, False, "redirect"  # whole file charged now; use only this URL
                continue
            if e.code == 416 and have and have == total:
                tmp.rename(dest)
                return have
            if to_tardis:
                _raise_for(e, u)  # 429: quota message
            where = "Tardis" if to_tardis else "the signed storage URL (expired after 2 h?)"
            raise SystemExit(f"HTTP {e.code} from {where} for {u} at byte {have}: stopping, nothing retried ({tmp} kept)")
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError, ssl.SSLError, _ShortRead) as e:
            attempt += 1
            wait = 10 * 2**attempt
            print(f"  transfer broke at {tmp.stat().st_size if tmp.exists() else 0} bytes ({e}); retry {attempt} in {wait}s, "
                  f"resuming from that byte via the {'Tardis URL' if to_tardis else 'same signed URL'}", flush=True)
            time.sleep(wait)
    raise SystemExit(f"failed to download {u} after 6 retries; {tmp} kept")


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
    ap.add_argument("--budget-gib", type=float, default=50.0, help="stop before the ledger total could pass this")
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
