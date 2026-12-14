// Streaming readers for Tardis.dev CSV files (gzipped or plain).
//
//   incremental_book_L2: exchange,symbol,timestamp,local_timestamp,is_snapshot,side,price,amount
//   trades:              exchange,symbol,timestamp,local_timestamp,id,side,price,amount
//   book_snapshot_25:    exchange,symbol,timestamp,local_timestamp, then for n = 0..24:
//                        asks[n].price,asks[n].amount,bids[n].price,bids[n].amount
//
// Timestamps are microseconds since the epoch. `local_timestamp` is when the collector received the
// message; this project orders and samples everything by it. Book `amount` is the new absolute size
// of the level (0 removes it); trade `side` is the aggressor.
#pragma once

#include <zlib.h>

#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#include "orderflow/book.hpp"

namespace orderflow {

// Reads lines from a .csv or .csv.gz file (zlib handles both transparently).
class LineReader {
public:
    explicit LineReader(const std::string& path) : path_(path), f_(gzopen(path.c_str(), "rb")) {
        if (!f_) throw std::runtime_error(path + ": cannot open");
        gzbuffer(f_, 1 << 20);
        buf_.resize(1 << 20);
    }
    ~LineReader() {
        if (f_) gzclose(f_);
    }
    LineReader(const LineReader&) = delete;
    LineReader& operator=(const LineReader&) = delete;

    // Next line without its newline; false at end of file. The view is valid until the next call.
    bool next(std::string_view& line) {
        for (;;) {
            const char* start = buf_.data() + pos_;
            const char* nl = static_cast<const char*>(std::memchr(start, '\n', end_ - pos_));
            if (nl) {
                std::size_t len = static_cast<std::size_t>(nl - start);
                if (len > 0 && start[len - 1] == '\r') --len;
                line = std::string_view(start, len);
                pos_ = static_cast<std::size_t>(nl - buf_.data()) + 1;
                ++lines_;
                return true;
            }
            if (eof_) {
                if (pos_ == end_) return false;
                line = std::string_view(start, end_ - pos_);  // last line without a newline
                pos_ = end_;
                ++lines_;
                return true;
            }
            refill();
        }
    }
    std::size_t lines() const noexcept { return lines_; }
    const std::string& path() const noexcept { return path_; }

private:
    void refill() {
        const std::size_t rest = end_ - pos_;
        std::memmove(buf_.data(), buf_.data() + pos_, rest);
        pos_ = 0;
        end_ = rest;
        if (end_ == buf_.size()) buf_.resize(buf_.size() * 2);  // a line longer than the buffer
        const int n = gzread(f_, buf_.data() + end_, static_cast<unsigned>(buf_.size() - end_));
        if (n < 0) {
            int err = 0;
            throw std::runtime_error(path_ + ": read error: " + gzerror(f_, &err));
        }
        if (n == 0) eof_ = true;
        end_ += static_cast<std::size_t>(n);
    }

    std::string path_;
    gzFile f_;
    std::vector<char> buf_;
    std::size_t pos_ = 0, end_ = 0, lines_ = 0;
    bool eof_ = false;
};

// Splits a CSV line (no quoting in Tardis files) into fields.
inline std::size_t split(std::string_view line, std::string_view* out, std::size_t max_fields) {
    std::size_t n = 0, start = 0;
    while (n < max_fields) {
        const std::size_t comma = line.find(',', start);
        out[n++] = line.substr(start, comma == std::string_view::npos ? std::string_view::npos : comma - start);
        if (comma == std::string_view::npos) break;
        start = comma + 1;
    }
    return n;
}

template <typename T>
T parse_num(std::string_view s, const char* what) {
    T v{};
    const auto r = std::from_chars(s.data(), s.data() + s.size(), v);
    if (r.ec != std::errc() || r.ptr != s.data() + s.size()) throw std::runtime_error(std::string("bad ") + what + ": '" + std::string(s) + "'");
    return v;
}

// Converts a decimal price to integer ticks, refusing prices that are not on the tick grid.
inline std::int64_t to_tick(double price, double tick_size) {
    const double t = price / tick_size;
    const double r = std::round(t);
    if (std::fabs(t - r) > 1e-6 * std::max(1.0, std::fabs(r)))
        throw std::runtime_error("price " + std::to_string(price) + " is not a multiple of tick " + std::to_string(tick_size));
    return static_cast<std::int64_t>(r);
}

struct BookRow {
    std::int64_t ts = 0, local_ts = 0;
    bool snapshot = false;
    Side side = Side::kBid;
    std::int64_t tick = 0;
    double amount = 0;
};

struct TradeRow {
    std::int64_t ts = 0, local_ts = 0;
    int aggressor = 0;  // +1 buy, -1 sell, 0 unknown
    std::int64_t tick = 0;
    double amount = 0;
};

class BookReader {
public:
    BookReader(const std::string& path, double tick) : r_(path), tick_(tick) { header(); }
    bool next(BookRow& row) {
        std::string_view line, f[8];
        if (!r_.next(line)) return false;
        if (split(line, f, 8) != 8) throw std::runtime_error(r_.path() + ": line " + std::to_string(r_.lines()) + " does not have 8 fields");
        row.ts = parse_num<std::int64_t>(f[2], "timestamp");
        row.local_ts = parse_num<std::int64_t>(f[3], "local_timestamp");
        row.snapshot = f[4] == "true";
        if (f[5] == "bid") row.side = Side::kBid;
        else if (f[5] == "ask") row.side = Side::kAsk;
        else throw std::runtime_error(r_.path() + ": bad side '" + std::string(f[5]) + "'");
        row.tick = to_tick(parse_num<double>(f[6], "price"), tick_);
        row.amount = parse_num<double>(f[7], "amount");
        if (row.amount < 0) throw std::runtime_error(r_.path() + ": negative amount");
        return true;
    }

private:
    void header() {
        std::string_view line;
        if (!r_.next(line) || line.substr(0, 9) != "exchange,") throw std::runtime_error(r_.path() + ": missing CSV header");
        if (line != "exchange,symbol,timestamp,local_timestamp,is_snapshot,side,price,amount")
            throw std::runtime_error(r_.path() + ": not an incremental_book_L2 file");
    }
    LineReader r_;
    double tick_;
};

class TradeReader {
public:
    TradeReader(const std::string& path, double tick) : r_(path), tick_(tick) {
        std::string_view line;
        if (!r_.next(line) || line != "exchange,symbol,timestamp,local_timestamp,id,side,price,amount")
            throw std::runtime_error(r_.path() + ": not a trades file");
    }
    bool next(TradeRow& row) {
        std::string_view line, f[8];
        if (!r_.next(line)) return false;
        if (split(line, f, 8) != 8) throw std::runtime_error(r_.path() + ": line " + std::to_string(r_.lines()) + " does not have 8 fields");
        row.ts = parse_num<std::int64_t>(f[2], "timestamp");
        row.local_ts = parse_num<std::int64_t>(f[3], "local_timestamp");
        row.aggressor = f[5] == "buy" ? 1 : f[5] == "sell" ? -1 : 0;
        row.tick = to_tick(parse_num<double>(f[6], "price"), tick_);
        row.amount = parse_num<double>(f[7], "amount");
        return true;
    }

private:
    LineReader r_;
    double tick_;
};

// One book_snapshot_25 row: up to 25 (tick, size) levels per side, best first.
struct Snapshot25 {
    std::int64_t ts = 0, local_ts = 0;
    std::vector<Level> bids, asks;
};

class Snapshot25Reader {
public:
    Snapshot25Reader(const std::string& path, double tick) : r_(path), tick_(tick) {
        std::string_view line;
        if (!r_.next(line) || line.substr(0, 49) != "exchange,symbol,timestamp,local_timestamp,asks[0]")
            throw std::runtime_error(r_.path() + ": not a book_snapshot_25 file");
    }
    bool next(Snapshot25& s) {
        std::string_view line, f[4 + 100];
        if (!r_.next(line)) return false;
        if (split(line, f, 104) != 104) throw std::runtime_error(r_.path() + ": line " + std::to_string(r_.lines()) + " does not have 104 fields");
        s.ts = parse_num<std::int64_t>(f[2], "timestamp");
        s.local_ts = parse_num<std::int64_t>(f[3], "local_timestamp");
        s.bids.clear();
        s.asks.clear();
        for (int n = 0; n < 25; ++n) {
            const std::string_view* g = f + 4 + 4 * n;
            if (!g[0].empty()) s.asks.push_back({to_tick(parse_num<double>(g[0], "price"), tick_), parse_num<double>(g[1], "amount")});
            if (!g[2].empty()) s.bids.push_back({to_tick(parse_num<double>(g[2], "price"), tick_), parse_num<double>(g[3], "amount")});
        }
        return true;
    }

private:
    LineReader r_;
    double tick_;
};

}  // namespace orderflow
