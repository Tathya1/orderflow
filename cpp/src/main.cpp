// orderflow_cpp: command-line front end.
//
//   orderflow_cpp extract --book B.csv.gz [--trades T.csv.gz] --tick 0.1 --out DIR
//                         [--grid-ms 100] [--offsets-ms 10,50,1010,...] [--impl ladder|map]
//       writes DIR/<column>.npy for every column (see extract.hpp) and DIR/meta.json
//   orderflow_cpp verify  --book B.csv.gz --snap25 S.csv.gz --tick 0.1 [--impl ladder|map] [--max-report 5]
//       rebuilds the book and compares its top 25 levels with every book_snapshot_25 row
//   orderflow_cpp bench   --book B.csv.gz --tick 0.1 [--max-rows N]
//       parses once, then replays the updates through both books and reports throughput and
//       per-batch latency percentiles
#include <algorithm>
#include <chrono>
#include <cinttypes>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#include "orderflow/book.hpp"
#include "orderflow/extract.hpp"
#include "orderflow/npy.hpp"
#include "orderflow/tardis.hpp"

using namespace orderflow;
namespace fs = std::filesystem;
using Clock = std::chrono::steady_clock;

namespace {

using Opts = std::map<std::string, std::string>;

Opts parse_opts(int argc, char** argv, int first) {
    Opts o;
    for (int i = first; i < argc; ++i) {
        std::string k = argv[i];
        if (k.rfind("--", 0) != 0 || i + 1 >= argc) throw std::runtime_error("expected --key value, got '" + k + "'");
        o[k.substr(2)] = argv[++i];
    }
    return o;
}

const std::string& need(const Opts& o, const char* k) {
    auto it = o.find(k);
    if (it == o.end()) throw std::runtime_error(std::string("missing --") + k);
    return it->second;
}

std::vector<std::int64_t> parse_list_ms(const std::string& s) {
    std::vector<std::int64_t> v;
    std::stringstream ss(s);
    for (std::string x; std::getline(ss, x, ',');)
        if (!x.empty()) v.push_back(static_cast<std::int64_t>(std::stod(x) * 1000.0));
    return v;
}

double secs(Clock::time_point a) { return std::chrono::duration<double>(Clock::now() - a).count(); }

// ---------------------------------------------------------------- extract
template <typename Book>
int extract(const Opts& o) {
    ExtractConfig cfg;
    cfg.tick = std::stod(need(o, "tick"));
    if (o.count("grid-ms")) cfg.grid_us = static_cast<std::int64_t>(std::stod(o.at("grid-ms")) * 1000.0);
    if (o.count("offsets-ms")) cfg.offsets_us = parse_list_ms(o.at("offsets-ms"));
    const fs::path out = need(o, "out");
    fs::create_directories(out);

    const auto t0 = Clock::now();
    Extractor<Book> ex(cfg);
    BookReader book(need(o, "book"), cfg.tick);
    std::optional<TradeReader> trades;
    if (o.count("trades")) trades.emplace(o.at("trades"), cfg.tick);

    BookRow b;
    TradeRow tr;
    bool hb = book.next(b), ht = trades && trades->next(tr);
    while (hb || ht) {  // merge by local_timestamp; book first on ties
        if (hb && (!ht || b.local_ts <= tr.local_ts)) {
            ex.book_row(b);
            hb = book.next(b);
        } else {
            ex.trade_row(tr);
            ht = trades->next(tr);
        }
    }
    ex.finish();
    const Columns& c = ex.columns();
    const ExtractStats& st = ex.stats();

    write_npy(out / "t.npy", c.t);
    write_npy(out / "epoch.npy", c.epoch);
    write_npy(out / "valid.npy", c.valid);
    write_npy(out / "bid.npy", c.bid);
    write_npy(out / "ask.npy", c.ask);
    write_npy(out / "bid_sz.npy", c.bid_sz);
    write_npy(out / "ask_sz.npy", c.ask_sz);
    write_npy(out / "bid_sz5.npy", c.bid_sz5);
    write_npy(out / "ask_sz5.npy", c.ask_sz5);
    write_npy(out / "bid_sz10.npy", c.bid_sz10);
    write_npy(out / "ask_sz10.npy", c.ask_sz10);
    write_npy(out / "cum_ofi.npy", c.cum_ofi);
    write_npy(out / "cum_buy.npy", c.cum_buy);
    write_npy(out / "cum_sell.npy", c.cum_sell);
    write_npy(out / "n_buy.npy", c.n_buy);
    write_npy(out / "n_sell.npy", c.n_sell);
    write_npy(out / "next_dir.npy", c.next_dir);
    write_npy(out / "next_dt.npy", c.next_dt);
    for (std::size_t k = 0; k < cfg.offsets_us.size(); ++k)
        write_npy(out / ("mid2_off" + std::to_string(cfg.offsets_us[k] / 1000) + "ms.npy"), c.mid2_off[k]);

    std::ofstream m(out / "meta.json");
    m << "{\n  \"tick\": " << cfg.tick << ",\n  \"grid_us\": " << cfg.grid_us << ",\n  \"offsets_us\": [";
    for (std::size_t k = 0; k < cfg.offsets_us.size(); ++k) m << (k ? ", " : "") << cfg.offsets_us[k];
    m << "],\n  \"rows\": " << c.t.size() << ",\n  \"book_rows\": " << st.book_rows << ",\n  \"trade_rows\": " << st.trade_rows
      << ",\n  \"batches\": " << st.batches << ",\n  \"snapshots\": " << st.snapshots
      << ",\n  \"skipped_before_snapshot\": " << st.skipped_before_snapshot << ",\n  \"crossed_batches\": " << st.crossed_batches
      << ",\n  \"out_of_order\": " << st.out_of_order << ",\n  \"mid_changes\": " << st.mid_changes
      << ",\n  \"seconds\": " << secs(t0) << "\n}\n";
    std::printf("extract: %zu grid rows from %" PRId64 " book rows and %" PRId64 " trades in %.1f s (%" PRId64
                " snapshots, %" PRId64 " crossed batches, %" PRId64 " out-of-order rows) -> %s\n",
                c.t.size(), st.book_rows, st.trade_rows, secs(t0), st.snapshots, st.crossed_batches, st.out_of_order,
                out.string().c_str());
    return 0;
}

// ---------------------------------------------------------------- verify
template <typename Book>
int verify(const Opts& o) {
    const double tick = std::stod(need(o, "tick"));
    const long max_report = o.count("max-report") ? std::stol(o.at("max-report")) : 5;
    BookReader book(need(o, "book"), tick);
    Snapshot25Reader snaps(need(o, "snap25"), tick);
    Book bk;
    bool started = false, prev_snap = false;
    BookRow r;
    Snapshot25 s;
    bool hr = book.next(r);
    long compared = 0, matched = 0, skipped = 0, reported = 0;
    std::vector<Level> mine;
    while (snaps.next(s)) {
        // Apply every update up to and including the message this snapshot was taken after. Several
        // messages can share one local_timestamp, so ties are broken by the exchange timestamp.
        for (; hr && (r.local_ts < s.local_ts || (r.local_ts == s.local_ts && r.ts <= s.ts)); hr = book.next(r)) {
            if (r.snapshot && !prev_snap) {
                bk.clear();
                started = true;
            }
            prev_snap = r.snapshot;
            if (!started) continue;
            bk.set(r.side, r.tick, r.amount);
        }
        if (!started) {
            ++skipped;
            continue;
        }
        ++compared;
        bool ok = true;
        for (int side = 0; side < 2 && ok; ++side) {
            const auto& want = side == 0 ? s.bids : s.asks;
            bk.top(static_cast<Side>(side), want.size(), mine);
            ok = mine == want;
        }
        if (ok) {
            ++matched;
        } else if (reported++ < max_report) {
            std::printf("mismatch at local_ts %" PRId64 " (exchange ts %" PRId64 ")\n", s.local_ts, s.ts);
        }
    }
    const double rate = compared ? static_cast<double>(matched) / static_cast<double>(compared) : 0.0;
    std::printf("verify: %ld of %ld book_snapshot_25 rows match the rebuilt top 25 levels (%.6f); %ld before the first snapshot\n",
                matched, compared, rate, skipped);
    return compared > 0 && matched == compared ? 0 : 1;
}

// ---------------------------------------------------------------- bench
volatile double g_sink = 0;

struct Pct {
    double p50, p99, p999, max;
};
Pct percentiles(std::vector<double>& v) {
    std::sort(v.begin(), v.end());
    auto at = [&](double q) { return v[std::min(v.size() - 1, static_cast<std::size_t>(q * static_cast<double>(v.size())))]; };
    return {at(0.5), at(0.99), at(0.999), v.back()};
}

template <typename Book>
void bench_one(const char* name, const std::vector<BookRow>& rows, const std::vector<std::size_t>& batch_end) {
    // Throughput: whole replay, no per-batch timing.
    {
        Book bk;
        double sink = 0;
        const auto t0 = Clock::now();
        bool prev = false;
        for (const BookRow& r : rows) {
            if (r.snapshot && !prev) bk.clear();
            prev = r.snapshot;
            bk.set(r.side, r.tick, r.amount);
        }
        if (bk.has_bid()) sink += bk.best_bid().size;
        const double s = secs(t0);
        g_sink = g_sink + sink;  // keeps the replay from being optimised away
        std::printf("%-6s replay: %.2f M updates/s (%zu updates in %.3f s)\n", name, static_cast<double>(rows.size()) / s / 1e6, rows.size(), s);
    }
    // Latency per batch (one exchange message), including reading the top 10 levels of each side as
    // the feature code does.
    Book bk;
    std::vector<double> ns;
    ns.reserve(batch_end.size());
    std::vector<Level> lv;
    std::size_t i = 0;
    bool prev = false;
    double sink = 0;
    for (std::size_t e : batch_end) {
        const auto t0 = Clock::now();
        for (; i < e; ++i) {
            const BookRow& r = rows[i];
            if (r.snapshot && !prev) bk.clear();
            prev = r.snapshot;
            bk.set(r.side, r.tick, r.amount);
        }
        if (bk.has_bid() && bk.has_ask()) {
            bk.top(Side::kBid, 10, lv);
            sink += lv.empty() ? 0 : lv.back().size;
            bk.top(Side::kAsk, 10, lv);
            sink += lv.empty() ? 0 : lv.back().size;
        }
        ns.push_back(std::chrono::duration<double, std::nano>(Clock::now() - t0).count());
    }
    const std::size_t worst = static_cast<std::size_t>(std::max_element(ns.begin(), ns.end()) - ns.begin());
    const std::size_t worst_rows = batch_end[worst] - (worst == 0 ? 0 : batch_end[worst - 1]);
    const Pct p = percentiles(ns);
    g_sink = g_sink + sink;
    std::printf("%-6s per message (apply + top-10 both sides): p50 %.0f ns, p99 %.0f ns, p99.9 %.0f ns, max %.0f ns over %zu messages\n", name,
                p.p50, p.p99, p.p999, p.max, ns.size());
    std::printf("%-6s slowest message: #%zu of %zu (%zu updates, local_ts %" PRId64 ")\n", name, worst + 1, ns.size(), worst_rows,
                rows[batch_end[worst] - 1].local_ts);
}

int bench(const Opts& o) {
    const double tick = std::stod(need(o, "tick"));
    const std::size_t max_rows = o.count("max-rows") ? std::stoull(o.at("max-rows")) : SIZE_MAX;
    BookReader book(need(o, "book"), tick);
    std::vector<BookRow> rows;
    std::vector<std::size_t> batch_end;
    BookRow r;
    const auto t0 = Clock::now();
    bool started = false;
    while (rows.size() < max_rows && book.next(r)) {
        if (!started && !r.snapshot) continue;
        started = true;
        if (!rows.empty() && r.local_ts != rows.back().local_ts) batch_end.push_back(rows.size());
        rows.push_back(r);
    }
    batch_end.push_back(rows.size());
    const double parse_s = secs(t0);
    std::printf("parse: %zu rows in %.2f s (%.2f M rows/s, gzip + CSV), %zu messages\n", rows.size(), parse_s,
                static_cast<double>(rows.size()) / parse_s / 1e6, batch_end.size());
    bench_one<LadderBook>("ladder", rows, batch_end);
    bench_one<MapBook>("map", rows, batch_end);
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc < 2) {
            std::fprintf(stderr, "usage: orderflow_cpp extract|verify|bench --key value ...\n");
            return 2;
        }
        const std::string cmd = argv[1];
        const Opts o = parse_opts(argc, argv, 2);
        const bool use_map = o.count("impl") && o.at("impl") == "map";
        if (cmd == "extract") return use_map ? extract<MapBook>(o) : extract<LadderBook>(o);
        if (cmd == "verify") return use_map ? verify<MapBook>(o) : verify<LadderBook>(o);
        if (cmd == "bench") return bench(o);
        throw std::runtime_error("unknown command " + cmd);
    } catch (const std::exception& e) {
        std::fprintf(stderr, "error: %s\n", e.what());
        return 1;
    }
}
