"""The downloader against a local fake Tardis: one link per file, the key only sent to Tardis,
resumes from the signed URL, a ledger of charges, a budget stop, and a hard stop on HTTP 429."""
import http.server
import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import download as d  # noqa: E402

DATA = bytes(range(256)) * 4000  # ~1 MB


@pytest.fixture()
def fake(monkeypatch):
    seen = {"link": 0, "signed": 0, "auth_on_link": [], "auth_on_signed": []}
    state = {"cut": True}

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/quota"):
                b = json.dumps({"message": "This account has reached its data transfer limit.", "retryAfterSeconds": 99}).encode()
                self.send_response(429)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
                return
            if self.path.startswith("/denied"):
                seen["link"] += 1
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if self.path.startswith("/link"):
                seen["link"] += 1
                seen["auth_on_link"].append(self.headers.get("Authorization"))
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{srv.server_port}/signed?Signature=x")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            seen["signed"] += 1
            seen["auth_on_signed"].append(self.headers.get("Authorization"))
            start = int(self.headers["Range"].split("=")[1].split("-")[0])
            body = DATA[start:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if state["cut"]:  # first transfer drops half way
                state["cut"] = False
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.connection.shutdown(2)
                return
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    monkeypatch.setenv("TARDIS_API_KEY", "TEST-KEY")
    yield f"http://127.0.0.1:{srv.server_port}", seen
    srv.shutdown()


def test_one_link_per_file_key_only_to_tardis_and_ledger(fake, tmp_path):
    base, seen = fake
    ledger = tmp_path / "charged.jsonl"
    n = d.fetch(base + "/link/a.csv.gz", tmp_path / "a.csv.gz", ledger)
    assert n == len(DATA) and (tmp_path / "a.csv.gz").read_bytes() == DATA
    assert seen["link"] == 1 and seen["signed"] == 2  # resumed from the same signed URL after the cut
    assert seen["auth_on_link"] == ["Bearer TEST-KEY"] and seen["auth_on_signed"] == [None, None]
    assert d.charged_so_far(ledger) == (len(DATA), len(DATA))  # charged once, not per attempt


def test_quota_error_stops_the_run(fake, tmp_path):
    base, _ = fake
    with pytest.raises(SystemExit, match="data transfer limit"):
        d.fetch(base + "/quota/x.csv.gz", tmp_path / "x.csv.gz", tmp_path / "l.jsonl")


def test_budget_stops_before_a_new_link(tmp_path, monkeypatch):
    monkeypatch.setenv("TARDIS_API_KEY", "k")
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "charged.jsonl").write_text(json.dumps({"url": "u", "bytes": 3 * 2**30}) + "\n")
    monkeypatch.setattr(sys, "argv", ["download.py", "--out", str(raw), "--budget-gib", "5"])
    monkeypatch.setattr(d, "resolve", lambda u: pytest.fail("must not request a link over budget"))
    with pytest.raises(SystemExit, match="budget"):
        d.main()


def test_refuses_trial_days_without_a_key(tmp_path, monkeypatch):
    monkeypatch.delenv("TARDIS_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["download.py", "--out", str(tmp_path)])
    with pytest.raises(SystemExit, match="TARDIS_API_KEY"):
        d.main()


def test_unexpected_status_from_tardis_stops_the_run(fake, tmp_path):
    base, seen = fake
    with pytest.raises(SystemExit, match="HTTP 401"):
        d.fetch(base + "/denied/a.csv.gz", tmp_path / "a.csv.gz", tmp_path / "l.jsonl")
    assert seen["link"] == 1 and not (tmp_path / "l.jsonl").exists()
