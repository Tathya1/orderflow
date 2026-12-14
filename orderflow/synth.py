"""Synthetic markets in Tardis CSV format, for testing the whole pipeline without real data.

The generator keeps a 1-tick-wide book with `levels` price levels per side. Events arrive at random
times; most change the size of a random level, some are small trades that leave the best level in
place, and some move the price by one tick:

    P(next move is up) = 0.5 + beta * qi1

where qi1 = (best bid size - best ask size) / (sum) at the moment of the move. With beta = 0 the book
carries no information about the next move, so any method that "finds" a signal is broken; with
beta > 0 a correct pipeline should recover an effect of about that size.

Writes incremental_book_L2, trades and book_snapshot_25 files exactly as Tardis lays them out
(including `is_snapshot` rows at the start and, optionally, a feed restart mid-way).
"""
from __future__ import annotations

import gzip
import io
from dataclasses import dataclass
from pathlib import Path

import numpy as np

BOOK_HEADER = "exchange,symbol,timestamp,local_timestamp,is_snapshot,side,price,amount\n"
TRADE_HEADER = "exchange,symbol,timestamp,local_timestamp,id,side,price,amount\n"
SNAP_HEADER = (
    "exchange,symbol,timestamp,local_timestamp,"
    + ",".join(f"asks[{n}].price,asks[{n}].amount,bids[{n}].price,bids[{n}].amount" for n in range(25))
    + "\n"
)


@dataclass
class SynthConfig:
    seed: int = 0
    beta: float = 0.0           # planted effect of qi1 on the direction of the next move
    seconds: float = 600.0      # length of the day
    rate: float = 200.0         # events per second
    p_move: float = 0.02        # share of events that move the price
    p_trade: float = 0.2        # share of events that are small trades
    levels: int = 30
    tick: float = 0.1
    start_price: float = 50_000.0
    start_us: int = 1_700_000_000_000_000
    restart_at: float | None = None  # seconds into the day at which the feed restarts (new snapshot)
    symbol: str = "SYNTHUSDT"


def _fmt(x: float) -> str:
    return repr(round(x, 10))


def generate(cfg: SynthConfig, out_dir: Path, name: str = "day") -> dict[str, Path]:
    """Writes <name>.book.csv.gz, <name>.trades.csv.gz and <name>.snap25.csv.gz; returns their paths."""
    rng = np.random.default_rng(cfg.seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    tick = cfg.tick
    ask0 = int(round(cfg.start_price / tick))
    bids = {ask0 - 1 - i: float(rng.integers(1, 400)) / 100 for i in range(cfg.levels)}
    asks = {ask0 + i: float(rng.integers(1, 400)) / 100 for i in range(cfg.levels)}

    book, trades, snaps = io.StringIO(), io.StringIO(), io.StringIO()
    book.write(BOOK_HEADER)
    trades.write(TRADE_HEADER)
    snaps.write(SNAP_HEADER)
    ex = f"synthetic,{cfg.symbol}"
    last_top: tuple | None = None
    trade_id = 0

    def row(ts: int, lt: int, snap: bool, side: str, t: int, amt: float) -> None:
        book.write(f"{ex},{ts},{lt},{'true' if snap else 'false'},{side},{_fmt(t * tick)},{_fmt(amt)}\n")

    def snapshot(ts: int, lt: int) -> None:
        for t in sorted(bids, reverse=True):
            row(ts, lt, True, "bid", t, bids[t])
        for t in sorted(asks):
            row(ts, lt, True, "ask", t, asks[t])

    def emit_top25(ts: int, lt: int) -> None:
        nonlocal last_top
        a = sorted(asks.items())[:25]
        b = sorted(bids.items(), reverse=True)[:25]
        top = (tuple(a), tuple(b))
        if top == last_top:
            return
        last_top = top
        cells = []
        for n in range(25):
            cells += [_fmt(a[n][0] * tick), _fmt(a[n][1])] if n < len(a) else ["", ""]
            cells += [_fmt(b[n][0] * tick), _fmt(b[n][1])] if n < len(b) else ["", ""]
        snaps.write(f"{ex},{ts},{lt}," + ",".join(cells) + "\n")

    ts = cfg.start_us
    lt = ts + 300
    snapshot(ts, lt)
    emit_top25(ts, lt)
    end = cfg.start_us + int(cfg.seconds * 1e6)
    restart = cfg.start_us + int(cfg.restart_at * 1e6) if cfg.restart_at is not None else None
    while True:
        ts += max(1, int(rng.exponential(1e6 / cfg.rate)))
        if ts >= end:
            break
        lt = max(lt, ts + int(rng.integers(200, 2000)))  # arrival latency; local time never goes back
        if restart is not None and ts >= restart:
            restart = None
            snapshot(ts, lt)  # Tardis marks a feed restart by a fresh snapshot
            emit_top25(ts, lt)
            continue
        u = rng.random()
        best_b, best_a = max(bids), min(asks)
        if u < cfg.p_move:
            qb, qa = bids[best_b], asks[best_a]
            qi1 = (qb - qa) / (qb + qa)
            up = rng.random() < 0.5 + cfg.beta * qi1
            trade_id += 1
            if up:  # a buyer takes the whole best ask; the next ask becomes best, a new bid joins at the old ask
                trades.write(f"{ex},{ts},{lt},{trade_id},buy,{_fmt(best_a * tick)},{_fmt(qa)}\n")
                del asks[best_a]
                row(ts, lt, False, "ask", best_a, 0.0)
                bids[best_a] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "bid", best_a, bids[best_a])
                far_b = min(bids)
                del bids[far_b]
                row(ts, lt, False, "bid", far_b, 0.0)
                new_a = max(asks) + 1
                asks[new_a] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "ask", new_a, asks[new_a])
            else:
                trades.write(f"{ex},{ts},{lt},{trade_id},sell,{_fmt(best_b * tick)},{_fmt(qb)}\n")
                del bids[best_b]
                row(ts, lt, False, "bid", best_b, 0.0)
                asks[best_b] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "ask", best_b, asks[best_b])
                far_a = max(asks)
                del asks[far_a]
                row(ts, lt, False, "ask", far_a, 0.0)
                new_b = min(bids) - 1
                bids[new_b] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "bid", new_b, bids[new_b])
        elif u < cfg.p_move + cfg.p_trade:
            # a small trade that leaves the level standing; the aggressor side is a fair coin
            buy = rng.random() < 0.5
            t = best_a if buy else best_b
            side_book = asks if buy else bids
            amt = min(side_book[t] / 2, float(rng.integers(1, 50)) / 100)
            trade_id += 1
            trades.write(f"{ex},{ts},{lt},{trade_id},{'buy' if buy else 'sell'},{_fmt(t * tick)},{_fmt(amt)}\n")
            side_book[t] = round(side_book[t] - amt, 8)
            row(ts, lt, False, "ask" if buy else "bid", t, side_book[t])
        else:
            if rng.random() < 0.5:
                t = int(rng.choice(list(bids)))
                bids[t] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "bid", t, bids[t])
            else:
                t = int(rng.choice(list(asks)))
                asks[t] = float(rng.integers(1, 400)) / 100
                row(ts, lt, False, "ask", t, asks[t])
        emit_top25(ts, lt)

    paths = {}
    for kind, buf in (("book", book), ("trades", trades), ("snap25", snaps)):
        p = out_dir / f"{name}.{kind}.csv.gz"
        with gzip.open(p, "wt", compresslevel=1) as f:
            f.write(buf.getvalue())
        paths[kind] = p
    return paths
