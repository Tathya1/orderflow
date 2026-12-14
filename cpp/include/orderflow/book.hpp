// Limit order books keyed by integer price ticks.
//
// Tardis incremental_book_L2 rows carry the *new absolute size* of one price level (0 removes it), so a
// book is just "price level -> size" per side plus fast access to the best levels. Two implementations
// share one interface:
//
//   LadderBook  flat arrays indexed by tick (the fast path). Updates are O(1); finding the next best
//               level after the best one empties scans neighbouring ticks, which are almost always
//               occupied near the top of a liquid book.
//   MapBook     std::map per side (the reference). Obviously correct, slower.
//
// A randomised test applies the same update stream to both and compares them after every update.
#pragma once

#include <cstddef>
#include <cstdint>
#include <algorithm>
#include <chrono>
#include <climits>
#include <cstdio>
#include <cstdlib>
#include <functional>
#include <map>
#include <stdexcept>
#include <vector>

namespace orderflow {

enum class Side : std::uint8_t { kBid = 0, kAsk = 1 };

struct Level {
    std::int64_t tick;  // price / tick_size
    double size;
    bool operator==(const Level&) const = default;
};

// Price ticks are int64 so that any realistic price/tick combination fits; "no level" is signalled
// by empty().
class MapBook {
public:
    void clear() {
        bids_.clear();
        asks_.clear();
    }
    void set(Side s, std::int64_t tick, double size) {
        if (s == Side::kBid) {
            if (size == 0.0) bids_.erase(tick); else bids_[tick] = size;
        } else {
            if (size == 0.0) asks_.erase(tick); else asks_[tick] = size;
        }
    }
    bool has_bid() const noexcept { return !bids_.empty(); }
    bool has_ask() const noexcept { return !asks_.empty(); }
    Level best_bid() const { return {bids_.begin()->first, bids_.begin()->second}; }
    Level best_ask() const { return {asks_.begin()->first, asks_.begin()->second}; }
    // Up to n best levels of one side, best first.
    void top(Side s, std::size_t n, std::vector<Level>& out) const {
        out.clear();
        if (s == Side::kBid) {
            for (auto it = bids_.begin(); it != bids_.end() && out.size() < n; ++it) out.push_back({it->first, it->second});
        } else {
            for (auto it = asks_.begin(); it != asks_.end() && out.size() < n; ++it) out.push_back({it->first, it->second});
        }
    }
    std::size_t levels(Side s) const noexcept { return s == Side::kBid ? bids_.size() : asks_.size(); }

private:
    std::map<std::int64_t, double, std::greater<>> bids_;
    std::map<std::int64_t, double> asks_;
};

class LadderBook {
public:
    void clear() {
        for (auto& sd : side_) {
            std::fill(sd.size.begin(), sd.size.end(), 0.0);
            sd.count = 0;
            sd.best = kNone;
        }
    }
    void set(Side s, std::int64_t tick, double size) {
        SideData& sd = side_[static_cast<int>(s)];
        if (size == 0.0 && !in_range(tick)) return;  // removing a level that was never stored
        ensure(tick);
        double& slot = sd.size[static_cast<std::size_t>(tick - base_)];
        const bool had = slot != 0.0;
        slot = size;
        if (size != 0.0) {
            if (!had) ++sd.count;
            if (sd.best == kNone || better(s, tick, sd.best)) sd.best = tick;
        } else if (had) {
            --sd.count;
            if (tick == sd.best) sd.best = sd.count == 0 ? kNone : scan_from(s, tick);
        }
    }
    bool has_bid() const noexcept { return side_[0].best != kNone; }
    bool has_ask() const noexcept { return side_[1].best != kNone; }
    Level best_bid() const { return {side_[0].best, at(side_[0], side_[0].best)}; }
    Level best_ask() const { return {side_[1].best, at(side_[1], side_[1].best)}; }
    void top(Side s, std::size_t n, std::vector<Level>& out) const {
        out.clear();
        const SideData& sd = side_[static_cast<int>(s)];
        if (sd.best == kNone) return;
        const std::int64_t step = s == Side::kBid ? -1 : 1;
        std::size_t seen = 0;
        for (std::int64_t t = sd.best; out.size() < n && seen < sd.count; t += step) {
            if (t < base_ || t >= base_ + static_cast<std::int64_t>(sd.size.size())) break;
            const double v = sd.size[static_cast<std::size_t>(t - base_)];
            if (v != 0.0) {
                out.push_back({t, v});
                ++seen;
            }
        }
    }
    std::size_t levels(Side s) const noexcept { return side_[static_cast<int>(s)].count; }

private:
    static constexpr std::int64_t kNone = INT64_MIN;
    struct SideData {
        std::vector<double> size;
        std::size_t count = 0;
        std::int64_t best = kNone;
    };

    static bool better(Side s, std::int64_t a, std::int64_t b) { return s == Side::kBid ? a > b : a < b; }
    double at(const SideData& sd, std::int64_t tick) const { return sd.size[static_cast<std::size_t>(tick - base_)]; }

    // Next occupied tick after `from` going away from the touch. Only called when count > 0.
    std::int64_t scan_from(Side s, std::int64_t from) const {
        const SideData& sd = side_[static_cast<int>(s)];
        const std::int64_t step = s == Side::kBid ? -1 : 1;
        const std::int64_t lo = base_, hi = base_ + static_cast<std::int64_t>(sd.size.size());
        for (std::int64_t t = from + step; t >= lo && t < hi; t += step)
            if (sd.size[static_cast<std::size_t>(t - base_)] != 0.0) return t;
        throw std::logic_error("ladder: level count says non-empty but no level found");
    }

    bool in_range(std::int64_t tick) const noexcept {
        return !side_[0].size.empty() && tick >= base_ && tick < base_ + static_cast<std::int64_t>(side_[0].size.size());
    }

    // Grows both sides' arrays (keeping them aligned on base_) so that `tick` is addressable.
    void ensure(std::int64_t tick) {
        const auto n = static_cast<std::int64_t>(side_[0].size.size());
        if (n > 0 && tick >= base_ && tick < base_ + n) return;
        const auto t0 = std::chrono::steady_clock::now();
        const std::int64_t old_base = base_;
        std::int64_t lo = n == 0 ? tick : std::min(base_, tick);
        std::int64_t hi = n == 0 ? tick + 1 : std::max(base_ + n, tick + 1);
        const std::int64_t margin = std::max<std::int64_t>(4096, (hi - lo) / 2);
        lo -= margin;
        hi += margin;
        if (hi - lo > (std::int64_t{1} << 28)) throw std::length_error("ladder: price range too wide (bad tick size?)");
        for (auto& sd : side_) {
            std::vector<double> grown(static_cast<std::size_t>(hi - lo), 0.0);
            for (std::int64_t i = 0; i < n; ++i) grown[static_cast<std::size_t>(base_ + i - lo)] = sd.size[static_cast<std::size_t>(i)];
            sd.size.swap(grown);
        }
        base_ = lo;
        if (debug()) {  // ORDERFLOW_DEBUG=1: one line per growth, to stderr
            const double us = std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count();
            std::fprintf(stderr, "ladder grow: tick %lld outside [%lld, %lld) (%lld ticks) -> [%lld, %lld) (%lld ticks), "
                         "%.1f MiB for both sides, %.0f us\n",
                         static_cast<long long>(tick), static_cast<long long>(old_base), static_cast<long long>(old_base + n),
                         static_cast<long long>(n), static_cast<long long>(lo), static_cast<long long>(hi), static_cast<long long>(hi - lo),
                         2.0 * static_cast<double>(hi - lo) * sizeof(double) / (1 << 20), us);
        }
    }
    static bool debug() {
        static const bool on = [] {
            const char* v = std::getenv("ORDERFLOW_DEBUG");
            return v != nullptr && *v != '\0' && *v != '0';
        }();
        return on;
    }

    SideData side_[2];
    std::int64_t base_ = 0;
};

}  // namespace orderflow
