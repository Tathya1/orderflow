"""End-to-end tests on synthetic markets: the C++ tool, the Python reference, and the statistics.

These are the checks that must pass before any real result is believed (docs/PLAN.md, "Null checks
and leak tests"): a planted effect is recovered, no effect is found when none is planted, shuffled
labels score at chance, a deliberately leaked feature is caught, and features never look ahead.
"""
import gzip
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from orderflow import analysis, refbook
from orderflow.dataset import FEATURES, build, load_days
from orderflow.evaluate import Spec, fixed_folds, leak_canary, summarise, walk_folds, walk_forward
from orderflow.synth import SynthConfig, generate

ROOT = Path(__file__).resolve().parent.parent
BIN = Path(os.environ.get("ORDERFLOW_CPP", ROOT / "build" / "orderflow_cpp"))
pytestmark = pytest.mark.skipif(not BIN.exists(), reason="build the C++ tool first (cmake -S . -B build && cmake --build build)")
OFFSETS = "10,50,1010,1050,5010,5050,30010,30050"


def extract(paths, out: Path, offsets=OFFSETS):
    subprocess.run([str(BIN), "extract", "--book", str(paths["book"]), "--trades", str(paths["trades"]), "--tick", "0.1",
                    "--out", str(out), "--offsets-ms", offsets], check=True, capture_output=True)


@pytest.fixture(scope="session")
def markets(tmp_path_factory):
    """Ten synthetic days with a planted effect and ten without (400 s each)."""
    root = tmp_path_factory.mktemp("markets")
    out = {}
    for label, beta in (("planted", 0.4), ("null", 0.0)):
        days = []
        for i in range(10):
            day = f"2024-{i + 1:02d}-01"
            p = generate(SynthConfig(seed=1000 * (beta > 0) + i, beta=beta, seconds=400), root / "raw" / label, day)
            extract(p, root / label / day)
            days.append(day)
        out[label] = (root / label, days)
    return out


def test_cpp_matches_python_reference(tmp_path):
    p = generate(SynthConfig(seed=5, beta=0.3, seconds=90, restart_at=45), tmp_path, "x")
    extract(p, tmp_path / "x", "10,50,1010")
    ref = refbook.extract(p["book"], p["trades"], 0.1, 100_000, [10_000, 50_000, 1_010_000])
    assert len(ref) == 21
    for name, want in ref.items():
        got = np.load(tmp_path / "x" / f"{name}.npy")
        assert got.shape == want.shape, name
        if got.dtype.kind == "f":
            np.testing.assert_allclose(got, want, err_msg=name)
        else:
            np.testing.assert_array_equal(got, want, err_msg=name)


def test_verify_matches_snapshots_and_catches_a_corrupted_update(tmp_path):
    p = generate(SynthConfig(seed=9, seconds=60, restart_at=30), tmp_path, "v")
    ok = subprocess.run([str(BIN), "verify", "--book", str(p["book"]), "--snap25", str(p["snap25"]), "--tick", "0.1"],
                        capture_output=True, text=True)
    assert ok.returncode == 0 and "(1.000000)" in ok.stdout
    # change one size in the middle of the book file: the rebuild must stop matching
    lines = gzip.open(p["book"], "rt").read().splitlines()
    i = len(lines) // 2
    f = lines[i].split(",")
    f[7] = repr(float(f[7]) + 1.0)
    lines[i] = ",".join(f)
    bad = tmp_path / "bad.book.csv.gz"
    with gzip.open(bad, "wt") as g:
        g.write("\n".join(lines) + "\n")
    r = subprocess.run([str(BIN), "verify", "--book", str(bad), "--snap25", str(p["snap25"]), "--tick", "0.1"], capture_output=True, text=True)
    assert r.returncode == 1 and "mismatch" in r.stdout


def test_features_never_look_ahead(markets, tmp_path):
    """Truncating the day must not change any feature on the rows that remain."""
    root, days = markets["planted"]
    full = build(root / days[0])
    cut = tmp_path / "cut"
    cut.mkdir()
    n = 2500
    for p in (root / days[0]).glob("*.npy"):
        np.save(cut / p.name, np.load(p)[:n])
    shutil.copy(root / days[0] / "meta.json", cut / "meta.json")
    part = build(cut)
    for f in FEATURES:
        np.testing.assert_allclose(full[f].to_numpy()[:n], part[f].to_numpy(), equal_nan=True, err_msg=f)


def test_planted_effect_is_found_and_null_is_not(markets):
    res = {}
    for label in ("planted", "null"):
        root, days = markets[label]
        df = load_days(root, days)
        r = walk_forward(df, walk_folds(days, 4), Spec("dir", "y_dir", ["qi1"]))
        res[label] = summarise(r, "auc")
    assert res["planted"]["lo"] > 0.62  # beta 0.4 gives about 0.67
    assert res["null"]["lo"] < 0.5 < res["null"]["hi"] and abs(res["null"]["mean"] - 0.5) < 0.01


def test_planted_effect_has_the_right_size(markets):
    """The generator sets P(up) = 0.5 + 0.4 * qi1 at the moment of the move. Where the move follows the
    sample within 50 ms, qi1 has had little time to change, so the fitted slope should be close to
    0.4; over all rows it is flatter, because the book keeps changing before the move."""
    root, days = markets["planted"]
    df = load_days(root, days).dropna(subset=["qi1", "y_dir"])
    near = df[df["y_next_dt_ms"] < 50]
    slope_near = np.polyfit(near["qi1"], near["y_dir"], 1)[0]
    slope_all = np.polyfit(df["qi1"], df["y_dir"], 1)[0]
    assert 0.32 < slope_near < 0.46
    assert 0.1 < slope_all < slope_near


def test_shuffled_labels_and_leak_canary(markets):
    root, days = markets["planted"]
    df = load_days(root, days)
    folds = walk_folds(days, 4)
    shuffled = summarise(walk_forward(df, folds, Spec("dir", "y_dir"), shuffle_labels=True), "auc")
    assert abs(shuffled["mean"] - 0.5) < 0.01
    assert leak_canary(df, folds, "y_ret_5s_lat0") > 0.9
    assert leak_canary(df, folds, "y_dir") > 0.9


def test_full_analysis_runs_for_both_schemes(markets):
    root, days = markets["planted"]
    df = load_days(root, days)
    dev = analysis.run(df, walk_folds(days, 6), days[:6], lgbm=True, log=lambda *_: None)
    best = max(r["auc"] for r in dev["direction"])
    assert best > 0.62
    costs = {(c["horizon_s"], c["latency_ms"]) for c in dev["costs"]}
    assert (1, 0) in costs and (5, 500) in costs and (1, 10) in costs
    hold = analysis.run(df, fixed_folds(days[:6], days[6:]), days[:6], lgbm=False, log=lambda *_: None)
    assert {r["days"] for r in hold["direction"]} == {4}
    assert analysis.describe(df)["one_tick_spread_share"] == 1.0
