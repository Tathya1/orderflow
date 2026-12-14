"""A slow, independent Python re-implementation of the C++ extractor, used only in tests to check the
C++ output column by column on small files."""
from __future__ import annotations

import csv
import gzip
from bisect import bisect_right

import numpy as np

INVALID = np.iinfo(np.int64).min


def _rows(path):
    with gzip.open(path, "rt") as f:
        r = csv.reader(f)
        next(r)
        yield from r


def extract(book_path, trades_path, tick: float, grid_us: int, offsets_us: list[int]) -> dict[str, np.ndarray]:
    events = []  # (local_ts, kind order, payload); book before trades on ties
    for i, r in enumerate(_rows(book_path)):
        events.append((int(r[3]), 0, i, ("b", int(r[2]), r[4] == "true", r[5], round(float(r[6]) / tick), float(r[7]))))
    if trades_path:
        for i, r in enumerate(_rows(trades_path)):
            events.append((int(r[3]), 1, i, ("t", r[5], float(r[7]))))
    # stable merge: each file is already in local-time order
    events.sort(key=lambda e: (e[0], e[1], e[2]))

    bids, asks = {}, {}
    started = prev_snap = False
    epoch = 0
    cum_ofi = cum_buy = cum_sell = 0.0
    n_buy = n_sell = 0
    prev_l1 = None
    mids = []  # (t, mid2 or INVALID, epoch)
    out = {k: [] for k in ["t", "epoch", "valid", "bid", "ask", "bid_sz", "ask_sz", "bid_sz5", "ask_sz5", "bid_sz10", "ask_sz10",
                           "cum_ofi", "cum_buy", "cum_sell", "n_buy", "n_sell"]}
    next_grid = None

    def valid():
        return started and bids and asks and max(bids) < min(asks)

    def sample(t):
        out["t"].append(t)
        out["epoch"].append(epoch)
        ok = valid()
        out["valid"].append(1 if ok else 0)
        b = sorted(bids.items(), reverse=True)[:10] if ok else []
        a = sorted(asks.items())[:10] if ok else []
        out["bid"].append(b[0][0] if ok else 0)
        out["ask"].append(a[0][0] if ok else 0)
        for side, lv in (("bid", b), ("ask", a)):
            out[f"{side}_sz"].append(sum(s for _, s in lv[:1]))
            out[f"{side}_sz5"].append(sum(s for _, s in lv[:5]))
            out[f"{side}_sz10"].append(sum(s for _, s in lv[:10]))
        out["cum_ofi"].append(cum_ofi)
        out["cum_buy"].append(cum_buy)
        out["cum_sell"].append(cum_sell)
        out["n_buy"].append(n_buy)
        out["n_sell"].append(n_sell)

    def end_batch(t):
        nonlocal prev_l1, cum_ofi
        if not started:
            return
        if not valid():
            prev_l1 = None
            if not mids or mids[-1][1] != INVALID or mids[-1][2] != epoch:
                mids.append((t, INVALID, epoch))
            return
        bt, at = max(bids), min(asks)
        b, a = (bt, bids[bt]), (at, asks[at])
        if prev_l1 is not None:
            pb, pa = prev_l1
            e = 0.0
            if b[0] >= pb[0]:
                e += b[1]
            if b[0] <= pb[0]:
                e -= pb[1]
            if a[0] <= pa[0]:
                e -= a[1]
            if a[0] >= pa[0]:
                e += pa[1]
            cum_ofi += e
        m2 = bt + at
        if not mids or mids[-1][2] != epoch or mids[-1][1] != m2:
            mids.append((t, m2, epoch))
        prev_l1 = (b, a)

    batch_t = None
    open_batch = False
    last_t = None

    def emit_until(upto):
        nonlocal next_grid
        if not started:
            return
        if next_grid is None:
            next_grid = (batch_t // grid_us + 1) * grid_us
        while next_grid <= upto:
            sample(next_grid)
            next_grid += grid_us

    for lt, _, _, ev in events:
        last_t = lt
        if ev[0] == "b":
            _, ts, snap, side, tk, amt = ev
            if not open_batch or lt != batch_t:
                if open_batch:
                    end_batch(batch_t)
                emit_until(lt - 1)
                batch_t, open_batch = lt, True
            if snap:
                if not prev_snap:
                    bids.clear()
                    asks.clear()
                    epoch += 1
                    prev_l1 = None
                    started = True
            elif not started:
                prev_snap = False
                continue
            prev_snap = snap
            book = bids if side == "bid" else asks
            if amt == 0:
                book.pop(tk, None)
            else:
                book[tk] = amt
        else:
            if open_batch and lt != batch_t:
                end_batch(batch_t)
                open_batch = False
            emit_until(lt - 1)
            _, side, amt = ev
            if side == "buy":
                cum_buy += amt
                n_buy += 1
            elif side == "sell":
                cum_sell += amt
                n_sell += 1
    if open_batch:
        end_batch(batch_t)
    emit_until(last_t)

    res = {k: np.array(v, dtype=float if k.endswith("sz") or "sz" in k or k.startswith("cum") else np.int64) for k, v in out.items()}
    n = len(res["t"])
    nd, ndt = np.zeros(n, np.int64), np.full(n, -1, np.int64)
    times = [m[0] for m in mids]
    offs = {o: np.full(n, INVALID, np.int64) for o in offsets_us}
    for i in range(n):
        t = res["t"][i]
        j = bisect_right(times, t)
        if res["valid"][i]:
            m2 = res["bid"][i] + res["ask"][i]
            for k in range(j, len(mids)):
                if mids[k][2] != res["epoch"][i] or mids[k][1] == INVALID:
                    break
                if mids[k][1] != m2:
                    nd[i] = 1 if mids[k][1] > m2 else -1
                    ndt[i] = mids[k][0] - t
                    break
        for o in offsets_us:
            jj = bisect_right(times, t + o) - 1
            if jj >= 0 and mids[jj][2] == res["epoch"][i] and mids[jj][1] != INVALID:
                offs[o][i] = mids[jj][1]
    res["next_dir"], res["next_dt"] = nd, ndt
    for o in offsets_us:
        res[f"mid2_off{o // 1000}ms"] = offs[o]
    return res
