// Unit tests: book equivalence, CSV parsing, and the extractor's sampling, OFI and labels.
#include <zlib.h>

#include <cstdio>
#include <filesystem>
#include <functional>
#include <random>
#include <string>
#include <vector>

#include "orderflow/book.hpp"
#include "orderflow/extract.hpp"
#include "orderflow/tardis.hpp"

using namespace orderflow;
namespace fs = std::filesystem;

static int g_failed = 0, g_checks = 0;
#define CHECK(cond)                                                              \
    do {                                                                         \
        ++g_checks;                                                              \
        if (!(cond)) {                                                           \
            ++g_failed;                                                          \
            std::printf("  FAILED %s:%d: %s\n", __FILE__, __LINE__, #cond);     \
        }                                                                        \
    } while (0)

static std::vector<std::pair<const char*, std::function<void()>>>& registry() {
    static std::vector<std::pair<const char*, std::function<void()>>> r;
    return r;
}
struct Reg {
    Reg(const char* n, std::function<void()> f) { registry().emplace_back(n, std::move(f)); }
};
#define TEST(name)                          \
    static void name();                     \
    static Reg reg_##name(#name, name);     \
    static void name()

template <typename F>
static bool throws(F&& f, const char* needle = nullptr) {
    try {
        f();
    } catch (const std::exception& e) {
        return !needle || std::string(e.what()).find(needle) != std::string::npos;
    }
    return false;
}

static std::string temp_file(const std::string& name, const std::string& content, bool gz) {
    const fs::path p = fs::temp_directory_path() / ("orderflow_test_" + name);
    if (gz) {
        gzFile f = gzopen(p.c_str(), "wb");
        gzwrite(f, content.data(), static_cast<unsigned>(content.size()));
        gzclose(f);
    } else {
        FILE* f = std::fopen(p.c_str(), "wb");
        std::fwrite(content.data(), 1, content.size(), f);
        std::fclose(f);
    }
    return p.string();
}

// ------------------------------------------------------------------ books
TEST(ladder_matches_map_on_random_updates) {
    std::mt19937_64 rng(7);
    LadderBook lad;
    MapBook ref;
    std::int64_t mid = 1'000'000;
    std::vector<Level> a, b;
    for (int step = 0; step < 200'000; ++step) {
        if (step % 50'000 == 0) {  // occasional reset, as when the feed restarts
            lad.clear();
            ref.clear();
        }
        mid += static_cast<std::int64_t>(rng() % 3) - 1;
        const Side side = rng() % 2 ? Side::kBid : Side::kAsk;
        std::int64_t off = static_cast<std::int64_t>(rng() % 40);
        if (rng() % 1000 == 0) off += 100'000;  // far level: forces the ladder to grow
        const std::int64_t tick = side == Side::kBid ? mid - 1 - off : mid + 1 + off;
        const double size = rng() % 3 == 0 ? 0.0 : static_cast<double>(rng() % 1000) / 8.0;
        lad.set(side, tick, size);
        ref.set(side, tick, size);
        bool same = lad.has_bid() == ref.has_bid() && lad.has_ask() == ref.has_ask() && lad.levels(Side::kBid) == ref.levels(Side::kBid) &&
                    lad.levels(Side::kAsk) == ref.levels(Side::kAsk);
        if (same && lad.has_bid()) same = lad.best_bid() == ref.best_bid();
        if (same && lad.has_ask()) same = lad.best_ask() == ref.best_ask();
        if (same && step % 97 == 0) {
            for (Side s : {Side::kBid, Side::kAsk}) {
                lad.top(s, 25, a);
                ref.top(s, 25, b);
                same = same && a == b;
            }
        }
        if (!same) {
            CHECK(same);
            std::printf("  diverged at step %d\n", step);
            return;
        }
    }
    CHECK(true);
}

TEST(book_removing_absent_levels_is_harmless) {
    LadderBook lad;
    lad.set(Side::kBid, 100, 0.0);  // remove before anything exists
    CHECK(!lad.has_bid() && lad.levels(Side::kBid) == 0);
    lad.set(Side::kBid, 100, 2.0);
    lad.set(Side::kBid, 5'000'000, 0.0);  // far outside the stored range
    CHECK(lad.has_bid() && lad.best_bid().tick == 100 && lad.levels(Side::kBid) == 1);
    lad.set(Side::kBid, 100, 0.0);
    CHECK(!lad.has_bid());
}

// ------------------------------------------------------------------ parsing
TEST(tardis_readers_parse_gz_and_plain_and_reject_bad_input) {
    const std::string hdr = "exchange,symbol,timestamp,local_timestamp,is_snapshot,side,price,amount\n";
    const std::string body = "binance-futures,BTCUSDT,1000,1100,true,bid,100.1,2.5\r\nbinance-futures,BTCUSDT,1000,1100,true,ask,100.2,0.003";
    for (bool gz : {true, false}) {
        BookReader r(temp_file(gz ? "b.csv.gz" : "b.csv", hdr + body, gz), 0.1);
        BookRow row;
        CHECK(r.next(row) && row.ts == 1000 && row.local_ts == 1100 && row.snapshot && row.side == Side::kBid && row.tick == 1001 &&
              row.amount == 2.5);
        CHECK(r.next(row) && row.side == Side::kAsk && row.tick == 1002 && row.amount == 0.003);  // last line has no newline
        CHECK(!r.next(row));
    }
    CHECK(throws([] { BookReader r(temp_file("bad.csv", "a,b\n", false), 0.1); }, "header"));
    CHECK(throws([&] {
        BookReader r(temp_file("off.csv", hdr + "x,y,1,1,false,bid,100.15,1\n", false), 0.1);
        BookRow row;
        r.next(row);
    }, "not a multiple of tick"));
    CHECK(throws([&] {
        BookReader r(temp_file("side.csv", hdr + "x,y,1,1,false,buy,100.1,1\n", false), 0.1);
        BookRow row;
        r.next(row);
    }, "bad side"));
    TradeReader t(temp_file("t.csv", "exchange,symbol,timestamp,local_timestamp,id,side,price,amount\nx,y,5,6,9,sell,100.3,1.5\n", false), 0.1);
    TradeRow tr;
    CHECK(t.next(tr) && tr.aggressor == -1 && tr.tick == 1003 && tr.amount == 1.5 && tr.local_ts == 6);
}

// ------------------------------------------------------------------ extractor
namespace {
BookRow br(std::int64_t lt, bool snap, Side s, std::int64_t tick, double amt) { return {lt, lt, snap, s, tick, amt}; }
TradeRow trd(std::int64_t lt, int aggr, double amt) { return {lt, lt, aggr, 0, amt}; }
}  // namespace

TEST(extractor_samples_causally_and_labels_next_mid_move) {
    ExtractConfig cfg;
    cfg.grid_us = 100;
    cfg.offsets_us = {50, 250};
    Extractor<LadderBook> ex(cfg);
    ex.book_row(br(5, false, Side::kBid, 99, 1));  // before any snapshot: skipped
    // snapshot at t=10: bid 100 x 3, ask 102 x 1 (mid2 = 202)
    ex.book_row(br(10, true, Side::kBid, 100, 3));
    ex.book_row(br(10, true, Side::kBid, 99, 4));
    ex.book_row(br(10, true, Side::kAsk, 102, 1));
    ex.trade_row(trd(60, +1, 0.5));
    // exactly at grid time 200: ask improves to 101 (mid2 = 201) -- must be included in t=200
    ex.book_row(br(200, false, Side::kAsk, 101, 2));
    ex.trade_row(trd(201, -1, 0.25));  // after t=200: not in t=200
    // t=330: bid 100 removed -> best bid 99 (mid2 = 200)
    ex.book_row(br(330, false, Side::kBid, 100, 0));
    ex.book_row(br(420, false, Side::kBid, 99, 6));  // size change only
    ex.trade_row(trd(500, +1, 1.0));                  // closes the grid at t=500
    ex.finish();
    const Columns& c = ex.columns();
    CHECK(ex.stats().skipped_before_snapshot == 1 && ex.stats().snapshots == 1);
    // grid points 100, 200, 300, 400, 500
    CHECK(c.t.size() == 5 && c.t[0] == 100 && c.t[4] == 500);
    CHECK(c.bid[0] == 100 && c.ask[0] == 102 && c.bid_sz[0] == 3 && c.bid_sz5[0] == 7);
    CHECK(c.cum_buy[0] == 0.5 && c.cum_sell[0] == 0 && c.n_buy[0] == 1);
    CHECK(c.ask[1] == 101 && c.ask_sz[1] == 2);   // event at t=200 is in sample t=200
    CHECK(c.cum_sell[1] == 0 && c.cum_sell[2] == 0.25);  // trade at 201 only from t=300
    CHECK(c.bid[3] == 99 && c.bid_sz[3] == 4);    // the update at 420 is after t=400
    CHECK(c.bid_sz[4] == 6 && c.cum_buy[4] == 1.5);  // ...and in t=500, as is the trade at exactly 500
    // labels: next mid change after t
    CHECK(c.next_dir[0] == -1 && c.next_dt[0] == 100);  // 202 -> 201 at t=200
    CHECK(c.next_dir[1] == -1 && c.next_dt[1] == 130);  // 201 -> 200 at t=330
    CHECK(c.next_dir[2] == -1 && c.next_dt[2] == 30);
    CHECK(c.next_dir[3] == 0 && c.next_dt[3] == -1);    // no mid change after t=400
    // offsets: mid2 at t+50 and t+250
    CHECK(c.mid2_off[0][0] == 202 && c.mid2_off[1][0] == 200);  // mid at t=150 and at t=350
    // OFI: at t=200 the ask improved to 101 with size 2: e = -2 (ask price fell: -q_a new)
    CHECK(c.cum_ofi[0] == 0 && c.cum_ofi[1] == -2);
    CHECK(c.cum_ofi[2] == -2);
    // at t=330 best bid fell from 100 (3) to 99 (4): e = -3 (old bid queue removed)
    CHECK(c.cum_ofi[3] == -5);
    // at t=420 bid 99 grew 4 -> 6 at the same price: e = +6 - 4 = +2
    CHECK(c.cum_ofi[4] == -3);
}

TEST(extractor_offsets_are_lookups_of_the_latest_mid) {
    ExtractConfig cfg;
    cfg.grid_us = 100;
    cfg.offsets_us = {250};
    Extractor<MapBook> ex(cfg);
    ex.book_row(br(10, true, Side::kBid, 100, 1));
    ex.book_row(br(10, true, Side::kAsk, 102, 1));
    ex.book_row(br(300, false, Side::kAsk, 101, 1));
    ex.book_row(br(330, false, Side::kBid, 101, 0));  // remove? bid 101 never existed: no change
    ex.book_row(br(400, false, Side::kBid, 99, 1));
    ex.finish();
    const Columns& c = ex.columns();
    // t=100 -> t+250=350: mid2 is 100+101 = 201 (ask moved at 300)
    CHECK(c.mid2_off[0][0] == 201);
    // t=200 -> 450: still 201
    CHECK(c.mid2_off[0][1] == 201);
}

TEST(extractor_restarts_on_new_snapshot_and_never_labels_across_it) {
    ExtractConfig cfg;
    cfg.grid_us = 100;
    cfg.offsets_us = {150};
    Extractor<LadderBook> ex(cfg);
    ex.book_row(br(10, true, Side::kBid, 100, 1));
    ex.book_row(br(10, true, Side::kAsk, 102, 1));
    ex.book_row(br(50, false, Side::kAsk, 103, 1));  // no mid change (102 still best)
    // feed restart at 150 with a different book
    ex.book_row(br(150, true, Side::kBid, 200, 1));
    ex.book_row(br(150, true, Side::kAsk, 202, 1));
    ex.book_row(br(260, false, Side::kAsk, 201, 1));
    ex.finish();
    const Columns& c = ex.columns();
    CHECK(ex.stats().snapshots == 2);
    CHECK(c.epoch[0] == 1 && c.epoch[1] == 2);
    CHECK(c.next_dir[0] == 0);                       // the jump to 200/202 is a restart, not a move
    CHECK(c.mid2_off[0][0] == INT64_MIN);            // t+150 = 250 is in the next epoch
    CHECK(c.next_dir[1] == -1 && c.next_dt[1] == 60);
    CHECK(c.cum_ofi[1] == c.cum_ofi[0]);             // no OFI across the restart
}

TEST(extractor_marks_crossed_books_invalid_and_stops_labels_there) {
    ExtractConfig cfg;
    cfg.grid_us = 100;
    Extractor<LadderBook> ex(cfg);
    ex.book_row(br(10, true, Side::kBid, 100, 1));
    ex.book_row(br(10, true, Side::kAsk, 102, 1));
    ex.book_row(br(150, false, Side::kBid, 103, 1));  // crossed: bid 103 > ask 102
    ex.book_row(br(250, false, Side::kBid, 103, 0));  // uncrossed again: 100/102
    ex.book_row(br(350, false, Side::kAsk, 101, 1));
    ex.finish();
    const Columns& c = ex.columns();
    CHECK(c.valid[0] == 1 && c.valid[1] == 0 && c.valid[2] == 1);
    CHECK(c.next_dir[0] == 0);  // the next event makes the book invalid: no label
    CHECK(c.next_dir[2] == -1 && c.next_dt[2] == 50);
    CHECK(ex.stats().crossed_batches == 1);
}

int main() {
    for (auto& [name, fn] : registry()) {
        const int before = g_failed;
        fn();
        std::printf("%s %s\n", g_failed == before ? "ok  " : "FAIL", name);
    }
    std::printf("%zu tests, %d checks, %d failed\n", registry().size(), g_checks, g_failed);
    return g_failed == 0 ? 0 : 1;
}
