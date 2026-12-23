#pragma once

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <limits>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace rcfjssp {

enum class SplitMode {
  EQUIDISTANT, // Chia đều khoảng [lo, ub - 1] cho các luồng
  BISECT,      // Luôn chọn trung điểm của khoảng trống lớn nhất
  UPPER_HALF,  // Luôn chọn trung điểm miền trên cùng: [100,300] -> 200, 250, 275, ...
  LINEAR_DOWN, // Cấp tuần tự ub - 1, ub - 2, ...
  HYBRID_GAP   // Chia đều / nhị phân khi gap > threshold, sau đó LINEAR_DOWN
};

inline std::string split_mode_name(SplitMode m) {
  switch (m) {
    case SplitMode::EQUIDISTANT: return "equidistant";
    case SplitMode::BISECT:      return "bisect";
    case SplitMode::UPPER_HALF:  return "upper";
    case SplitMode::LINEAR_DOWN: return "linear";
    case SplitMode::HYBRID_GAP:  return "hybrid";
  }
  return "unknown";
}

inline std::optional<SplitMode> parse_split_mode(const std::string& s) {
  if (s == "equidistant") return SplitMode::EQUIDISTANT;
  if (s == "bisect")      return SplitMode::BISECT;
  if (s == "upper")       return SplitMode::UPPER_HALF;
  if (s == "linear")      return SplitMode::LINEAR_DOWN;
  if (s == "hybrid")      return SplitMode::HYBRID_GAP;
  return std::nullopt;
}

struct BoundSnapshot {
  int lo;
  int ub;
  bool done;
  double gap_pct;
  int active_workers;
};

/**
 * Bộ quản lý & chia bound thread-safe phục vụ giải SAT song song đa luồng.
 *
 * Quy ước:
 *  - lo_ : cận dưới đã chứng minh (mọi H < lo_ đều UNSAT).
 *  - ub_ : cận trên tốt nhất hiện có (đã tìm được nghiệm khả thi có Cmax = ub_).
 *  - Khoảng tìm kiếm còn mở là [lo_, ub_ - 1]. Tối ưu khi lo_ >= ub_.
 */
class BoundManager {
 public:
  BoundManager(int initial_lb,
               int initial_ub,
               SplitMode mode = SplitMode::HYBRID_GAP,
               double gap_threshold = 0.10,
               double time_limit_sec = 0.0)
      : lo_(initial_lb),
        ub_(initial_ub),
        mode_(mode),
        gap_threshold_(gap_threshold),
        time_limit_sec_(time_limit_sec),
        start_time_(std::chrono::steady_clock::now()),
        global_stop_(false) {
    lo_atomic_.store(initial_lb, std::memory_order_relaxed);
    ub_atomic_.store(initial_ub, std::memory_order_relaxed);
  }

  /**
   * Cấp một horizon H chưa được luồng nào giải cho worker `worker_id`.
   * Trả về std::nullopt nếu đã chứng minh tối ưu, hết giờ, hoặc không còn H trống.
   */
  std::optional<int> claim_next(int worker_id) {
    if (is_time_exceeded()) {
      global_stop_.store(true, std::memory_order_relaxed);
      return std::nullopt;
    }

    std::lock_guard<std::mutex> lk(mu_);
    if (lo_ >= ub_ || global_stop_.load(std::memory_order_relaxed)) {
      return std::nullopt;
    }

    // Dọn các horizon đang chạy mà đã nằm ngoài [lo_, ub_ - 1]
    prune_in_flight_locked();

    SplitMode active_mode = mode_;
    if (mode_ == SplitMode::HYBRID_GAP) {
      double gap = (lo_ > 0) ? double(ub_ - lo_) / double(lo_) : 1.0;
      active_mode = (gap <= gap_threshold_) ? SplitMode::LINEAR_DOWN
                                            : SplitMode::EQUIDISTANT;
    }

    std::optional<int> chosen;
    switch (active_mode) {
      case SplitMode::LINEAR_DOWN:
        chosen = pick_linear_down_locked();
        break;
      case SplitMode::UPPER_HALF:
        chosen = pick_upper_half_locked();
        break;
      case SplitMode::BISECT:
        chosen = pick_largest_gap_midpoint_locked();
        break;
      case SplitMode::EQUIDISTANT:
      case SplitMode::HYBRID_GAP:
        chosen = pick_equidistant_locked();
        break;
    }

    if (chosen.has_value()) {
      in_flight_.insert(*chosen);
      std::ostringstream extra;
      extra << "mode=" << split_mode_name(active_mode) << " in_flight={";
      bool first = true;
      for (int h : in_flight_) {
        if (!first) extra << ",";
        extra << h;
        first = false;
      }
      extra << "}";
      log_event_locked(worker_id, "ASSIGN", *chosen, extra.str());
    }
    return chosen;
  }

  /**
   * Báo cáo horizon H cho kết quả SAT với makespan giải mã được là `decoded_cmax`.
   * Trả về true nếu cải thiện được incumbent UB.
   */
  bool report_sat(int horizon, int decoded_cmax, int worker_id) {
    std::lock_guard<std::mutex> lk(mu_);
    in_flight_.erase(horizon);
    bool improved = false;
    int effective_cmax = std::min(horizon, decoded_cmax);
    if (effective_cmax < ub_) {
      ub_ = effective_cmax;
      ub_atomic_.store(ub_, std::memory_order_release);
      improved = true;
    }
    prune_in_flight_locked();
    log_event_locked(worker_id, "SAT", horizon,
                     "decoded=" + std::to_string(decoded_cmax) +
                         (improved ? " [NEW UB]" : ""));
    return improved;
  }

  /**
   * Báo cáo horizon H cho kết quả UNSAT.
   * Trả về true nếu nâng được LB.
   */
  bool report_unsat(int horizon, int worker_id) {
    std::lock_guard<std::mutex> lk(mu_);
    in_flight_.erase(horizon);
    bool improved = false;
    if (horizon + 1 > lo_) {
      lo_ = horizon + 1;
      lo_atomic_.store(lo_, std::memory_order_release);
      improved = true;
    }
    prune_in_flight_locked();
    log_event_locked(worker_id, "UNSAT", horizon,
                     improved ? "[NEW LB]" : "");
    return improved;
  }

  /**
   * Luồng LNS tìm được lịch có makespan `decoded_cmax`. Khác report_sat: LNS không
   * giữ chỗ trong in_flight_, nên không được xoá horizon của luồng khác.
   * Trả về true nếu cải thiện được UB.
   */
  bool report_lns(int horizon, int decoded_cmax, int worker_id, const std::string& extra) {
    std::lock_guard<std::mutex> lk(mu_);
    if (decoded_cmax >= ub_) return false;
    ub_ = decoded_cmax;
    ub_atomic_.store(ub_, std::memory_order_release);
    prune_in_flight_locked();
    log_event_locked(worker_id, "LNS-SAT", horizon,
                     "decoded=" + std::to_string(decoded_cmax) + " [NEW UB] " + extra);
    return true;
  }

  /**
   * Báo cáo horizon H bị ngắt giữa chừng (do timeout hoặc đã lỗi thời).
   */
  void report_aborted(int horizon, int worker_id, const std::string& reason) {
    std::lock_guard<std::mutex> lk(mu_);
    in_flight_.erase(horizon);
    log_event_locked(worker_id, "ABORT", horizon, reason);
  }

  /**
   * Kiểm tra nhanh (lock-free) xem một worker đang giải `horizon` có nên dừng sớm không.
   */
  bool should_abort_horizon(int horizon) const {
    if (global_stop_.load(std::memory_order_relaxed)) return true;
    if (is_time_exceeded()) {
      global_stop_.store(true, std::memory_order_relaxed);
      return true;
    }
    int cur_lo = lo_atomic_.load(std::memory_order_acquire);
    int cur_ub = ub_atomic_.load(std::memory_order_acquire);
    // Đã có nghiệm tốt hơn hoặc bằng horizon, hoặc horizon đã bị chứng minh UNSAT
    return (horizon >= cur_ub) || (horizon < cur_lo) || (cur_lo >= cur_ub);
  }

  bool is_done() const {
    if (global_stop_.load(std::memory_order_relaxed)) return true;
    int cur_lo = lo_atomic_.load(std::memory_order_acquire);
    int cur_ub = ub_atomic_.load(std::memory_order_acquire);
    return cur_lo >= cur_ub;
  }

  void request_stop() { global_stop_.store(true, std::memory_order_relaxed); }

  int lower_bound() const { return lo_atomic_.load(std::memory_order_acquire); }
  int upper_bound() const { return ub_atomic_.load(std::memory_order_acquire); }

  bool is_time_exceeded() const {
    if (time_limit_sec_ <= 0.0) return false;
    auto now = std::chrono::steady_clock::now();
    double elapsed = std::chrono::duration<double>(now - start_time_).count();
    return elapsed >= time_limit_sec_;
  }

  double elapsed_sec() const {
    auto now = std::chrono::steady_clock::now();
    return std::chrono::duration<double>(now - start_time_).count();
  }

  BoundSnapshot snapshot() const {
    std::lock_guard<std::mutex> lk(mu_);
    double gap = (lo_ > 0) ? (double(ub_ - lo_) / double(lo_)) * 100.0 : 0.0;
    return BoundSnapshot{
        lo_, ub_, lo_ >= ub_, gap, static_cast<int>(in_flight_.size())};
  }

 private:
  void prune_in_flight_locked() {
    for (auto it = in_flight_.begin(); it != in_flight_.end();) {
      if (*it < lo_ || *it >= ub_) {
        it = in_flight_.erase(it);
      } else {
        ++it;
      }
    }
  }

  /**
   * Luôn ưu tiên miền trên cùng:
   *  - [100, 300] (in_flight={})         -> 200
   *  - in_flight={200}                   -> mid([201, 300]) = 250
   *  - in_flight={200, 250}              -> mid([251, 300]) = 275
   *  Nếu sát trần UB - 1 đã bận, lấy trung điểm của khoảng mở cao nhất phía dưới.
   */
  std::optional<int> pick_upper_half_locked() const {
    if (in_flight_.empty()) {
      return lo_ + (ub_ - 1 - lo_) / 2;
    }
    int upper_bound = ub_ - 1;
    // Duyệt từ các điểm in_flight cao nhất đi xuống để ưu tiên miền trên
    for (auto it = in_flight_.rbegin(); it != in_flight_.rend(); ++it) {
      int seg_lo = *it + 1;
      int seg_hi = upper_bound;
      if (seg_lo <= seg_hi) {
        return seg_lo + (seg_hi - seg_lo) / 2;
      }
      upper_bound = *it - 1;
    }
    if (lo_ <= upper_bound) {
      return lo_ + (upper_bound - lo_) / 2;
    }
    return std::nullopt;
  }

  std::optional<int> pick_linear_down_locked() const {
    for (int h = ub_ - 1; h >= lo_; --h) {
      if (!in_flight_.count(h)) return h;
    }
    return std::nullopt;
  }

  /**
   * Tìm khoảng mở (không chứa in-flight) dài nhất trong [lo_, ub_ - 1]
   * và trả về trung điểm của nó. Giúp các luồng tự động phủ đều không gian bound.
   */
  std::optional<int> pick_largest_gap_midpoint_locked() const {
    int best_len = 0;
    int best_mid = -1;
    int prev = lo_ - 1;

    auto consider = [&](int left_exclusive, int right_exclusive) {
      int seg_lo = left_exclusive + 1;
      int seg_hi = right_exclusive - 1;
      if (seg_lo <= seg_hi) {
        int len = seg_hi - seg_lo + 1;
        if (len > best_len) {
          best_len = len;
          best_mid = seg_lo + (seg_hi - seg_lo) / 2;
        }
      }
    };

    for (int h : in_flight_) {
      consider(prev, h);
      prev = h;
    }
    consider(prev, ub_);

    if (best_len == 0) return std::nullopt;
    return best_mid;
  }

  /**
   * Chia đều: khi chưa có luồng nào chạy thì chọn trung điểm;
   * khi đã có các luồng khác, chọn điểm nằm giữa khoảng mở lớn nhất.
   */
  std::optional<int> pick_equidistant_locked() const {
    if (in_flight_.empty()) {
      return lo_ + (ub_ - 1 - lo_) / 2;
    }
    return pick_largest_gap_midpoint_locked();
  }

  void log_event_locked(int worker_id,
                        const std::string& tag,
                        int horizon,
                        const std::string& extra) const {
    double gap = (lo_ > 0) ? (double(ub_ - lo_) / double(lo_)) * 100.0 : 0.0;
    std::ostringstream oss;
    oss << "[t=" << std::fixed << std::setprecision(2) << elapsed_sec() << "s]"
        << " [W" << worker_id << "] " << tag << " H=" << horizon
        << " -> [LB=" << lo_ << ", UB=" << ub_ << "]"
        << " gap=" << std::setprecision(2) << gap << "%";
    if (!extra.empty()) oss << " " << extra;
    std::cout << oss.str() << std::endl;
  }

  mutable std::mutex mu_;
  int lo_;
  int ub_;
  std::atomic<int> lo_atomic_;
  std::atomic<int> ub_atomic_;
  SplitMode mode_;
  double gap_threshold_;
  double time_limit_sec_;
  std::chrono::steady_clock::time_point start_time_;
  mutable std::atomic<bool> global_stop_;
  std::set<int> in_flight_;
};

/**
 * Terminator tích hợp trực tiếp với SAT solver (callback kiểu C cho Kissat).
 * Cho phép solver tự dừng sớm ngay khi luồng khác đã làm lỗi thời horizon H
 * hoặc khi hết time limit (không cần thread phụ hay signal).
 */
class BoundTerminator {
 public:
  BoundTerminator(const BoundManager& mgr, int horizon)
      : mgr_(mgr), horizon_(horizon) {}

  bool terminate() {
    if ((++checks_ & 1023) != 0) return false; // giảm chi phí kiểm tra atomic
    return mgr_.should_abort_horizon(horizon_);
  }

  static int callback(void* state) {
    return static_cast<BoundTerminator*>(state)->terminate() ? 1 : 0;
  }

 private:
  const BoundManager& mgr_;
  int horizon_;
  uint64_t checks_ = 0;
};

} // namespace rcfjssp
