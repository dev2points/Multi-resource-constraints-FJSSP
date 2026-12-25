#pragma once
// Vùng tìm kiếm kiểu ALNS (Kasapidis et al. 2025, mục 4.1): cấm máy và ép thứ tự,
// thay vì cửa sổ thời gian hẹp. Dùng chung cho main_exp.cpp và replay.cpp.
#include <algorithm>
#include <bitset>
#include <map>
#include <mutex>
#include <optional>
#include <random>
#include <set>
#include <sstream>
#include <vector>
#include "instance.hpp"
#include "lns.hpp"
#include "sat_encoder.hpp"

namespace rcfjssp {

struct Region {
  std::vector<std::array<int, 2>> forbid;   // (op, máy) bị cấm
  std::vector<std::array<int, 2>> prec;     // end(i) <= start(j)
  std::vector<std::array<int, 3>> mprec;    // như trên, chỉ khi cả hai nằm trên máy k

  void write(std::ostream& o) const {
    o << " " << forbid.size(); for (auto& a : forbid) o << " " << a[0] << " " << a[1];
    o << " " << prec.size(); for (auto& a : prec) o << " " << a[0] << " " << a[1];
    o << " " << mprec.size(); for (auto& a : mprec) o << " " << a[0] << " " << a[1] << " " << a[2];
  }
  void read(std::istream& in) {
    size_t n = 0;
    if (!(in >> n)) return;
    forbid.resize(n); for (auto& a : forbid) in >> a[0] >> a[1];
    in >> n; prec.resize(n); for (auto& a : prec) in >> a[0] >> a[1];
    in >> n; mprec.resize(n); for (auto& a : mprec) in >> a[0] >> a[1] >> a[2];
  }
  bool contains(const std::vector<ScheduleEntry>& s) const {
    for (auto& a : forbid) if (s[a[0]].machine == a[1]) return false;
    for (auto& a : prec) if (s[a[0]].end > s[a[1]].start) return false;
    for (auto& a : mprec)
      if (s[a[0]].machine == a[2] && s[a[1]].machine == a[2] && s[a[0]].end > s[a[1]].start) return false;
    return true;
  }
  // Bài toán đã bỏ các mode bị cấm; nullopt nếu có operation hết máy.
  std::optional<Instance> restrict(const Instance& inst) const {
    Instance r = inst;
    std::set<std::array<int, 2>> bad(forbid.begin(), forbid.end());
    r.mach_ops.clear();
    for (int k : r.machines) r.mach_ops[k];
    for (auto& o : r.ops) {
      std::vector<Mode> keep;
      for (auto& m : o.modes) if (!bad.count({o.op_id, m.machine})) keep.push_back(m);
      if (keep.empty()) return std::nullopt;
      o.modes = std::move(keep);
      o.p_min = o.modes[0].pt;
      for (auto& m : o.modes) { o.p_min = std::min(o.p_min, m.pt); r.mach_ops[m.machine].push_back(o.op_id); }
    }
    return r;
  }
  // Cửa sổ của horizon H, lan truyền thêm qua `prec` tới điểm bất động.
  std::optional<TimeWindow> windows(const Instance& r, int H, const Rules& rules) const {
    auto w = preprocess_windows(r, H, rules);
    while (w) {
      bool changed = false;
      for (auto& a : prec) {
        const int i = a[0], j = a[1];
        if (w->ES[j] < w->EF[i]) { w->ES[j] = w->EF[i]; changed = true; }
        if (w->LF[i] > w->LS[j]) { w->LF[i] = w->LS[j]; changed = true; }
        if (w->ES[j] > w->LS[j] || w->EF[i] > w->LF[i]) return std::nullopt;
      }
      if (!changed) break;
      w = propagate_windows(r, *w, rules);
    }
    return w;
  }
  void encode(SATEncoder& e) const {
    for (auto& a : prec) e.exp_precedence(a[0], a[1], 0);
    for (auto& a : mprec) e.exp_precedence(a[0], a[1], a[2]);
  }
};

// Trạng thái ALNS dùng chung giữa các luồng, tham số theo mục 5 của paper.
class AlnsState {
 public:
  static constexpr int kOps = 7;
  static const char* name(int p) {
    static const char* const n[] = {"TimeWindow", "Block", "MachineRemoval", "MAO-I", "MAO-II", "MAO-III", "ORO"};
    return n[p];
  }
  double rho = 0.2, theta = 10.0;
  struct Stat { int tried = 0, improved = 0, unsat = 0, timeout = 0; } stat[kOps];

  explicit AlnsState(const Instance& inst) : inst_(inst) { std::fill(score_, score_ + kOps, 100); std::fill(step_, step_ + kOps, 8); }

  void add_elite(const Solution& s) {
    std::lock_guard<std::mutex> lk(mu_);
    elite_.push_back(s);
    if (elite_.size() > 200)
      elite_.erase(std::max_element(elite_.begin(), elite_.end(), [](auto& a, auto& b) { return a.cmax < b.cmax; }));
  }
  struct Task { int op; int step; double theta; Region region; };

  Task next(const Solution& s, std::mt19937& rng) {
    std::lock_guard<std::mutex> lk(mu_);
    Task t;
    t.op = std::discrete_distribution<int>(score_, score_ + kOps)(rng);
    t.step = step_[t.op];
    t.theta = theta;
    static const double xs[3][5] = {{.01, .025, .05, .075, .1}, {.05, .075, .1, .125, .15}, {.1, .125, .15, .175, .2}};
    const double f = inst_.flexibility, xi = xs[f < 2 ? 0 : f < 3 ? 1 : 2][rng() % 5];
    switch (t.op) {
      case 0: time_window(t.region, s, rng); break;
      case 1: block(t.region, s, rng); break;
      case 2: machine_removal(t.region, s, rng); break;
      case 6: oro(t.region, xi, rng); break;
      default: mao(t.region, t.op != 4, t.op != 3, xi, rng);
    }
    return t;
  }
  // Vùng của một trong ba toán tử khoá cứng (op 0..2) với độ phá huỷ cho trước.
  Region hard_fix(int op, const Solution& s, double destroy, std::mt19937& rng) {
    rho = destroy;
    Region r;
    if (op == 0) time_window(r, s, rng); else if (op == 1) block(r, s, rng); else machine_removal(r, s, rng);
    return r;
  }
  // result: 1 = giải trọn vùng ("Optimal"), 0 = hết giờ.
  void finish(const Task& t, bool improved, bool optimal, bool first_ok) {
    std::lock_guard<std::mutex> lk(mu_);
    auto& st = stat[t.op];
    ++st.tried; st.improved += improved; st.unsat += optimal && !improved; st.timeout += !optimal && !improved;
    score_[t.op] = std::max(1, score_[t.op] + (improved ? 1 : -1));
    step_[t.op] = first_ok ? std::min(2 * t.step, 32) : std::max(1, t.step / 2);
    theta = std::max(1.0, theta + (optimal ? 1.0 : -1.0));
    gopt_ += optimal;
    if (++gcnt_ == 20) {
      rho = std::clamp(rho + (2.0 * gopt_ - 20) / 20 * 0.1, 0.05, 0.95);
      gopt_ = gcnt_ = 0;
    }
  }

 private:
  void keep(Region& r, const Solution& s, const std::vector<char>& destroyed) const {   // Eq. 17-19
    std::map<int, std::vector<int>> seq;
    for (auto& o : inst_.ops) {
      if (destroyed[o.op_id]) continue;
      fix(r, o.op_id, s.sched[o.op_id].machine);
      seq[s.sched[o.op_id].machine].push_back(o.op_id);
    }
    for (auto& [k, v] : seq) {
      std::sort(v.begin(), v.end(), [&](int a, int b) { return s.sched[a].start < s.sched[b].start; });
      for (size_t q = 0; q + 1 < v.size(); ++q)
        if (inst_.ops[v[q]].succ != v[q + 1]) r.prec.push_back({v[q], v[q + 1]});
    }
  }
  void fix(Region& r, int i, int k) const {
    for (auto& m : inst_.ops[i].modes) if (m.machine != k) r.forbid.push_back({i, m.machine});
  }
  int n() const { return static_cast<int>(inst_.ops.size()); }

  void time_window(Region& r, const Solution& s, std::mt19937& g) const {
    const int len = std::max(1L, std::lround(rho * s.cmax));
    const int a = std::uniform_int_distribution<int>(0, std::max(0, s.cmax - len))(g);
    std::vector<char> d(n());
    for (int i = 0; i < n(); ++i) d[i] = s.sched[i].start <= a + len && s.sched[i].end >= a;
    keep(r, s, d);
  }
  void block(Region& r, const Solution& s, std::mt19937& g) const {
    const int target = std::max(1L, std::lround(rho * n()));
    std::vector<char> d(n());
    std::vector<int> q{static_cast<int>(g() % n())};
    d[q[0]] = 1;
    for (size_t h = 0; h < q.size() && (int)q.size() < target; ++h) {
      std::vector<int> v;
      for (int i = 0; i < n(); ++i)
        if (!d[i] && s.sched[i].start <= s.sched[q[h]].end && s.sched[i].end >= s.sched[q[h]].start) v.push_back(i);
      std::shuffle(v.begin(), v.end(), g);
      for (int i : v) { if ((int)q.size() >= target) break; d[i] = 1; q.push_back(i); }
    }
    keep(r, s, d);
  }
  void machine_removal(Region& r, const Solution& s, std::mt19937& g) const {
    auto ks = inst_.machines;
    std::shuffle(ks.begin(), ks.end(), g);
    ks.resize(std::clamp<long>(std::lround(rho * inst_.n_mach), 1, inst_.n_mach));
    std::vector<char> d(n());
    for (int i = 0; i < n(); ++i) d[i] = std::count(ks.begin(), ks.end(), s.sched[i].machine) > 0;
    keep(r, s, d);
  }
  std::vector<const Solution*> sample(std::mt19937& g) const {   // lambda * N_E = 100
    std::vector<const Solution*> v;
    for (auto& e : elite_) v.push_back(&e);
    std::shuffle(v.begin(), v.end(), g);
    if (v.size() > 100) v.resize(100);
    return v;
  }
  void mao(Region& r, bool forbid_rare, bool fix_common, double xi, std::mt19937& g) const {   // Eq. 21-26
    const auto el = sample(g);
    std::vector<int> ops(n());
    std::iota(ops.begin(), ops.end(), 0);
    std::shuffle(ops.begin(), ops.end(), g);
    ops.resize(std::clamp<long>(std::lround(rho * n()), 1, n()));
    for (int i : ops) {
      int best = 0; double bf = -1;
      std::vector<int> rare;
      for (auto& m : inst_.ops[i].modes) {
        double f = 0;
        for (auto* e : el) f += e->sched[i].machine == m.machine;
        f /= el.size();
        if (f <= xi) rare.push_back(m.machine);
        if (f >= 1 - xi && f > bf) { bf = f; best = m.machine; }
      }
      if (fix_common && best) fix(r, i, best);
      else if (forbid_rare) for (int k : rare) r.forbid.push_back({i, k});
    }
  }
  void oro(Region& r, double xi, std::mt19937& g) const {   // Eq. 27-30
    const auto el = sample(g);
    std::map<std::array<int, 3>, int> cnt;
    for (auto* e : el)
      for (int k : inst_.machines) {
        std::vector<int> v;
        for (int i = 0; i < n(); ++i) if (e->sched[i].machine == k) v.push_back(i);
        std::sort(v.begin(), v.end(), [&](int a, int b) { return e->sched[a].start < e->sched[b].start; });
        for (size_t a = 0; a < v.size(); ++a) for (size_t b = a + 1; b < v.size(); ++b) ++cnt[{k, v[a], v[b]}];
      }
    std::vector<std::pair<int, std::array<int, 3>>> edges;
    for (auto& [key, c] : cnt) if (c >= (1 - xi) * el.size()) edges.push_back({-c, key});
    std::stable_sort(edges.begin(), edges.end(), [](auto& a, auto& b) { return a.first < b.first; });
    // Khử chu trình: thêm cạnh theo tần suất giảm dần, bỏ cạnh tạo chu trình.
    std::map<int, std::vector<std::bitset<512>>> reach;
    for (auto& [c, key] : edges) {
      auto& R = reach[key[0]];
      if (R.empty()) R.resize(n());
      const int a = key[1], b = key[2];
      if (R[b][a]) continue;
      if (!R[a][b]) {
        auto add = R[b]; add.set(b);
        for (int i = 0; i < n(); ++i) if (i == a || R[i][a]) R[i] |= add;
      }
      if (inst_.ops[a].job_id != inst_.ops[b].job_id) r.mprec.push_back({a, b, key[0]});
    }
  }

  const Instance& inst_;
  std::mutex mu_;
  std::vector<Solution> elite_;
  int score_[kOps], step_[kOps];
  int gopt_ = 0, gcnt_ = 0;
};

} // namespace rcfjssp
