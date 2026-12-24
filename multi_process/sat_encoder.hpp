#pragma once

#include <algorithm>
#include <cstdint>
#include <initializer_list>
#include <limits>
#include <map>
#include <memory>
#include <mutex>
#include <numeric>
#include <optional>
#include <tuple>
#include <utility>
#include <vector>

#include "instance.hpp"
#include "kissat_solver.hpp"
#include "pblib/pb2cnf.h"

namespace rcfjssp {

/**
 * Bộ mã hoá SAT cho RCFJSSP trên KissatSolver + PBLib: "có lịch nào nằm trong các
 * cửa sổ `window` không?".
 *
 * Biến quyết định:
 *  - m(i,k)  : operation i chạy trên máy k.
 *  - x(i,t)  : operation i bắt đầu không muộn hơn t.
 *  - xf(j,t) : job j xong không muộn hơn t (chỉ cho operation cuối của job).
 *
 * Biến phụ, gộp theo job vì mỗi lúc một job ở nhiều nhất một chỗ. Chúng chỉ được
 * suy ra một chiều (điều kiện -> biến), đủ cho các ràng buộc dạng "nhiều nhất":
 *  - A(j,k,t): job j đang gia công trên máy k tại khe t.
 *  - O(j,k,t): job j chiếm máy k tại t, tức là đang gia công hoặc đã xong mà
 *              operation kế tiếp chưa bắt đầu (còn nằm trong buffer).
 *  - T(j,r,t): job j đang dùng tool r tại t.
 *
 * Buffer: luật gốc là "khi máy k bận, số operation chờ <= y_k". Nó tương đương với
 * "số job chiếm máy k <= y_k + 1 tại mọi t". Khi máy bận: 1 job đang chạy + số chờ.
 * Khi máy rảnh: các job đang chờ đều đã có mặt ở khe bận gần nhất trước đó, gồm job
 * vừa xong và nhiều nhất y_k job chờ.
 */
class SATEncoder {
 public:
  // Literal hằng.
  static constexpr int kFalse = 0;
  static constexpr int kTrue = std::numeric_limits<int>::max();

  SATEncoder(const Instance& inst,
             const TimeWindow& window,
             const Rules& rules,
             KissatSolver& solver)
      : inst_(inst),
        w_(window),
        rules_(rules),
        solver_(solver),
        pb_config_(make_pb_config()),
        pb2cnf_(make_pb2cnf(pb_config_)),
        aux_vars_(1) {
    std::lock_guard<std::mutex> lk(pblib_mutex());
    clause_db_ = std::make_unique<KissatClauseDB>(pb_config_, solver_, n_clauses_);
  }

  // Trả về false khi phát hiện vô nghiệm ngay lúc mã hoá (không cần gọi solver).
  bool build() {
    if (!wip_feasible()) return false;
    create_variables();
    if (infeasible_) return false;
    encode_job_chains();
    encode_machines();
    encode_tools();
    encode_utilities();
    encode_non_renewable_and_wip();
    return !infeasible_;
  }

  std::pair<int, std::vector<ScheduleEntry>> decode() const {
    std::vector<ScheduleEntry> sched(inst_.ops.size());
    int cmax = 0;
    for (const auto& o : inst_.ops) {
      const int i = o.op_id;
      int st = w_.ES[i];
      while (st < w_.LS[i] && !is_true(x_lit(i, st))) ++st;
      for (size_t q = 0; q < o.modes.size(); ++q) {
        if (!is_true(m_[i][q])) continue;
        sched[i] = {o.modes[q].machine, st, st + o.modes[q].pt};
        break;
      }
      cmax = std::max(cmax, sched[i].end);
    }
    return {cmax, sched};
  }

  int num_vars() const { return top_var_; }
  int64_t num_clauses() const { return n_clauses_; }

 private:
  class KissatClauseDB : public ClauseDatabase {
   public:
    KissatClauseDB(PBConfig cfg, KissatSolver& solver, int64_t& n_clauses)
        : ClauseDatabase(std::move(cfg)), solver_(solver), n_clauses_(n_clauses) {}

   protected:
    void addClauseIntern(const std::vector<int32_t>& cl) override {
      for (int32_t lit : cl) solver_.add(lit);
      solver_.add(0);
      ++n_clauses_;
    }

   private:
    KissatSolver& solver_;
    int64_t& n_clauses_;
  };

  // PBLib dùng biến static toàn cục (FormulaClass::*, Sorting::*), nên mọi lời gọi
  // PBLib, kể cả hàm dựng, phải tuần tự giữa các luồng.
  static std::mutex& pblib_mutex() {
    static std::mutex mu;
    return mu;
  }

  static PB2CNF make_pb2cnf(PBConfig& cfg) {
    std::lock_guard<std::mutex> lk(pblib_mutex());
    return PB2CNF(cfg);
  }

  static PBConfig make_pb_config() {
    PBConfig cfg = std::make_shared<PBConfigClass>();
    cfg->amo_encoder = AMO_ENCODER::BEST;
    cfg->amk_encoder = AMK_ENCODER::BEST;
    cfg->pb_encoder = PB_ENCODER::BEST;
    cfg->print_used_encodings = false;
    return cfg;
  }

  // ==========================================================================
  // Literal & mệnh đề
  // ==========================================================================

  int new_var() { return ++top_var_; }

  static int neg(int lit) {
    if (lit == kTrue) return kFalse;
    if (lit == kFalse) return kTrue;
    return -lit;
  }

  bool is_true(int lit) const {
    return lit == kTrue || (lit != kFalse && solver_.val(lit) > 0);
  }

  int x_lit(int i, int t) const {
    if (t < w_.ES[i]) return kFalse;
    if (t >= w_.LS[i]) return kTrue;
    return x_base_[i] + (t - w_.ES[i]);
  }

  // Chỉ dùng cho operation cuối của job.
  int xf_lit(int i, int t) const {
    if (t < w_.EF[i]) return kFalse;
    if (t >= w_.LF[i]) return kTrue;
    return xf_base_[i] + (t - w_.EF[i]);
  }

  template <class Lits>
  void add_clause_range(const Lits& lits) {
    for (int lit : lits) {
      if (lit == kTrue) return;
    }
    bool has_any = false;
    for (int lit : lits) {
      if (lit == kFalse) continue;
      solver_.add(lit);
      has_any = true;
    }
    if (!has_any) {
      infeasible_ = true;
      return;
    }
    solver_.add(0);
    ++n_clauses_;
  }

  void add_clause(std::initializer_list<int> lits) { add_clause_range(lits); }
  void add_clause(const std::vector<int>& lits) { add_clause_range(lits); }

  // sum(w_i * lit_i) <= bound bằng PBLib.
  void encode_pblib(const std::vector<PBLib::WeightedLit>& wlits, int64_t bound) {
    PBLib::PBConstraint con(wlits, PBLib::LEQ, bound);
    std::lock_guard<std::mutex> lk(pblib_mutex());
    clause_db_->deleteIsSetToUnsatFlag();
    aux_vars_.resetAuxVarsTo(top_var_ + 1);
    pb2cnf_.encode(con, *clause_db_, aux_vars_);
    top_var_ = std::max(top_var_, static_cast<int>(aux_vars_.getBiggestReturnedAuxVar()));
    if (clause_db_->isSetToUnsat()) infeasible_ = true;
  }

  // Nhiều nhất k literal đúng (k >= 0). Các literal đều là biến, không phải hằng.
  void encode_at_most(const std::vector<int>& lits, int k) {
    const int n = static_cast<int>(lits.size());
    if (n <= k) return;
    if (k == 0) {
      for (int lit : lits) add_clause({-lit});
      return;
    }
    if (n == k + 1) {
      std::vector<int> clause;
      clause.reserve(n);
      for (int lit : lits) clause.push_back(-lit);
      add_clause(clause);
      return;
    }
    std::vector<PBLib::WeightedLit> wlits;
    wlits.reserve(n);
    for (int lit : lits) wlits.emplace_back(lit, 1);
    encode_pblib(wlits, k);
  }

  // sum(w_i * lit_i) <= bound; literal có thể là hằng.
  void encode_pb_leq(std::vector<std::pair<int64_t, int>> terms, int64_t bound) {
    size_t n = 0;
    for (const auto& [weight, lit] : terms) {
      if (lit == kTrue) bound -= weight;
      else if (lit != kFalse) terms[n++] = {weight, lit};
    }
    terms.resize(n);
    gcd_normalize_pb(terms, bound);
    if (bound < 0) {
      infeasible_ = true;
      return;
    }
    int64_t total = 0;
    for (const auto& term : terms) total += term.first;
    if (total <= bound) return;

    if (const auto* covers = minimal_covers(terms, bound)) {
      std::vector<int> clause;
      for (const auto& cover : *covers) {
        clause.clear();
        for (int q : cover) clause.push_back(-terms[q].second);
        add_clause(clause);
      }
      return;
    }
    std::vector<PBLib::WeightedLit> wlits;
    wlits.reserve(terms.size());
    for (const auto& [weight, lit] : terms) wlits.emplace_back(lit, weight);
    encode_pblib(wlits, bound);
  }

  // ==========================================================================
  // Tập phủ tối thiểu của một ràng buộc PB
  // ==========================================================================

  using Covers = std::vector<std::vector<int>>;

  static constexpr size_t kMaxCoverTerms = 20;
  static constexpr size_t kMaxCovers = 400;

  // Mọi tập chỉ số tối thiểu có tổng trọng số > bound: cấm từng tập là đủ thay cho
  // ràng buộc, không cần biến phụ. Trả về nullptr khi có quá nhiều tập. Kết quả được
  // nhớ lại, vì cùng một ràng buộc lặp lại ở rất nhiều thời điểm t.
  const Covers* minimal_covers(const std::vector<std::pair<int64_t, int>>& terms,
                               int64_t bound) {
    if (terms.size() > kMaxCoverTerms) return nullptr;
    std::vector<int64_t> key;
    key.reserve(terms.size() + 1);
    for (const auto& term : terms) key.push_back(term.first);
    key.push_back(bound);
    auto [it, inserted] = covers_.try_emplace(key);
    if (inserted) it->second = enumerate_covers(key);
    return it->second ? &*it->second : nullptr;
  }

  // `key` = các trọng số rồi tới bound.
  static std::optional<Covers> enumerate_covers(const std::vector<int64_t>& key) {
    const int n = static_cast<int>(key.size()) - 1;
    const int64_t bound = key[n];
    // Xét trọng số giảm dần: tập là tối thiểu khi và chỉ khi bỏ phần tử cuối (nhỏ
    // nhất) ra thì tổng không còn vượt bound.
    std::vector<int> order(n);
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&](int a, int b) { return key[a] > key[b]; });
    std::vector<int64_t> rest(n + 1, 0);
    for (int q = n - 1; q >= 0; --q) rest[q] = rest[q + 1] + key[order[q]];

    Covers covers;
    std::vector<int> chosen;
    auto extend = [&](auto&& self, int from, int64_t sum) -> bool {
      for (int q = from; q < n && sum + rest[q] > bound; ++q) {
        chosen.push_back(order[q]);
        const int64_t next = sum + key[order[q]];
        if (next > bound) {
          if (covers.size() >= kMaxCovers) return false;
          covers.push_back(chosen);
        } else if (!self(self, q + 1, next)) {
          return false;
        }
        chosen.pop_back();
      }
      return true;
    };
    if (!extend(extend, 0, 0)) return std::nullopt;
    return covers;
  }

  // ==========================================================================
  // Biến quyết định
  // ==========================================================================

  void create_variables() {
    const size_t n = inst_.ops.size();
    m_.resize(n);
    x_base_.assign(n, 0);
    xf_base_.assign(n, 0);

    for (const auto& o : inst_.ops) {
      const int i = o.op_id;

      // Mode không xếp vừa cửa sổ bị loại; còn đúng một mode thì cố định luôn.
      std::vector<int> usable;
      for (size_t q = 0; q < o.modes.size(); ++q) {
        if (w_.ES[i] + o.modes[q].pt <= w_.LF[i]) usable.push_back(static_cast<int>(q));
      }
      m_[i].assign(o.modes.size(), kFalse);
      if (usable.empty()) {
        infeasible_ = true;
        return;
      }
      if (usable.size() == 1) {
        m_[i][usable[0]] = kTrue;
      } else {
        std::vector<int> lits;
        for (int q : usable) lits.push_back(m_[i][q] = new_var());
        add_clause(lits);
        encode_at_most(lits, 1);
      }

      x_base_[i] = top_var_ + 1;
      top_var_ += std::max(0, w_.LS[i] - w_.ES[i]);
      for (int t = w_.ES[i]; t + 1 < w_.LS[i]; ++t) add_clause({-x_lit(i, t), x_lit(i, t + 1)});

      if (o.succ < 0) {
        xf_base_[i] = top_var_ + 1;
        top_var_ += std::max(0, w_.LF[i] - w_.EF[i]);
        for (int t = w_.EF[i]; t + 1 < w_.LF[i]; ++t) {
          add_clause({-xf_lit(i, t), xf_lit(i, t + 1)});
        }
      }
    }
  }

  // ==========================================================================
  // Thứ tự trong job và thời điểm xong job
  // ==========================================================================

  void encode_job_chains() {
    for (const auto& o : inst_.ops) {
      if (o.succ >= 0) encode_successor(o);
      else encode_job_end(o);
    }
  }

  // Operation j bắt đầu ở t + p thì i đã bắt đầu ở t. Vế p_min không phụ thuộc mode,
  // nên chuỗi các vế này lan truyền được qua cả job.
  void encode_successor(const OpData& o) {
    const int i = o.op_id, j = o.succ;
    auto link = [&](int not_mode, int p) {
      const int t_hi = std::min(w_.LS[i] - 1, w_.LS[j] - p);
      for (int t = w_.ES[j] - p; t <= t_hi; ++t) {
        add_clause({not_mode, neg(x_lit(j, t + p)), x_lit(i, t)});
      }
    };
    link(kFalse, o.p_min);
    for (size_t q = 0; q < o.modes.size(); ++q) {
      if (m_[i][q] != kFalse && o.modes[q].pt > o.p_min) link(neg(m_[i][q]), o.modes[q].pt);
    }
  }

  // xf(t + p) <-> x(t) với p của mode được chọn.
  void encode_job_end(const OpData& o) {
    const int i = o.op_id;
    for (int t = w_.EF[i] - o.p_min; t < w_.LS[i]; ++t) {
      add_clause({neg(xf_lit(i, t + o.p_min)), x_lit(i, t)});
    }
    for (size_t q = 0; q < o.modes.size(); ++q) {
      if (m_[i][q] == kFalse) continue;
      const int not_mode = neg(m_[i][q]), p = o.modes[q].pt;
      const int t_lo = std::min(w_.ES[i], w_.EF[i] - p);
      const int t_hi = std::max(w_.LS[i], w_.LF[i] - p);
      for (int t = t_lo; t <= t_hi; ++t) {
        if (p > o.p_min) add_clause({not_mode, neg(xf_lit(i, t + p)), x_lit(i, t)});
        add_clause({not_mode, neg(x_lit(i, t)), xf_lit(i, t + p)});
      }
    }
  }

  // ==========================================================================
  // Máy: không chồng lấn và buffer
  // ==========================================================================

  // Operation `op` với mode `mode` có thể giữ một tài nguyên trong [from, to).
  struct Usage {
    int job, op, mode;
    int from, to;
  };

  int usage_mode(const Usage& u) const { return m_[u.op][u.mode]; }
  int usage_pt(const Usage& u) const { return inst_.ops[u.op].modes[u.mode].pt; }

  // Các job có thể giữ tài nguyên tại t. `usages` được xếp theo job.
  static std::vector<int> jobs_at(const std::vector<Usage>& usages, int t) {
    std::vector<int> jobs;
    for (const auto& u : usages) {
      if (u.from <= t && t < u.to && (jobs.empty() || jobs.back() != u.job)) {
        jobs.push_back(u.job);
      }
    }
    return jobs;
  }

  // Tạo một literal cho mỗi job trong `jobs`; `per_job[job]` là literal đó.
  std::vector<int> new_job_lits(const std::vector<int>& jobs, std::vector<int>& per_job) {
    std::vector<int> lits;
    lits.reserve(jobs.size());
    for (int j : jobs) lits.push_back(per_job[j] = new_var());
    return lits;
  }

  void encode_machines() {
    std::vector<int> run_lit(inst_.jobs.size()), occ_lit(inst_.jobs.size());
    for (int k : inst_.machines) {
      std::vector<Usage> runs, stays;  // đang gia công; chiếm chỗ (kể cả đang chờ)
      for (int i : inst_.mach_ops.at(k)) {
        const auto& o = inst_.ops[i];
        for (size_t q = 0; q < o.modes.size(); ++q) {
          if (o.modes[q].machine != k || m_[i][q] == kFalse) continue;
          const int run_end = std::min(w_.LF[i], w_.LS[i] + o.modes[q].pt);
          const int stay_end = o.succ >= 0 ? w_.LS[o.succ] : run_end;
          runs.push_back({o.job_id, i, static_cast<int>(q), w_.ES[i], run_end});
          stays.push_back({o.job_id, i, static_cast<int>(q), w_.ES[i], stay_end});
        }
      }
      if (runs.empty()) continue;

      const int places = inst_.mbuf[k - 1] + 1;
      const bool buffers = rules_.machine_buffers;
      int t_lo = std::numeric_limits<int>::max(), t_hi = 0;
      for (const auto& u : stays) {
        t_lo = std::min(t_lo, u.from);
        t_hi = std::max(t_hi, u.to);
      }
      for (int t = t_lo; t < t_hi; ++t) {
        const auto occ_jobs = buffers ? jobs_at(stays, t) : std::vector<int>{};
        const bool need_occ = static_cast<int>(occ_jobs.size()) > places;
        // Khi chỉ có một chỗ, "nhiều nhất một job chiếm" đã bao hàm không chồng lấn.
        const auto run_jobs = (buffers && places == 1) ? std::vector<int>{} : jobs_at(runs, t);
        const bool need_run = run_jobs.size() >= 2;
        if (need_run) {
          const auto lits = new_job_lits(run_jobs, run_lit);
          for (const auto& u : runs) {
            if (u.from <= t && t < u.to) add_running(u, t, run_lit[u.job]);
          }
          encode_at_most(lits, 1);
        }
        if (need_occ) {
          const auto lits = new_job_lits(occ_jobs, occ_lit);
          if (need_run) {
            for (int j : run_jobs) add_clause({-run_lit[j], occ_lit[j]});
          }
          for (const auto& u : stays) {
            if (!(u.from <= t && t < u.to)) continue;
            const int succ = inst_.ops[u.op].succ;
            if (succ >= 0) {
              add_clause({neg(usage_mode(u)), neg(x_lit(u.op, t)), x_lit(succ, t), occ_lit[u.job]});
            } else if (!need_run) {
              add_running(u, t, occ_lit[u.job]);
            }
          }
          encode_at_most(lits, places);
        }
      }
    }
  }

  // u đang gia công tại t -> lit.
  void add_running(const Usage& u, int t, int lit) {
    add_clause({neg(usage_mode(u)), neg(x_lit(u.op, t)), x_lit(u.op, t - usage_pt(u)), lit});
  }

  // ==========================================================================
  // Tools và utilities
  // ==========================================================================

  void encode_tools() {
    std::vector<int> tool_lit(inst_.jobs.size());
    for (int r : active_tools(inst_, rules_)) {
      std::vector<Usage> runs;
      for (const auto& o : inst_.ops) {
        if (o.tool != r) continue;
        for (size_t q = 0; q < o.modes.size(); ++q) {
          if (m_[o.op_id][q] == kFalse) continue;
          runs.push_back({o.job_id, o.op_id, static_cast<int>(q), w_.ES[o.op_id],
                          std::min(w_.LF[o.op_id], w_.LS[o.op_id] + o.modes[q].pt)});
        }
      }
      const int cap = inst_.tcap.at(r);
      for (int t = 0; t < w_.H; ++t) {
        const auto jobs = jobs_at(runs, t);
        if (static_cast<int>(jobs.size()) <= cap) continue;
        const auto lits = new_job_lits(jobs, tool_lit);
        int last_op = -1;
        for (const auto& u : runs) {
          if (!(u.from <= t && t < u.to)) continue;
          const int p_min = inst_.ops[u.op].p_min;
          if (u.op != last_op) {  // đúng với mọi mode
            add_clause({neg(x_lit(u.op, t)), x_lit(u.op, t - p_min), tool_lit[u.job]});
            last_op = u.op;
          }
          if (usage_pt(u) > p_min) add_running(u, t, tool_lit[u.job]);
        }
        encode_at_most(lits, cap);
      }
    }
  }

  void encode_utilities() {
    const auto utils = active_utilities(inst_, rules_);
    if (utils.empty()) return;
    std::vector<Usage> runs;
    for (const auto& o : inst_.ops) {
      for (size_t q = 0; q < o.modes.size(); ++q) {
        if (m_[o.op_id][q] == kFalse) continue;
        runs.push_back({o.job_id, o.op_id, static_cast<int>(q), w_.ES[o.op_id],
                        std::min(w_.LF[o.op_id], w_.LS[o.op_id] + o.modes[q].pt)});
      }
    }
    for (int t = 0; t < w_.H; ++t) {
      std::vector<int> run_lit(runs.size(), 0);  // dùng chung cho mọi utility tại t
      for (int r : utils) {
        const int64_t cap = inst_.ucap.at(r);
        std::vector<std::pair<int64_t, size_t>> users;
        int64_t total = 0;
        for (size_t v = 0; v < runs.size(); ++v) {
          const auto& u = runs[v];
          if (!(u.from <= t && t < u.to)) continue;
          const auto& rates = inst_.ops[u.op].modes[u.mode].utils;
          const auto it = rates.find(r);
          if (it == rates.end() || it->second <= 0) continue;
          users.emplace_back(it->second, v);
          total += it->second;
        }
        if (total <= cap) continue;
        std::vector<std::pair<int64_t, int>> terms;
        for (const auto& [rate, v] : users) {
          if (run_lit[v] == 0) {
            run_lit[v] = new_var();
            add_running(runs[v], t, run_lit[v]);
          }
          terms.emplace_back(rate, run_lit[v]);
        }
        encode_pb_leq(std::move(terms), cap);
      }
    }
  }

  // ==========================================================================
  // Tài nguyên không tái tạo và WIP buffer
  // ==========================================================================

  bool wip_feasible() const {
    if (!rules_.resources || inst_.n_arb == 0) return true;
    for (const auto& [z, wz] : inst_.wcap) {
      int64_t lowest = 0;  // tồn kho khi mọi job đã tiêu thụ và chưa job nào sản xuất
      bool used = false;
      for (const auto& [r, ar] : inst_.arb) {
        if (ar.wip_buf != z) continue;
        used = true;
        lowest += ar.init;
        for (const auto& j : inst_.jobs) lowest -= amount(j.req, r);
      }
      if (used && lowest > wz) return false;
    }
    return true;
  }

  static int64_t amount(const std::map<int, int64_t>& amounts, int r) {
    const auto it = amounts.find(r);
    return it == amounts.end() ? 0 : it->second;
  }

  // Job lấy nguyên liệu khi operation đầu bắt đầu, nhập sản phẩm khi operation cuối xong.
  void encode_non_renewable_and_wip() {
    if (!rules_.resources || inst_.n_arb == 0) return;
    const size_t n_jobs = inst_.jobs.size();

    // Tồn kho >= 0: (đã lấy) + (chưa nhập) <= init + (tổng sẽ nhập).
    for (const auto& [r, ar] : inst_.arb) {
      std::vector<int64_t> cons(n_jobs), prod(n_jobs);
      for (size_t j = 0; j < n_jobs; ++j) {
        cons[j] = amount(inst_.jobs[j].req, r);
        prod[j] = amount(inst_.jobs[j].prod, r);
      }
      const int64_t bound = ar.init + std::accumulate(prod.begin(), prod.end(), int64_t{0});
      for (int t = 0; t <= w_.H; ++t) {
        std::vector<std::pair<int64_t, int>> terms;
        for (size_t j = 0; j < n_jobs; ++j) {
          const auto& job = inst_.jobs[j];
          if (cons[j] > 0) terms.emplace_back(cons[j], x_lit(job.first_op(), t));
          if (prod[j] > 0) terms.emplace_back(prod[j], neg(xf_lit(job.last_op(), t)));
        }
        encode_pb_leq(std::move(terms), bound);
      }
    }

    // Tổng tồn trong kho z <= W_z: (đã nhập) + (chưa lấy) <= W_z - init + (tổng sẽ lấy).
    for (const auto& [z, wz] : inst_.wcap) {
      std::vector<int64_t> cons(n_jobs, 0), prod(n_jobs, 0);
      int64_t init = 0;
      for (const auto& [r, ar] : inst_.arb) {
        if (ar.wip_buf != z) continue;
        init += ar.init;
        for (size_t j = 0; j < n_jobs; ++j) {
          cons[j] += amount(inst_.jobs[j].req, r);
          prod[j] += amount(inst_.jobs[j].prod, r);
        }
      }
      const int64_t bound = wz - init + std::accumulate(cons.begin(), cons.end(), int64_t{0});
      for (int t = 0; t <= w_.H; ++t) {
        std::vector<std::pair<int64_t, int>> terms;
        for (size_t j = 0; j < n_jobs; ++j) {
          const auto& job = inst_.jobs[j];
          if (prod[j] > 0) terms.emplace_back(prod[j], xf_lit(job.last_op(), t));
          if (cons[j] > 0) terms.emplace_back(cons[j], neg(x_lit(job.first_op(), t)));
        }
        encode_pb_leq(std::move(terms), bound);
      }
    }
  }

  const Instance& inst_;
  const TimeWindow& w_;
  const Rules& rules_;
  KissatSolver& solver_;
  PBConfig pb_config_;
  PB2CNF pb2cnf_;
  std::unique_ptr<KissatClauseDB> clause_db_;
  AuxVarManager aux_vars_;

  int top_var_ = 0;
  int64_t n_clauses_ = 0;
  bool infeasible_ = false;

  std::vector<std::vector<int>> m_;  // [op][chỉ số mode] -> literal
  std::vector<int> x_base_, xf_base_;  // biến đầu tiên của x(i, ES..), xf(i, EF..)
  std::map<std::vector<int64_t>, std::optional<Covers>> covers_;
};

} // namespace rcfjssp
