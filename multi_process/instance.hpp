#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <limits>
#include <map>
#include <numeric>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace rcfjssp {

struct Rules {
  bool tools = true;
  bool utilities = true;
  bool machine_buffers = true;
  bool resources = true;
};

struct Mode {
  int machine = 0;                 // 1..n_mach
  int pt = 0;                      // processing time
  std::map<int, int64_t> utils;    // util_id -> consumption
};

struct OpData {
  int op_id = 0;
  int job_id = 0;
  int pos = 0;
  int tool = 0;                    // 0 means no tool
  std::vector<Mode> modes;
  int p_min = 0;
  int pred = -1;
  int succ = -1;
};

struct JobData {
  int job_id = 0;
  std::map<int, int64_t> req;
  std::map<int, int64_t> prod;
  std::vector<int> ops;

  int first_op() const { return ops.front(); }
  int last_op() const { return ops.back(); }
};

struct ArbRes {
  int wip_buf = 0;
  int64_t init = 0;
  int64_t max_cap = 0;
};

struct ScheduleEntry {
  int machine = 0;
  int start = 0;
  int end = 0;
};

struct Instance {
  int n_jobs = 0;
  int n_mach = 0;
  double flexibility = 0.0;
  int n_util = 0;
  int n_tool = 0;
  int n_wip = 0;
  int n_arb = 0;

  std::vector<int> mbuf;                        // 0-indexed: mbuf[k - 1]
  std::map<int, int64_t> ucap;                  // util_id -> cap
  std::map<int, int> tcap;                      // tool_id -> cap
  std::map<int, int64_t> wcap;                  // wip_id -> cap
  std::map<int, ArbRes> arb;                    // res_id -> ArbRes

  std::vector<JobData> jobs;
  std::vector<OpData> ops;
  std::vector<int> machines;                    // 1..n_mach
  std::map<int, std::vector<int>> mach_ops;     // machine_id -> op_ids
  std::vector<std::pair<int, int>> edges;       // (pred, succ)
};

inline int detect_scale(const std::vector<double>& vals) {
  int scale = 1;
  for (double v : vals) {
    while (std::fabs(v * scale - std::llround(v * scale)) > 1e-7 &&
           scale < 1000000) {
      scale *= 10;
    }
  }
  return scale;
}

inline int64_t to_scaled_int(double v, int scale) {
  return static_cast<int64_t>(std::llround(v * scale));
}

inline Instance parse_fjs(const std::string& path) {
  std::ifstream in(path);
  if (!in) {
    throw std::runtime_error("Cannot open instance file: " + path);
  }
  std::vector<std::string> toks;
  std::string tok;
  while (in >> tok) toks.push_back(std::move(tok));
  size_t p = 0;
  auto nxt = [&]() -> double {
    if (p >= toks.size()) {
      throw std::runtime_error("Unexpected EOF while parsing: " + path);
    }
    return std::stod(toks[p++]);
  };

  Instance inst;
  inst.n_jobs = static_cast<int>(nxt());
  inst.n_mach = static_cast<int>(nxt());
  inst.flexibility = nxt();
  inst.n_util = static_cast<int>(nxt());
  inst.n_tool = static_cast<int>(nxt());
  inst.n_wip = static_cast<int>(nxt());
  inst.n_arb = static_cast<int>(nxt());
  (void)nxt(); // seed1
  (void)nxt(); // seed2

  inst.mbuf.resize(inst.n_mach);
  for (int k = 0; k < inst.n_mach; ++k) {
    inst.mbuf[k] = static_cast<int>(nxt());
  }

  std::map<int, double> raw_ucap;
  std::vector<double> util_vals, res_vals;
  for (int i = 0; i < inst.n_util; ++i) {
    int uid = static_cast<int>(nxt());
    double v = nxt();
    raw_ucap[uid] = v;
    util_vals.push_back(v);
  }

  for (int i = 0; i < inst.n_tool; ++i) {
    int tid = static_cast<int>(nxt());
    inst.tcap[tid] = static_cast<int>(nxt());
  }

  std::map<int, double> raw_wcap;
  for (int i = 0; i < inst.n_wip; ++i) {
    int wid = static_cast<int>(nxt());
    double v = nxt();
    raw_wcap[wid] = v;
    res_vals.push_back(v);
  }

  struct RawArb { int buf; double init; double max_cap; };
  std::map<int, RawArb> raw_arb;
  for (int i = 0; i < inst.n_arb; ++i) {
    int rid = static_cast<int>(nxt());
    int bid = static_cast<int>(nxt());
    double init = nxt();
    double mc = nxt();
    raw_arb[rid] = {bid, init, mc};
    res_vals.push_back(init);
    res_vals.push_back(mc);
  }

  struct RawMode { int mid; int pt; std::map<int, double> us; };
  struct RawOp { int tool; std::vector<RawMode> modes; };
  struct RawJob {
    std::map<int, double> req;
    std::map<int, double> prod;
    std::vector<RawOp> ops;
  };

  std::vector<RawJob> raw_jobs;
  raw_jobs.reserve(inst.n_jobs);
  for (int jx = 0; jx < inst.n_jobs; ++jx) {
    RawJob rj;
    int n_req = static_cast<int>(nxt());
    for (int i = 0; i < n_req; ++i) {
      int r = static_cast<int>(nxt());
      double v = nxt();
      rj.req[r] = v;
      res_vals.push_back(v);
    }
    int n_prod = static_cast<int>(nxt());
    for (int i = 0; i < n_prod; ++i) {
      int r = static_cast<int>(nxt());
      double v = nxt();
      rj.prod[r] = v;
      res_vals.push_back(v);
    }
    int n_ops = static_cast<int>(nxt());
    for (int ox = 0; ox < n_ops; ++ox) {
      RawOp ro;
      int t = static_cast<int>(nxt());
      ro.tool = (t <= 0) ? 0 : t;
      int nm = static_cast<int>(nxt());
      for (int m = 0; m < nm; ++m) {
        RawMode rm;
        rm.mid = static_cast<int>(nxt());
        rm.pt = static_cast<int>(nxt());
        for (int q = 0; q < inst.n_util; ++q) {
          int uid = static_cast<int>(nxt());
          double uv = nxt();
          rm.us[uid] = uv;
          util_vals.push_back(uv);
        }
        ro.modes.push_back(std::move(rm));
      }
      rj.ops.push_back(std::move(ro));
    }
    raw_jobs.push_back(std::move(rj));
  }

  int u_scale = detect_scale(util_vals);
  int r_scale = detect_scale(res_vals);

  for (auto& [uid, v] : raw_ucap) inst.ucap[uid] = to_scaled_int(v, u_scale);
  for (auto& [wid, v] : raw_wcap) inst.wcap[wid] = to_scaled_int(v, r_scale);
  for (auto& [rid, ra] : raw_arb) {
    inst.arb[rid] = {ra.buf, to_scaled_int(ra.init, r_scale),
                     to_scaled_int(ra.max_cap, r_scale)};
  }

  for (int k = 1; k <= inst.n_mach; ++k) {
    inst.machines.push_back(k);
    inst.mach_ops[k] = {};
  }

  for (int jx = 0; jx < inst.n_jobs; ++jx) {
    const auto& rj = raw_jobs[jx];
    JobData jd;
    jd.job_id = jx;
    for (auto& [r, v] : rj.req) jd.req[r] = to_scaled_int(v, r_scale);
    for (auto& [r, v] : rj.prod) jd.prod[r] = to_scaled_int(v, r_scale);

    for (size_t ox = 0; ox < rj.ops.size(); ++ox) {
      const auto& ro = rj.ops[ox];
      OpData od;
      od.op_id = static_cast<int>(inst.ops.size());
      od.job_id = jx;
      od.pos = static_cast<int>(ox);
      od.tool = ro.tool;
      od.p_min = std::numeric_limits<int>::max();
      for (const auto& rm : ro.modes) {
        Mode md;
        md.machine = rm.mid;
        md.pt = rm.pt;
        for (auto& [uid, uv] : rm.us) md.utils[uid] = to_scaled_int(uv, u_scale);
        od.p_min = std::min(od.p_min, md.pt);
        inst.mach_ops[md.machine].push_back(od.op_id);
        od.modes.push_back(std::move(md));
      }
      jd.ops.push_back(od.op_id);
      inst.ops.push_back(std::move(od));
    }

    for (size_t a = 0; a + 1 < jd.ops.size(); ++a) {
      int u = jd.ops[a], v = jd.ops[a + 1];
      inst.ops[u].succ = v;
      inst.ops[v].pred = u;
      inst.edges.emplace_back(u, v);
    }
    inst.jobs.push_back(std::move(jd));
  }

  return inst;
}

// ============================================================================
// Mục 2.1: Lọc Tools / Utilities & chuẩn hoá GCD
// ============================================================================

inline std::vector<int> active_tools(const Instance& inst, const Rules& rules) {
  std::vector<int> keep;
  if (!rules.tools || inst.n_tool == 0) return keep;
  for (const auto& [r, cap] : inst.tcap) {
    int cnt = 0;
    for (const auto& o : inst.ops) if (o.tool == r) ++cnt;
    if (std::min(cnt, inst.n_mach) > cap) keep.push_back(r);
  }
  return keep;
}

inline std::vector<int> active_utilities(const Instance& inst, const Rules& rules) {
  std::vector<int> keep;
  if (!rules.utilities || inst.n_util == 0) return keep;
  for (const auto& [r, cap] : inst.ucap) {
    int64_t worst = 0;
    for (int k : inst.machines) {
      int64_t mx = 0;
      for (int i : inst.mach_ops.at(k)) {
        for (const auto& md : inst.ops[i].modes) {
          if (md.machine == k) {
            auto it = md.utils.find(r);
            if (it != md.utils.end() && it->second > mx) mx = it->second;
            break;
          }
        }
      }
      worst += mx;
    }
    if (worst > cap) keep.push_back(r);
  }
  return keep;
}

inline void gcd_normalize_pb(std::vector<std::pair<int64_t, int>>& terms,
                             int64_t& bound) {
  std::vector<std::pair<int64_t, int>> pos;
  pos.reserve(terms.size());
  for (const auto& t : terms) {
    if (t.first > 0) pos.push_back(t);
  }
  terms.swap(pos);
  if (bound < 0 || terms.empty()) return;
  int64_t g = 0;
  for (const auto& t : terms) {
    g = std::gcd(g, t.first);
    if (g == 1) break;
  }
  if (g > 1) {
    for (auto& t : terms) t.first /= g;
    bound /= g;
  }
}

// ============================================================================
// Mục 2.2-2.4: Time Window & Stock Preprocessing
// ============================================================================

struct TimeWindow {
  int H = 0;
  std::vector<int> ES, LS, EF, LF;

  bool same_as(const TimeWindow& o) const {
    return ES == o.ES && LS == o.LS && EF == o.EF && LF == o.LF;
  }
};

inline TimeWindow init_window(const Instance& inst, int H) {
  size_t n = inst.ops.size();
  TimeWindow w;
  w.H = H;
  w.ES.assign(n, 0);
  w.EF.assign(n, 0);
  w.LS.assign(n, H);
  w.LF.assign(n, H);
  for (const auto& j : inst.jobs) {
    int last = j.last_op();
    w.LF[last] = H;
    w.LS[last] = H - inst.ops[last].p_min;
    for (int i : j.ops) w.EF[i] = w.ES[i] + inst.ops[i].p_min;
  }
  return w;
}

inline std::optional<TimeWindow> oper_preprocess(const Instance& inst,
                                                 const TimeWindow& w) {
  TimeWindow res = w;
  for (const auto& j : inst.jobs) {
    const auto& ops = j.ops;
    // Forward
    for (size_t idx = 0; idx < ops.size(); ++idx) {
      int i = ops[idx];
      int pmin = inst.ops[i].p_min;
      if (idx > 0) {
        int prev = ops[idx - 1];
        if (res.EF[prev] > res.ES[i]) res.ES[i] = res.EF[prev];
      }
      if (res.ES[i] + pmin > res.EF[i]) res.EF[i] = res.ES[i] + pmin;
      if (res.ES[i] > res.LS[i] || res.EF[i] > res.LF[i]) return std::nullopt;
    }
    // Backward
    for (int idx = static_cast<int>(ops.size()) - 1; idx >= 0; --idx) {
      int i = ops[idx];
      int pmin = inst.ops[i].p_min;
      if (idx + 1 < static_cast<int>(ops.size())) {
        int nxt = ops[idx + 1];
        if (res.LS[nxt] < res.LF[i]) res.LF[i] = res.LS[nxt];
      }
      if (res.LF[i] - pmin < res.LS[i]) res.LS[i] = res.LF[i] - pmin;
      if (res.ES[i] > res.LS[i] || res.EF[i] > res.LF[i]) return std::nullopt;
    }
  }
  return res;
}

inline std::optional<TimeWindow> stock_preprocess(const Instance& inst,
                                                  const TimeWindow& w,
                                                  const Rules& rules) {
  if (!rules.resources || inst.n_arb == 0) return w;
  TimeWindow res = w;
  int H = res.H;

  for (const auto& [r, ar] : inst.arb) {
    std::vector<std::pair<int, int64_t>> producers, consumers;
    for (const auto& j : inst.jobs) {
      auto ip = j.prod.find(r);
      if (ip != j.prod.end() && ip->second > 0) producers.emplace_back(j.last_op(), ip->second);
      auto ic = j.req.find(r);
      if (ic != j.req.end() && ic->second > 0) consumers.emplace_back(j.first_op(), ic->second);
    }
    if (consumers.empty()) continue;

    std::vector<int64_t> pmax_diff(H + 2, 0), cmin_diff(H + 2, 0);
    for (auto [last_op, P] : producers) {
      int ef = res.EF[last_op];
      if (ef <= H) pmax_diff[std::max(0, ef)] += P;
    }
    for (auto [first_op, C] : consumers) {
      int ls = res.LS[first_op];
      if (ls <= H) cmin_diff[std::max(0, ls)] += C;
    }

    std::vector<int64_t> pmax(H + 1, 0), cmin(H + 1, 0);
    int64_t rp = 0, rc = 0;
    for (int t = 0; t <= H; ++t) {
      rp += pmax_diff[t];
      rc += cmin_diff[t];
      pmax[t] = rp;
      cmin[t] = rc;
      if (ar.init + rp - rc < 0) return std::nullopt;
    }

    for (auto [i, C] : consumers) {
      int s = res.ES[i], ls = res.LS[i];
      while (s < ls && ar.init + pmax[s] - C - cmin[s] < 0) ++s;
      if (s > res.ES[i]) res.ES[i] = s;
      if (res.ES[i] > res.LS[i]) return std::nullopt;
    }
    for (auto [i, P] : producers) {
      int s = res.EF[i], lf = res.LF[i];
      while (s < lf && ar.init + pmax[s] - P - cmin[s] >= 0) ++s;
      if (s < res.LF[i]) res.LF[i] = s;
      if (res.EF[i] > res.LF[i]) return std::nullopt;
    }
  }
  return res;
}

// Lặp oper_preprocess / stock_preprocess từ cửa sổ `w` tới điểm bất động.
inline std::optional<TimeWindow> propagate_windows(const Instance& inst,
                                                   const TimeWindow& w,
                                                   const Rules& rules) {
  auto cur = oper_preprocess(inst, w);
  if (!cur.has_value()) return std::nullopt;
  while (true) {
    auto tmp = stock_preprocess(inst, *cur, rules);
    if (!tmp.has_value()) return std::nullopt;
    if (cur->same_as(*tmp)) return cur;
    cur = oper_preprocess(inst, *tmp);
    if (!cur.has_value()) return std::nullopt;
  }
}

inline std::optional<TimeWindow> preprocess_windows(const Instance& inst,
                                                    int H,
                                                    const Rules& rules) {
  return propagate_windows(inst, init_window(inst, H), rules);
}

// ============================================================================
// Mục 6.1: LB = max(LB_base, LB_dep)
// ============================================================================

inline int compute_lb(const Instance& inst, const Rules& rules) {
  int max_chain = 0;
  int sum_chain = 0;
  for (const auto& j : inst.jobs) {
    int ch = 0;
    for (int i : j.ops) ch += inst.ops[i].p_min;
    max_chain = std::max(max_chain, ch);
    sum_chain += ch;
  }
  int avg_lb = (sum_chain + inst.n_mach - 1) / inst.n_mach;
  int base_lb = std::max(max_chain, avg_lb);

  if (!rules.resources || inst.n_arb == 0) return base_lb;
  if (preprocess_windows(inst, base_lb, rules).has_value()) return base_lb;

  int lo = base_lb + 1;
  int hi = std::max(lo, sum_chain);
  int step = 16;
  while (!preprocess_windows(inst, hi, rules).has_value()) {
    lo = hi + 1;
    hi += step;
    step *= 2;
    if (hi > sum_chain * 4 + 1000) return base_lb;
  }
  while (lo < hi) {
    int mid = lo + (hi - lo) / 2;
    if (preprocess_windows(inst, mid, rules).has_value()) {
      hi = mid;
    } else {
      lo = mid + 1;
    }
  }
  return lo;
}

// ============================================================================
// Xuất lịch JSON nguyên tử (tương thích checker.py)
// ============================================================================

inline void export_schedule_json(const Instance& inst,
                                 const std::vector<ScheduleEntry>& sched,
                                 const Rules& rules,
                                 const std::string& out_path) {
  std::filesystem::path p(out_path);
  if (p.has_parent_path()) std::filesystem::create_directories(p.parent_path());
  std::string tmp_path = out_path + ".tmp";
  {
    std::ofstream out(tmp_path);
    out << "{\n  \"rules\": {\n"
        << "    \"tools\": " << (rules.tools ? "true" : "false") << ",\n"
        << "    \"utilities\": " << (rules.utilities ? "true" : "false") << ",\n"
        << "    \"machine_buffers\": " << (rules.machine_buffers ? "true" : "false") << ",\n"
        << "    \"resources\": " << (rules.resources ? "true" : "false") << "\n"
        << "  },\n  \"schedule\": {\n";
    bool first = true;
    for (const auto& j : inst.jobs) {
      for (size_t ox = 0; ox < j.ops.size(); ++ox) {
        int op_id = j.ops[ox];
        const auto& e = sched[op_id];
        if (!first) out << ",\n";
        first = false;
        out << "    \"J" << (j.job_id + 1) << ".O" << (ox + 1) << "\": ["
            << e.machine << ", " << e.start << ", " << e.end << "]";
      }
    }
    out << "\n  }\n}\n";
  }
  std::filesystem::rename(tmp_path, out_path);
}

} // namespace rcfjssp
