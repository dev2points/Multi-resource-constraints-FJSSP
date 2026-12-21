#pragma once

#include <algorithm>
#include <cstdint>
#include <map>
#include <tuple>
#include <unordered_map>
#include <utility>
#include <vector>

#include "cadical.hpp"
#include "instance.hpp"

namespace rcfjssp {

/**
 * Bộ mã hoá SAT đầy đủ cho RCFJSSP trên CaDiCaL::Solver.
 * Triển khai đúng theo encoding.tex & main.py:
 *  - Ordering (x, s, xf, f)
 *  - Mode selection (EXACTLYONE ladder)
 *  - Start-Finish link (Cách 2, phủ cả miền finish)
 *  - Precedence & Transitive closure
 *  - Active state (1 chiều: x & ~xf -> e, m & e -> a)
 *  - Machine No-Overlap (Cách 2: AMO ladder)
 *  - Family G: Tools Capacity (sequential counter, sau bộ lọc)
 *  - Family H: Utilities Capacity (Cách 1: PB BDD, sau bộ lọc)
 *  - Family I: Machine Buffers & Blocking (Cách 1: busy + totalizer)
 *  - Non-renewable & WIP Buffers (PB BDD + chuẩn hoá GCD)
 */
class SATEncoder {
 public:
  // Biểu diễn literal có hằng bool
  static constexpr int kFalse = 0;
  static constexpr int kTrue = std::numeric_limits<int>::max();

  SATEncoder(const Instance& inst,
             const TimeWindow& window,
             const Rules& rules,
             CaDiCaL::Solver& solver)
      : inst_(inst), w_(window), H_(window.H), rules_(rules), solver_(solver) {}

  bool build() {
    if (!check_wip_feasibility()) return false;
    encode_ordering();
    encode_mode_selection();
    encode_start_finish_link();
    encode_precedence();
    encode_transitive_closure();
    encode_active_state();
    encode_machine_no_overlap();
    if (!encode_tools()) return false;
    if (!encode_utilities()) return false;
    encode_machine_buffers();
    if (!encode_non_renewable_and_wip()) return false;
    return !infeasible_;
  }

  std::pair<int, std::vector<ScheduleEntry>> decode() const {
    std::vector<ScheduleEntry> sched(inst_.ops.size());
    int cmax = 0;
    for (const auto& o : inst_.ops) {
      int i = o.op_id;
      int chosen_k = -1;
      int chosen_pt = 0;
      for (const auto& md : o.modes) {
        int mv = lookup_var(m_vars_, {i, md.machine});
        if (mv > 0 && solver_.val(mv) > 0) {
          chosen_k = md.machine;
          chosen_pt = md.pt;
          break;
        }
      }
      int st = w_.LS[i];
      for (int t = w_.ES[i]; t <= w_.LS[i]; ++t) {
        int xv = lookup_var(x_vars_, {i, t});
        if (xv > 0 && solver_.val(xv) > 0) {
          st = t;
          break;
        }
      }
      int en = st + chosen_pt;
      sched[i] = {chosen_k, st, en};
      if (en > cmax) cmax = en;
    }
    return {cmax, sched};
  }

  int num_vars() const { return top_var_; }
  int64_t num_clauses() const { return n_clauses_; }

 private:
  struct PairHash {
    size_t operator()(const std::pair<int, int>& p) const noexcept {
      return (static_cast<size_t>(static_cast<uint32_t>(p.first)) << 32) ^
             static_cast<uint32_t>(p.second);
    }
  };
  struct TripleHash {
    size_t operator()(const std::tuple<int, int, int>& t) const noexcept {
      size_t h = static_cast<size_t>(static_cast<uint32_t>(std::get<0>(t)));
      h = (h * 1315423911u) ^ static_cast<uint32_t>(std::get<1>(t));
      h = (h * 1315423911u) ^ static_cast<uint32_t>(std::get<2>(t));
      return h;
    }
  };
  struct BDDKeyHash {
    size_t operator()(const std::pair<int, int64_t>& p) const noexcept {
      size_t h1 = std::hash<int>{}(p.first);
      size_t h2 = std::hash<int64_t>{}(p.second);
      return h1 ^ (h2 + 0x9e3779b97f4a7c15ULL + (h1 << 6) + (h1 >> 2));
    }
  };

  int new_var() { return ++top_var_; }

  static int neg(int lit) {
    if (lit == kTrue) return kFalse;
    if (lit == kFalse) return kTrue;
    return -lit;
  }

  void add_clause(std::initializer_list<int> lits) {
    bool has_any = false;
    int buf[8];
    int n = 0;
    for (int lit : lits) {
      if (lit == kTrue) return;
      if (lit == kFalse) continue;
      buf[n++] = lit;
      has_any = true;
    }
    if (!has_any) {
      infeasible_ = true;
      return;
    }
    for (int i = 0; i < n; ++i) solver_.add(buf[i]);
    solver_.add(0);
    ++n_clauses_;
  }

  void add_clause_vec(const std::vector<int>& lits) {
    bool has_any = false;
    for (int lit : lits) {
      if (lit == kTrue) return;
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

  int get_var(std::unordered_map<std::pair<int, int>, int, PairHash>& mp,
              int a, int b) {
    auto key = std::make_pair(a, b);
    auto it = mp.find(key);
    if (it != mp.end()) return it->second;
    int v = new_var();
    mp.emplace(key, v);
    return v;
  }

  int get_var3(std::unordered_map<std::tuple<int, int, int>, int, TripleHash>& mp,
               int a, int b, int c) {
    auto key = std::make_tuple(a, b, c);
    auto it = mp.find(key);
    if (it != mp.end()) return it->second;
    int v = new_var();
    mp.emplace(key, v);
    return v;
  }

  static int lookup_var(
      const std::unordered_map<std::pair<int, int>, int, PairHash>& mp,
      const std::pair<int, int>& key) {
    auto it = mp.find(key);
    return (it == mp.end()) ? 0 : it->second;
  }

  int m_var(int i, int k) { return get_var(m_vars_, i, k); }
  int s_var(int i, int t) { return get_var(s_vars_, i, t); }
  int x_var(int i, int t) { return get_var(x_vars_, i, t); }
  int f_var(int i, int t) { return get_var(f_vars_, i, t); }
  int xf_var(int i, int t) { return get_var(xf_vars_, i, t); }
  int e_var(int i, int t) { return get_var(e_vars_, i, t); }
  int a_var(int i, int k, int t) { return get_var3(a_vars_, i, k, t); }
  int b_var(int i, int k, int t) { return get_var3(b_vars_, i, k, t); }
  int busy_var(int k, int t) { return get_var(busy_vars_, k, t); }

  int x_lit(int i, int t) {
    if (t < w_.ES[i]) return kFalse;
    if (t >= w_.LS[i]) return kTrue;
    return x_var(i, t);
  }

  int xf_lit(int i, int t) {
    if (t < w_.EF[i]) return kFalse;
    if (t >= w_.LF[i]) return kTrue;
    return xf_var(i, t);
  }

  // Ladder AMO: sum(lits) <= 1
  void encode_amo_ladder(const std::vector<int>& lits) {
    int n = static_cast<int>(lits.size());
    if (n <= 1) return;
    if (n == 2) {
      add_clause({-lits[0], -lits[1]});
      return;
    }
    std::vector<int> aux(n - 1);
    for (int i = 0; i < n - 1; ++i) aux[i] = new_var();
    add_clause({-lits[0], aux[0]});
    for (int i = 1; i < n - 1; ++i) {
      add_clause({-aux[i - 1], aux[i]});
      add_clause({-lits[i], -aux[i - 1]});
      add_clause({-lits[i], aux[i]});
    }
    add_clause({-lits[n - 1], -aux[n - 2]});
  }

  // EXACTLYONE: ladder AMO + ALO
  void encode_exactly_one_ladder(const std::vector<int>& lits) {
    if (lits.size() == 1) {
      add_clause({lits[0]});
      return;
    }
    add_clause_vec(lits);
    encode_amo_ladder(lits);
  }

  // Sequential counter AtMostK: sum(lits) <= k
  void encode_atmost_seqcounter(const std::vector<int>& lits, int k) {
    int n = static_cast<int>(lits.size());
    if (k < 0) {
      infeasible_ = true;
      return;
    }
    if (n <= k) return;
    if (k == 0) {
      for (int lit : lits) add_clause({-lit});
      return;
    }
    if (k == 1) {
      encode_amo_ladder(lits);
      return;
    }
    // s[i][j] = (sum_{0..i} lits >= j + 1), for i in [0..n-2], j in [0..k-1]
    std::vector<std::vector<int>> s(n - 1, std::vector<int>(k));
    for (int i = 0; i < n - 1; ++i) {
      for (int j = 0; j < k; ++j) s[i][j] = new_var();
    }
    add_clause({-lits[0], s[0][0]});
    for (int j = 1; j < k; ++j) add_clause({-s[0][j]});
    for (int i = 1; i < n - 1; ++i) {
      add_clause({-lits[i], s[i][0]});
      add_clause({-s[i - 1][0], s[i][0]});
      for (int j = 1; j < k; ++j) {
        add_clause({-lits[i], -s[i - 1][j - 1], s[i][j]});
        add_clause({-s[i - 1][j], s[i][j]});
      }
      add_clause({-lits[i], -s[i - 1][k - 1]});
    }
    add_clause({-lits[n - 1], -s[n - 2][k - 1]});
  }

  // Totalizer output vector (length min(lits.size(), ubound))
  // out[j] <-> (sum(lits) >= j + 1) (1-directional -> đủ cho ràng buộc <=)
  std::vector<int> build_totalizer(const std::vector<int>& lits, int ubound) {
    int n = static_cast<int>(lits.size());
    if (n <= 1) return lits;
    int mid = n / 2;
    std::vector<int> left(lits.begin(), lits.begin() + mid);
    std::vector<int> right(lits.begin() + mid, lits.end());
    auto L = build_totalizer(left, ubound);
    auto R = build_totalizer(right, ubound);
    int out_len = std::min(static_cast<int>(L.size() + R.size()), ubound);
    std::vector<int> O(out_len);
    for (int i = 0; i < out_len; ++i) O[i] = new_var();

    for (size_t a = 0; a <= L.size(); ++a) {
      for (size_t b = 0; b <= R.size(); ++b) {
        size_t s = a + b;
        if (s == 0 || static_cast<int>(s) > out_len) continue;
        if (a == 0) {
          add_clause({-R[b - 1], O[s - 1]});
        } else if (b == 0) {
          add_clause({-L[a - 1], O[s - 1]});
        } else {
          add_clause({-L[a - 1], -R[b - 1], O[s - 1]});
        }
      }
    }
    return O;
  }

  // Memoized BDD cho sum(w_i * lit_i) <= bound (tự cấp phát biến mới, không trùng ID)
  bool encode_pb_leq_bdd(std::vector<std::pair<int64_t, int>>& terms,
                         int64_t bound) {
    gcd_normalize_pb(terms, bound);
    if (bound < 0) return false;
    if (terms.empty()) return true;
    int64_t total = 0;
    for (const auto& t : terms) total += t.first;
    if (total <= bound) return true;

    std::sort(terms.begin(), terms.end(),
              [](const auto& a, const auto& b) { return a.first > b.first; });
    int n = static_cast<int>(terms.size());
    std::vector<int64_t> suf(n + 1, 0);
    for (int i = n - 1; i >= 0; --i) suf[i] = suf[i + 1] + terms[i].first;

    // kTrue = luôn thoả, kFalse = luôn sai
    std::unordered_map<std::pair<int, int64_t>, int, BDDKeyHash> memo;
    auto build_node = [&](auto&& self, int i, int64_t rem) -> int {
      if (rem < 0) return kFalse;
      if (i == n || suf[i] <= rem) return kTrue;
      auto key = std::make_pair(i, rem);
      auto it = memo.find(key);
      if (it != memo.end()) return it->second;

      int64_t w = terms[i].first;
      int lit = terms[i].second;
      int low = self(self, i + 1, rem);
      int high = self(self, i + 1, rem - w);
      if (low == high) {
        memo.emplace(key, low);
        return low;
      }

      int z = new_var();
      if (low == kFalse) {
        add_clause({-z});
      } else if (low != kTrue) {
        add_clause({-z, low});
      }
      if (high == kFalse) {
        add_clause({-z, -lit});
      } else if (high != kTrue) {
        add_clause({-z, -lit, high});
      }
      memo.emplace(key, z);
      return z;
    };

    int root = build_node(build_node, 0, bound);
    if (root == kFalse) return false;
    if (root != kTrue) add_clause({root});
    return true;
  }

  bool check_wip_feasibility() {
    if (!rules_.resources || inst_.n_arb == 0) return true;
    for (const auto& [z, wz] : inst_.wcap) {
      std::vector<int> res_in_z;
      int64_t rho0_z = 0;
      for (const auto& [r, ar] : inst_.arb) {
        if (ar.wip_buf == z) {
          res_in_z.push_back(r);
          rho0_z += ar.init;
        }
      }
      if (res_in_z.empty()) continue;
      int64_t sum_cw = 0;
      for (const auto& j : inst_.jobs) {
        for (int r : res_in_z) {
          auto it = j.req.find(r);
          if (it != j.req.end()) sum_cw += it->second;
        }
      }
      if (wz - rho0_z + sum_cw < 0) {
        infeasible_ = true;
        return false;
      }
    }
    return true;
  }

  void encode_ordering() {
    for (const auto& o : inst_.ops) {
      int i = o.op_id;
      int es = w_.ES[i], ls = w_.LS[i];
      int ef = w_.EF[i], lf = w_.LF[i];

      add_clause({x_var(i, ls)});
      for (int t = es; t < ls; ++t) add_clause({-x_var(i, t), x_var(i, t + 1)});
      add_clause({-s_var(i, es), x_var(i, es)});
      add_clause({s_var(i, es), -x_var(i, es)});
      for (int t = es + 1; t <= ls; ++t) {
        int st = s_var(i, t), xt = x_var(i, t), xp = x_var(i, t - 1);
        add_clause({-st, -xp});
        add_clause({-st, xt});
        add_clause({st, xp, -xt});
      }

      add_clause({xf_var(i, lf)});
      for (int t = ef; t < lf; ++t) add_clause({-xf_var(i, t), xf_var(i, t + 1)});
      add_clause({-f_var(i, ef), xf_var(i, ef)});
      add_clause({f_var(i, ef), -xf_var(i, ef)});
      for (int t = ef + 1; t <= lf; ++t) {
        int ft = f_var(i, t), xft = xf_var(i, t), xfp = xf_var(i, t - 1);
        add_clause({-ft, -xfp});
        add_clause({-ft, xft});
        add_clause({ft, xfp, -xft});
      }
    }
  }

  void encode_mode_selection() {
    for (const auto& o : inst_.ops) {
      std::vector<int> lits;
      lits.reserve(o.modes.size());
      for (const auto& md : o.modes) lits.push_back(m_var(o.op_id, md.machine));
      encode_exactly_one_ladder(lits);
    }
  }

  void encode_start_finish_link() {
    for (const auto& o : inst_.ops) {
      int i = o.op_id;
      int es = w_.ES[i], ls = w_.LS[i];
      int ef = w_.EF[i], lf = w_.LF[i];
      for (const auto& md : o.modes) {
        int mk = m_var(i, md.machine);
        int pt = md.pt;
        if (es + pt > lf) {
          add_clause({-mk});
          continue;
        }
        int t_lo = std::min(es, ef - pt);
        int t_hi = std::max(ls, lf - pt);
        for (int t = t_lo; t <= t_hi; ++t) {
          int xt = x_lit(i, t);
          int xft = xf_lit(i, t + pt);
          add_clause({-mk, neg(xft), xt});
          add_clause({-mk, neg(xt), xft});
        }
      }
    }
  }

  void encode_precedence() {
    for (auto [i, j] : inst_.edges) {
      int lo = std::max(w_.ES[j], w_.EF[i] - 1);
      int hi = std::min(w_.LS[j], w_.LF[i]);
      for (int t = lo; t <= hi; ++t) {
        add_clause({neg(x_lit(j, t)), xf_lit(i, t)});
      }
    }
  }

  void encode_transitive_closure() {
    for (const auto& j : inst_.jobs) {
      const auto& ops = j.ops;
      int L = static_cast<int>(ops.size());
      if (L < 3) continue;
      std::vector<int> pref(L + 1, 0);
      for (int idx = 0; idx < L; ++idx) pref[idx + 1] = pref[idx] + inst_.ops[ops[idx]].p_min;
      for (int a = 0; a < L; ++a) {
        int ia = ops[a];
        for (int b = a + 2; b < L; ++b) {
          int ib = ops[b];
          int gap_s = pref[b] - pref[a];
          int gap_f = pref[b] - pref[a + 1];
          for (int t = w_.ES[ia]; t <= w_.LS[ia]; ++t) {
            int tb = t + gap_s - 1;
            if (w_.ES[ib] <= tb && tb <= w_.LS[ib]) {
              add_clause({-s_var(ia, t), -x_var(ib, tb)});
            }
          }
          for (int t = w_.EF[ia]; t <= w_.LF[ia]; ++t) {
            int tb = t + gap_f - 1;
            if (w_.ES[ib] <= tb && tb <= w_.LS[ib]) {
              add_clause({-f_var(ia, t), -x_var(ib, tb)});
            }
          }
        }
      }
    }
  }

  void encode_active_state() {
    for (const auto& o : inst_.ops) {
      int i = o.op_id;
      for (int t = w_.ES[i]; t < w_.LF[i]; ++t) {
        int eit = e_var(i, t);
        add_clause({neg(x_lit(i, t)), xf_lit(i, t), eit});
        for (const auto& md : o.modes) {
          add_clause({-m_var(i, md.machine), -eit, a_var(i, md.machine, t)});
        }
      }
    }
  }

  void encode_machine_no_overlap() {
    for (int k : inst_.machines) {
      const auto& ok = inst_.mach_ops.at(k);
      if (ok.size() < 2) continue;
      int ema = H_, lma = 0;
      for (int i : ok) {
        ema = std::min(ema, w_.ES[i]);
        lma = std::max(lma, w_.LF[i]);
      }
      std::vector<int> lits;
      for (int t = ema; t < lma; ++t) {
        lits.clear();
        for (int i : ok) {
          if (w_.ES[i] <= t && t < w_.LF[i]) lits.push_back(a_var(i, k, t));
        }
        if (lits.size() >= 2) encode_amo_ladder(lits);
      }
    }
  }

  bool encode_tools() {
    for (int r : active_tools(inst_, rules_)) {
      int cap = inst_.tcap.at(r);
      std::vector<int> grp;
      int t_lo = H_, t_hi = 0;
      for (const auto& o : inst_.ops) {
        if (o.tool == r) {
          grp.push_back(o.op_id);
          t_lo = std::min(t_lo, w_.ES[o.op_id]);
          t_hi = std::max(t_hi, w_.LF[o.op_id]);
        }
      }
      std::vector<int> lits;
      for (int t = t_lo; t < t_hi; ++t) {
        lits.clear();
        for (int i : grp) {
          if (w_.ES[i] <= t && t < w_.LF[i]) lits.push_back(e_var(i, t));
        }
        if (static_cast<int>(lits.size()) > cap) {
          encode_atmost_seqcounter(lits, cap);
        }
      }
    }
    return !infeasible_;
  }

  bool encode_utilities() {
    for (int r : active_utilities(inst_, rules_)) {
      int64_t cap = inst_.ucap.at(r);
      std::vector<std::pair<int64_t, int>> terms;
      for (int t = 0; t < H_; ++t) {
        terms.clear();
        int64_t sum_w = 0;
        for (int k : inst_.machines) {
          for (int i : inst_.mach_ops.at(k)) {
            if (w_.ES[i] <= t && t < w_.LF[i]) {
              for (const auto& md : inst_.ops[i].modes) {
                if (md.machine == k) {
                  auto it = md.utils.find(r);
                  if (it != md.utils.end() && it->second > 0) {
                    terms.emplace_back(it->second, a_var(i, k, t));
                    sum_w += it->second;
                  }
                  break;
                }
              }
            }
          }
        }
        if (!terms.empty() && sum_w > cap) {
          if (!encode_pb_leq_bdd(terms, cap)) {
            infeasible_ = true;
            return false;
          }
        }
      }
    }
    return true;
  }

  void encode_machine_buffers() {
    if (!rules_.machine_buffers) return;

    std::unordered_map<std::pair<int, int>, std::vector<int>, PairHash> mach_buf_at;
    for (auto [i, j] : inst_.edges) {
      for (const auto& md : inst_.ops[i].modes) {
        int eb = w_.EF[i] + (md.pt - inst_.ops[i].p_min);
        int lb = w_.LS[j];
        if (eb < lb) {
          int mk = m_var(i, md.machine);
          for (int t = eb; t < lb; ++t) {
            int bv = b_var(i, md.machine, t);
            int xfi = xf_lit(i, t);
            int xj = x_lit(j, t);
            add_clause({-mk, neg(xfi), xj, bv});
            add_clause({neg(xj), -bv});
            mach_buf_at[{md.machine, t}].push_back(bv);
          }
        }
      }
    }

    for (int k : inst_.machines) {
      int yk = inst_.mbuf[k - 1];
      const auto& ok = inst_.mach_ops.at(k);
      if (ok.empty()) continue;
      int ema = H_, lma = 0;
      for (int i : ok) {
        ema = std::min(ema, w_.ES[i]);
        lma = std::max(lma, w_.LF[i]);
      }
      std::vector<int> act_lits;
      for (int t = ema; t < lma; ++t) {
        auto it = mach_buf_at.find({k, t});
        if (it == mach_buf_at.end() || static_cast<int>(it->second.size()) <= yk) continue;
        act_lits.clear();
        for (int i : ok) {
          if (w_.ES[i] <= t && t < w_.LF[i]) act_lits.push_back(a_var(i, k, t));
        }
        if (act_lits.empty()) continue;
        int busy_kt = busy_var(k, t);
        for (int ait : act_lits) add_clause({-ait, busy_kt});
        if (yk == 0) {
          for (int bv : it->second) add_clause({-busy_kt, -bv});
        } else {
          auto out = build_totalizer(it->second, yk + 1);
          if (static_cast<int>(out.size()) >= yk + 1) {
            add_clause({-busy_kt, -out[yk]});
          }
        }
      }
    }
  }

  bool encode_non_renewable_and_wip() {
    if (!rules_.resources || inst_.n_arb == 0) return true;

    // 1) Stock >= 0
    for (const auto& [r, ar] : inst_.arb) {
      std::vector<std::pair<int, int64_t>> cons, prods;
      int64_t sum_p = 0;
      for (const auto& j : inst_.jobs) {
        auto ic = j.req.find(r);
        if (ic != j.req.end() && ic->second > 0) cons.emplace_back(j.first_op(), ic->second);
        auto ip = j.prod.find(r);
        if (ip != j.prod.end() && ip->second > 0) {
          prods.emplace_back(j.last_op(), ip->second);
          sum_p += ip->second;
        }
      }
      if (cons.empty() && prods.empty()) continue;
      int64_t base_rhs = ar.init + sum_p;
      std::vector<std::pair<int64_t, int>> terms;
      for (int t = 0; t <= H_; ++t) {
        int64_t rhs = base_rhs;
        terms.clear();
        for (auto [first_op, C] : cons) {
          int lit = x_lit(first_op, t);
          if (lit == kTrue) rhs -= C;
          else if (lit != kFalse) terms.emplace_back(C, lit);
        }
        for (auto [last_op, P] : prods) {
          int lit = neg(xf_lit(last_op, t));
          if (lit == kTrue) rhs -= P;
          else if (lit != kFalse) terms.emplace_back(P, lit);
        }
        if (!encode_pb_leq_bdd(terms, rhs)) {
          infeasible_ = true;
          return false;
        }
      }
    }

    // 2) WIP buffer <= W_z
    for (const auto& [z, wz] : inst_.wcap) {
      std::vector<int> res_in_z;
      int64_t rho0_z = 0;
      for (const auto& [r, ar] : inst_.arb) {
        if (ar.wip_buf == z) {
          res_in_z.push_back(r);
          rho0_z += ar.init;
        }
      }
      if (res_in_z.empty()) continue;

      std::vector<std::pair<int, int64_t>> cons, prods;
      int64_t sum_cw = 0;
      for (const auto& j : inst_.jobs) {
        int64_t cw = 0, pw = 0;
        for (int r : res_in_z) {
          auto ic = j.req.find(r);
          if (ic != j.req.end()) cw += ic->second;
          auto ip = j.prod.find(r);
          if (ip != j.prod.end()) pw += ip->second;
        }
        if (cw > 0) {
          cons.emplace_back(j.first_op(), cw);
          sum_cw += cw;
        }
        if (pw > 0) prods.emplace_back(j.last_op(), pw);
      }
      if (cons.empty() && prods.empty()) continue;

      int64_t base_rhs = wz - rho0_z + sum_cw;
      std::vector<std::pair<int64_t, int>> terms;
      for (int t = 0; t <= H_; ++t) {
        int64_t rhs = base_rhs;
        terms.clear();
        for (auto [last_op, pw] : prods) {
          int lit = xf_lit(last_op, t);
          if (lit == kTrue) rhs -= pw;
          else if (lit != kFalse) terms.emplace_back(pw, lit);
        }
        for (auto [first_op, cw] : cons) {
          int lit = neg(x_lit(first_op, t));
          if (lit == kTrue) rhs -= cw;
          else if (lit != kFalse) terms.emplace_back(cw, lit);
        }
        if (!encode_pb_leq_bdd(terms, rhs)) {
          infeasible_ = true;
          return false;
        }
      }
    }
    return true;
  }

  const Instance& inst_;
  const TimeWindow& w_;
  int H_;
  const Rules& rules_;
  CaDiCaL::Solver& solver_;

  int top_var_ = 0;
  int64_t n_clauses_ = 0;
  bool infeasible_ = false;

  std::unordered_map<std::pair<int, int>, int, PairHash> m_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> s_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> x_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> f_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> xf_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> e_vars_;
  std::unordered_map<std::tuple<int, int, int>, int, TripleHash> a_vars_;
  std::unordered_map<std::tuple<int, int, int>, int, TripleHash> b_vars_;
  std::unordered_map<std::pair<int, int>, int, PairHash> busy_vars_;
};

} // namespace rcfjssp
