#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <limits>
#include <numeric>
#include <optional>
#include <random>
#include <regex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "instance.hpp"
#include "kissat_solver.hpp"
#include "sat_encoder.hpp"

namespace rcfjssp {

/**
 * SAT-LNS: tìm lịch tốt hơn trong vùng lân cận của một lịch đang có.
 *
 * Mỗi bài toán con hỏi SAT: "có lịch nào Cmax <= H mà mọi operation i bắt đầu
 * trong [S_i - left_i, S_i + right_i] không?". Máy và thứ tự vẫn tự do. Cửa sổ
 * hẹp làm công thức nhỏ đi nhiều lần, nên mỗi câu hỏi chỉ mất vài giây.
 *
 *  - SAT  : cho cận trên mới, đúng với toàn bài toán.
 *  - UNSAT: chỉ đúng TRONG VÙNG, không được dùng để nâng cận dưới (trừ khi vùng
 *           trùng với cửa sổ đầy đủ của horizon H).
 */

struct Solution {
  int cmax = std::numeric_limits<int>::max();
  std::vector<ScheduleEntry> sched;

  bool empty() const { return sched.empty(); }
};

// Mức dời sang trái / phải cho phép của từng operation.
struct Neighborhood {
  std::vector<int> left, right;

  Neighborhood() = default;
  Neighborhood(size_t n_ops, int delta) : left(n_ops, delta), right(n_ops, delta) {}
};

// Giao cửa sổ `w` của horizon H với vùng `nb` quanh lịch `sched`, rồi lan truyền lại.
// Trả về std::nullopt khi vùng rỗng (UNSAT trong vùng, không cần gọi SAT).
inline std::optional<TimeWindow> restrict_windows(const Instance& inst,
                                                  const TimeWindow& w,
                                                  const std::vector<ScheduleEntry>& sched,
                                                  const Neighborhood& nb,
                                                  const Rules& rules) {
  TimeWindow res = w;
  for (const auto& o : inst.ops) {
    int i = o.op_id;
    int p_max = 0;
    for (const auto& md : o.modes) p_max = std::max(p_max, md.pt);
    res.ES[i] = std::max(res.ES[i], sched[i].start - nb.left[i]);
    res.LS[i] = std::min(res.LS[i], sched[i].start + nb.right[i]);
    res.EF[i] = std::max(res.EF[i], res.ES[i] + o.p_min);
    res.LF[i] = std::min(res.LF[i], res.LS[i] + p_max);
    if (res.ES[i] > res.LS[i] || res.EF[i] > res.LF[i]) return std::nullopt;
  }
  return propagate_windows(inst, res, rules);
}

/**
 * Trạng thái tìm kiếm của một luồng LNS. Mỗi lần thử chọn một trong ba kiểu vùng
 * quanh lịch hiện tại:
 *  - kAll : mọi operation dời tối đa ±delta.
 *  - kJobs: vài job ngẫu nhiên được đặt lại tuỳ ý, phần còn lại chỉ dời ít.
 *  - kSpan: các operation trong một đoạn thời gian được xếp lại tuỳ ý trong đoạn
 *           đó, phần còn lại chỉ dời ít.
 * kAll hạ Cmax nhanh nhất; hai kiểu kia đổi được cấu trúc của lịch, nên thoát được
 * những chỗ mà kAll đã kẹt.
 *
 * Với mỗi kiểu, luồng tự học hai đại lượng:
 *  - step : mức giảm Cmax đòi hỏi. Thành công thì gấp đôi, thất bại thì chia đôi.
 *  - scale: độ rộng vùng. Vùng rỗng thì nới; hết giờ hoặc giải chậm thì thu lại.
 */
class LnsSearch {
 public:
  enum Kind { kAll, kJobs, kSpan, kNumKinds };

  static const char* kind_name(Kind k) {
    static const char* const names[] = {"all", "jobs", "span"};
    return names[k];
  }

  struct Task {
    Kind kind = kAll;
    int horizon = 0;           // hỏi: có lịch Cmax <= horizon trong vùng `nb` không?
    int step = 0;              // mức giảm so với lịch hiện tại
    int size = 0;              // delta, số job hoặc độ dài đoạn (để ghi log)
    double time_factor = 1.0;  // phần giới hạn thời gian dành cho câu hỏi này
    Neighborhood nb;
  };

  LnsSearch(const Instance& inst, int lane, unsigned seed) : inst_(inst), rng_(seed) {
    // Mỗi luồng bắt đầu với delta khác nhau, tính theo thời gian gia công trung bình.
    static constexpr double kWidth[] = {0.8, 0.65, 1.0, 0.9};
    double sum = 0.0;
    int n = 0;
    for (const auto& o : inst.ops) {
      for (const auto& md : o.modes) {
        sum += md.pt;
        ++n;
      }
    }
    base_delta_ = std::max(1.0, kWidth[lane % 4] * sum / std::max(1, n));
    scale_.fill(1.0);
    step_.fill(delta());
  }

  const Solution& current() const { return cur_; }

  // Chuyển sang lịch tốt hơn do luồng khác tìm được.
  void adopt(Solution better) {
    cur_ = std::move(better);
    all_exhausted_ = false;
  }

  Task next(int lb, int ub) {
    Task task;
    task.kind = pick_kind();
    task.horizon = std::max(lb, std::min(cur_.cmax - step_[task.kind], ub - 1));
    task.step = cur_.cmax - task.horizon;
    // Bước lớn nếu làm được thì thường ra ngay, nên không đáng chờ lâu.
    if (task.step > 1) task.time_factor = 0.5;
    switch (task.kind) {
      case kJobs: free_jobs(task); break;
      case kSpan: free_span(task); break;
      default:
        task.size = delta();
        task.nb = Neighborhood(inst_.ops.size(), task.size);
    }
    return task;
  }

  // `effort`: thời gian đã dùng / giới hạn đầy đủ của một bài toán con.
  void on_solution(const Task& task, int cmax, std::vector<ScheduleEntry> sched, double effort) {
    step_[task.kind] = std::min(2 * std::max(1, task.step), delta());
    if (effort > 0.3) rescale(task.kind, 0.93);
    cur_.cmax = cmax;
    cur_.sched = std::move(sched);
    all_exhausted_ = false;
  }

  // Vùng không có lịch cần tìm.
  void on_unsat(const Task& task, double effort) {
    if (lower_step(task)) return;
    if (effort < 0.5) rescale(task.kind, effort < 0.1 ? 1.1 : 1.05);
  }

  void on_timeout(const Task& task) { rescale(task.kind, lower_step(task) ? 0.95 : 0.85); }

 private:
  static constexpr double kMinScale = 0.5;
  static constexpr double kMaxScale = 8.0;

  int delta() const {
    return std::max(1, static_cast<int>(std::lround(scale_[kAll] * base_delta_)));
  }

  void rescale(Kind k, double factor) {
    scale_[k] = std::clamp(scale_[k] * factor, kMinScale, kMaxScale);
  }

  // Trả về false khi bước đã nhỏ nhất, tức là chính vùng này không cải thiện được.
  bool lower_step(const Task& task) {
    if (task.step > 1) {
      step_[task.kind] = task.step / 2;
      return true;
    }
    if (task.kind == kAll) all_exhausted_ = true;
    return false;
  }

  Kind pick_kind() {
    // kAll không có yếu tố ngẫu nhiên: thất bại rồi thì chỉ thử lại khi có lịch mới.
    const double r = std::uniform_real_distribution<double>(0.0, 1.0)(rng_);
    if (!all_exhausted_ && r < 0.5) return kAll;
    return rng_() % 2 ? kJobs : kSpan;
  }

  Neighborhood small_moves() const {
    return Neighborhood(inst_.ops.size(), std::max(1, static_cast<int>(0.6 * base_delta_)));
  }

  void free_jobs(Task& task) {
    const int n_jobs = static_cast<int>(inst_.jobs.size());
    const int pick = std::uniform_int_distribution<int>(1, 4)(rng_);
    task.size = std::clamp(static_cast<int>(std::lround(pick * scale_[kJobs])), 1, n_jobs);
    task.nb = small_moves();
    std::vector<int> order(n_jobs);
    std::iota(order.begin(), order.end(), 0);
    std::shuffle(order.begin(), order.end(), rng_);
    for (int q = 0; q < task.size; ++q) {
      for (int i : inst_.jobs[order[q]].ops) task.nb.left[i] = task.nb.right[i] = kAnywhere;
    }
  }

  void free_span(Task& task) {
    const double share = std::uniform_real_distribution<double>(0.08, 0.3)(rng_);
    const int len = std::max(4, static_cast<int>(share * scale_[kSpan] * cur_.cmax));
    const int from = std::uniform_int_distribution<int>(-len / 2, cur_.cmax - len / 2)(rng_);
    task.size = len;
    task.nb = small_moves();
    for (size_t i = 0; i < cur_.sched.size(); ++i) {
      const int st = cur_.sched[i].start;
      if (st < from || st >= from + len) continue;
      task.nb.left[i] = std::max(task.nb.left[i], st - from);
      task.nb.right[i] = std::max(task.nb.right[i], from + len - st);
    }
  }

  static constexpr int kAnywhere = 1 << 28;

  const Instance& inst_;
  std::mt19937 rng_;
  Solution cur_;
  double base_delta_ = 1.0;
  std::array<double, kNumKinds> scale_;
  std::array<int, kNumKinds> step_;
  bool all_exhausted_ = false;   // kAll với step = 1 đã thất bại quanh lịch hiện tại
};

// Đọc lịch JSON (định dạng của export_schedule_json / checker.py) và kiểm tính khả
// thi. Ném std::runtime_error nếu lịch thiếu operation hoặc vi phạm ràng buộc.
inline Solution load_schedule_json(const Instance& inst,
                                   const std::string& path,
                                   const Rules& rules) {
  std::ifstream in(path);
  if (!in) throw std::runtime_error("cannot open schedule file: " + path);
  std::stringstream ss;
  ss << in.rdbuf();
  const std::string text = ss.str();

  Solution sol;
  sol.cmax = 0;
  sol.sched.assign(inst.ops.size(), ScheduleEntry{});
  std::vector<char> seen(inst.ops.size(), 0);
  static const std::regex entry(
      R"re("J(\d+)\.O(\d+)"\s*:\s*\[\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)\s*\])re");
  for (std::sregex_iterator it(text.begin(), text.end(), entry), end; it != end; ++it) {
    const auto& m = *it;
    const std::string name = "J" + m[1].str() + ".O" + m[2].str();
    const int j = std::stoi(m[1]) - 1, pos = std::stoi(m[2]) - 1;
    if (j < 0 || j >= static_cast<int>(inst.jobs.size()) || pos < 0 ||
        pos >= static_cast<int>(inst.jobs[j].ops.size())) {
      throw std::runtime_error("unknown operation in schedule: " + name);
    }
    const int i = inst.jobs[j].ops[pos];
    const ScheduleEntry e{std::stoi(m[3]), std::stoi(m[4]), std::stoi(m[5])};
    const auto& modes = inst.ops[i].modes;
    const bool mode_ok = std::any_of(modes.begin(), modes.end(), [&](const Mode& md) {
      return md.machine == e.machine && md.pt == e.end - e.start;
    });
    if (seen[i] || e.start < 0 || !mode_ok) {
      throw std::runtime_error("invalid machine or duration in schedule: " + name);
    }
    seen[i] = 1;
    sol.sched[i] = e;
    sol.cmax = std::max(sol.cmax, e.end);
  }
  if (std::find(seen.begin(), seen.end(), 0) != seen.end()) {
    throw std::runtime_error("schedule file does not cover every operation: " + path);
  }

  // Kiểm mọi ràng buộc còn lại bằng chính bộ mã hoá: vùng ±0 giữ nguyên mọi thời điểm
  // bắt đầu, nên chỉ SAT khi các thời điểm đó khả thi.
  auto win = preprocess_windows(inst, sol.cmax, rules);
  if (win) win = restrict_windows(inst, *win, sol.sched, Neighborhood(inst.ops.size(), 0), rules);
  if (win) {
    KissatSolver solver;
    SATEncoder enc(inst, *win, rules, solver);
    if (enc.build() && solver.solve() == 10) {
      std::tie(sol.cmax, sol.sched) = enc.decode();
      return sol;
    }
  }
  throw std::runtime_error("schedule violates the constraints: " + path);
}

} // namespace rcfjssp
