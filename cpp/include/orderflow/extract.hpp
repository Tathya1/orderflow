// Replays book updates and trades in arrival order (local_timestamp) and samples the book on a fixed
// grid of local time. Everything written for grid time t uses only events that arrived at or before
// t, except the label columns, which are computed in a second pass from events strictly after t.
//
// Output columns (one value per grid point):
//   t                 grid time, us since epoch (local clock)
//   epoch             book session; increments each time the feed restarts with a new snapshot
//   valid             1 if both sides exist and the book is not crossed
//   bid, ask          best prices in ticks
//   bid_sz, ask_sz    best level sizes
//   bid_sz5, ask_sz5, bid_sz10, ask_sz10   summed sizes of the best 5 / 10 levels
//   cum_ofi           cumulative level-1 order-flow imbalance (Cont, Kukanov & Stoikov 2014)
//   cum_buy, cum_sell cumulative aggressive buy / sell volume; n_buy, n_sell: trade counts
//   next_dir          direction of the next mid-price change after t (+1 / -1; 0 if none in this epoch)
//   next_dt           microseconds until that change (-1 if none)
//   mid2_off<k>       2 x mid in ticks at t + offset_k (from events up to that time; INT64_MIN if the
//                     book was invalid or in another epoch then) -- used for latency/horizon labels
#pragma once

#include <algorithm>
#include <climits>
#include <cstdint>
#include <string>
#include <vector>

#include "orderflow/book.hpp"
#include "orderflow/tardis.hpp"

namespace orderflow {

struct ExtractConfig {
    double tick = 0.1;
    std::int64_t grid_us = 100'000;
    std::vector<std::int64_t> offsets_us;  // label lookups at t + offset
};

struct ExtractStats {
    std::int64_t book_rows = 0, trade_rows = 0, batches = 0, skipped_before_snapshot = 0;
    std::int64_t snapshots = 0, crossed_batches = 0, out_of_order = 0, mid_changes = 0;
};

struct Columns {
    std::vector<std::int64_t> t, epoch, valid, bid, ask, n_buy, n_sell, next_dir, next_dt;
    std::vector<double> bid_sz, ask_sz, bid_sz5, ask_sz5, bid_sz10, ask_sz10, cum_ofi, cum_buy, cum_sell;
    std::vector<std::vector<std::int64_t>> mid2_off;
};

inline constexpr std::int64_t kInvalid = INT64_MIN;  // mid2 of an event where the book became invalid

struct MidEvent {
    std::int64_t t;
    std::int64_t mid2;  // bid + ask, in ticks
    std::int64_t epoch;
};

template <typename Book>
class Extractor {
public:
    explicit Extractor(ExtractConfig cfg) : cfg_(std::move(cfg)) { cols_.mid2_off.resize(cfg_.offsets_us.size()); }

    // Feed events in local-time order. Book rows with the same local_timestamp form one batch.
    void book_row(const BookRow& r) {
        ++stats_.book_rows;
        const std::int64_t lt = monotone(r.local_ts);
        if (!in_batch_ || lt != batch_t_) {
            end_batch();
            emit_until(lt - 1);
            in_batch_ = true;
            batch_t_ = lt;
        }
        if (r.snapshot) {
            if (!prev_snapshot_) {  // a new snapshot: the feed (re)started, so drop the old state
                book_.clear();
                ++epoch_;
                ++stats_.snapshots;
                have_prev_l1_ = false;
                started_ = true;
            }
        } else if (!started_) {
            ++stats_.skipped_before_snapshot;
            prev_snapshot_ = false;
            return;
        }
        prev_snapshot_ = r.snapshot;
        book_.set(r.side, r.tick, r.amount);
    }

    void trade_row(const TradeRow& r) {
        ++stats_.trade_rows;
        const std::int64_t lt = monotone(r.local_ts);
        if (in_batch_ && lt != batch_t_) end_batch();
        emit_until(lt - 1);
        if (r.aggressor > 0) {
            cum_buy_ += r.amount;
            ++n_buy_;
        } else if (r.aggressor < 0) {
            cum_sell_ += r.amount;
            ++n_sell_;
        }
    }

    // Call once after the last event: closes the grid and computes the label columns.
    void finish() {
        end_batch();
        emit_until(last_t_);
        label();
    }

    const Columns& columns() const noexcept { return cols_; }
    const ExtractStats& stats() const noexcept { return stats_; }

private:
    std::int64_t monotone(std::int64_t lt) {
        if (lt < last_t_) {
            ++stats_.out_of_order;
            return last_t_;
        }
        last_t_ = lt;
        return lt;
    }

    bool valid_now() const {
        return started_ && book_.has_bid() && book_.has_ask() && book_.best_bid().tick < book_.best_ask().tick;
    }

    void end_batch() {
        if (!in_batch_) return;
        in_batch_ = false;
        ++stats_.batches;
        if (!started_) return;
        if (!valid_now()) {
            if (book_.has_bid() && book_.has_ask()) ++stats_.crossed_batches;
            have_prev_l1_ = false;
            // Mark the invalid stretch so that labels never look across it.
            if (mids_.empty() || mids_.back().mid2 != kInvalid || mids_.back().epoch != epoch_) mids_.push_back({batch_t_, kInvalid, epoch_});
            return;
        }
        const Level b = book_.best_bid(), a = book_.best_ask();
        if (have_prev_l1_) {
            // e_n = q^b_n 1{P^b_n >= P^b_{n-1}} - q^b_{n-1} 1{P^b_n <= P^b_{n-1}}
            //     - q^a_n 1{P^a_n <= P^a_{n-1}} + q^a_{n-1} 1{P^a_n >= P^a_{n-1}}
            double e = 0;
            if (b.tick >= pb_.tick) e += b.size;
            if (b.tick <= pb_.tick) e -= pb_.size;
            if (a.tick <= pa_.tick) e -= a.size;
            if (a.tick >= pa_.tick) e += pa_.size;
            cum_ofi_ += e;
        }
        const std::int64_t mid2 = b.tick + a.tick;
        if (mids_.empty() || mids_.back().epoch != epoch_ || mids_.back().mid2 != mid2) {
            if (!mids_.empty() && mids_.back().epoch == epoch_ && mids_.back().mid2 != kInvalid) ++stats_.mid_changes;
            mids_.push_back({batch_t_, mid2, epoch_});
        }
        pb_ = b;
        pa_ = a;
        have_prev_l1_ = true;
    }

    // Writes grid points up to and including time `upto` (all events at or before them are applied).
    void emit_until(std::int64_t upto) {
        if (!started_) return;
        if (next_grid_ == INT64_MIN) next_grid_ = (batch_t_ / cfg_.grid_us + 1) * cfg_.grid_us;
        for (; next_grid_ <= upto; next_grid_ += cfg_.grid_us) sample(next_grid_);
    }

    void sample(std::int64_t t) {
        cols_.t.push_back(t);
        cols_.epoch.push_back(epoch_);
        const bool ok = valid_now();
        cols_.valid.push_back(ok ? 1 : 0);
        double sz[2][3] = {{0, 0, 0}, {0, 0, 0}};
        std::int64_t best[2] = {0, 0};
        if (ok) {
            for (int s = 0; s < 2; ++s) {
                book_.top(static_cast<Side>(s), 10, lv_);
                best[s] = lv_[0].tick;
                for (std::size_t i = 0; i < lv_.size(); ++i) {
                    if (i < 1) sz[s][0] += lv_[i].size;
                    if (i < 5) sz[s][1] += lv_[i].size;
                    sz[s][2] += lv_[i].size;
                }
            }
        }
        cols_.bid.push_back(best[0]);
        cols_.ask.push_back(best[1]);
        cols_.bid_sz.push_back(sz[0][0]);
        cols_.ask_sz.push_back(sz[1][0]);
        cols_.bid_sz5.push_back(sz[0][1]);
        cols_.ask_sz5.push_back(sz[1][1]);
        cols_.bid_sz10.push_back(sz[0][2]);
        cols_.ask_sz10.push_back(sz[1][2]);
        cols_.cum_ofi.push_back(cum_ofi_);
        cols_.cum_buy.push_back(cum_buy_);
        cols_.cum_sell.push_back(cum_sell_);
        cols_.n_buy.push_back(n_buy_);
        cols_.n_sell.push_back(n_sell_);
    }

    // Second pass: labels from mid-price events strictly after each grid time.
    void label() {
        const std::size_t n = cols_.t.size();
        cols_.next_dir.assign(n, 0);
        cols_.next_dt.assign(n, -1);
        for (auto& c : cols_.mid2_off) c.assign(n, INT64_MIN);
        std::size_t j = 0;  // first mid event with time > t
        for (std::size_t i = 0; i < n; ++i) {
            const std::int64_t t = cols_.t[i];
            while (j < mids_.size() && mids_[j].t <= t) ++j;
            if (cols_.valid[i]) {
                const std::int64_t mid2 = cols_.bid[i] + cols_.ask[i];
                for (std::size_t k = j; k < mids_.size() && mids_[k].epoch == cols_.epoch[i]; ++k) {
                    if (mids_[k].mid2 == kInvalid) break;  // book became invalid first: no label
                    if (mids_[k].mid2 != mid2) {
                        cols_.next_dir[i] = mids_[k].mid2 > mid2 ? 1 : -1;
                        cols_.next_dt[i] = mids_[k].t - t;
                        break;
                    }
                }
            }
            for (std::size_t o = 0; o < cfg_.offsets_us.size(); ++o) {
                const std::int64_t at = t + cfg_.offsets_us[o];
                // last mid event at or before `at`
                auto it = std::upper_bound(mids_.begin(), mids_.end(), at, [](std::int64_t v, const MidEvent& m) { return v < m.t; });
                if (it == mids_.begin()) continue;
                --it;
                if (it->epoch != cols_.epoch[i] || it->mid2 == kInvalid) continue;
                cols_.mid2_off[o][i] = it->mid2;
            }
        }
    }

    ExtractConfig cfg_;
    Book book_;
    Columns cols_;
    ExtractStats stats_;
    std::vector<MidEvent> mids_;
    std::vector<Level> lv_;
    Level pb_{}, pa_{};
    bool have_prev_l1_ = false, started_ = false, prev_snapshot_ = false, in_batch_ = false;
    std::int64_t epoch_ = 0, batch_t_ = 0, last_t_ = INT64_MIN, next_grid_ = INT64_MIN;
    double cum_ofi_ = 0, cum_buy_ = 0, cum_sell_ = 0;
    std::int64_t n_buy_ = 0, n_sell_ = 0;
};

}  // namespace orderflow
