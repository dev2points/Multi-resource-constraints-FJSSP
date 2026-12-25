#!/usr/bin/env python3
"""Tạo main_exp.cpp từ multi_process/main.cpp: thêm hai biến môi trường, giữ nguyên
thuật toán.  EXP_CP_CMD: lệnh cp_server.py, dùng thay Kissat cho bài toán con LNS.
EXP_DUMP: file ghi lại mọi bài toán con LNS (định dạng của cp_server.py)."""
import sys
from pathlib import Path
s = (Path(__file__).resolve().parents[2] / "multi_process" / "main.cpp").read_text(encoding="utf-8")

def sub(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)

sub('#include "bound_manager.hpp"', '#include <fstream>\n#include <map>\n#include <memory>\n#include <poll.h>\n#include <sys/wait.h>\n#include <unistd.h>\n#include "bound_manager.hpp"')
sub("int main(int argc, char** argv) {", r'''
struct CpProc {
  int in = -1, out = -1; std::string buf;
  explicit CpProc(const char* cmd) {
    int a[2], b[2];
    if (pipe2(a, O_CLOEXEC) || pipe2(b, O_CLOEXEC)) std::exit(3);
    if (fork() == 0) { dup2(a[0], 0); dup2(b[1], 1); execl("/bin/sh", "sh", "-c", cmd, (char*)0); _exit(127); }
    close(a[0]); close(b[1]); in = a[1]; out = b[0];
  }
  ~CpProc() { close(in); close(out); }
  void send(const std::string& s) {
    for (size_t p = 0; p < s.size();) { ssize_t r = write(in, s.data() + p, s.size() - p); if (r <= 0) { std::cerr << "CP pipe closed\n"; std::exit(3); } p += r; }
  }
  bool poll_line(std::string& line) {   // chờ tối đa 50 ms
    size_t e = buf.find('\n');
    if (e == std::string::npos) {
      pollfd f{out, POLLIN, 0};
      if (poll(&f, 1, 50) > 0) {
        char tmp[65536]; ssize_t r = read(out, tmp, sizeof tmp);
        if (r <= 0) { std::cerr << "CP server died\n"; std::exit(3); }
        buf.append(tmp, r); e = buf.find('\n');
      }
    }
    if (e == std::string::npos) return false;
    line = buf.substr(0, e); buf.erase(0, e + 1); return true;
  }
};

int main(int argc, char** argv) {''')
sub("  auto run_lns = [&](", r'''
  const char* cp_cmd = std::getenv("EXP_CP_CMD");
  const char* dump_path = std::getenv("EXP_DUMP");
  std::mutex dump_mu; std::ofstream dump;
  if (dump_path) dump.open(dump_path);
  std::vector<std::unique_ptr<CpProc>> cps(cfg.threads);
  if (cp_cmd) for (int w = cfg.threads - cfg.lns_threads; w < cfg.threads; ++w) cps[w].reset(new CpProc(cp_cmd));

  auto solve_sub = [&](int wid, const rcfjssp::TimeWindow& win, int seed, double limit,
                       Clock::time_point deadline, const std::vector<rcfjssp::ScheduleEntry>& cur) {
    std::ostringstream rq;
    rq << win.H << " " << limit << " " << seed;
    for (const auto* a : {&win.ES, &win.LS, &win.EF, &win.LF}) for (int x : *a) rq << " " << x;
    for (const auto& e : cur) rq << " " << e.machine << " " << e.start << " " << e.end;
    rq << "\n";
    if (dump_path) { std::lock_guard<std::mutex> lk(dump_mu); dump << rq.str() << std::flush; }
    if (!cp_cmd) return solve_windows(win, seed, deadline);
    Outcome o; std::string line; bool aborted = false;
    cps[wid]->send(rq.str());
    while (!cps[wid]->poll_line(line)) {
      if (!aborted && mgr.should_abort_horizon(win.H)) { cps[wid]->send("A\n"); aborted = true; }
    }
    std::istringstream ss(line); double a, b;
    ss >> o.status >> a >> b >> o.cmax;
    if (o.status == 10) { o.sched.resize(cur.size()); for (auto& e : o.sched) ss >> e.machine >> e.start >> e.end; }
    return o;
  };

  auto run_lns = [&](''')
sub("res = solve_windows(*sub, seed, t0 + std::chrono::duration_cast<Clock::duration>(limit));",
    "res = solve_sub(wid, *sub, seed, limit.count(), t0 + std::chrono::duration_cast<Clock::duration>(limit), search.current().sched);")
sub("#include <algorithm>\n", "#include <fcntl.h>\n#include <algorithm>\n")
sub('#include "lns.hpp"', '#include "lns.hpp"\n#include "region.hpp"')
sub("  std::vector<std::thread> workers;\n", r'''
  // ALNS của paper (EXP_ALNS=1; =2 thì thêm pha cải thiện trên toàn bài toán).
  const char* alns_env = std::getenv("EXP_ALNS");
  const int alns = alns_env ? std::atoi(alns_env) : 0;
  const bool alns_check = std::getenv("EXP_CHECK") != nullptr;
  rcfjssp::AlnsState al(inst);
  std::atomic<int64_t> us_all{0}, us_solver{0};
  auto solve_region = [&](int wid, const rcfjssp::Region& reg, const rcfjssp::Instance& sub, int H,
                          int seed, double limit, const std::vector<rcfjssp::ScheduleEntry>& cur, double& used) {
    Outcome o;
    used = 0;
    auto w = reg.windows(sub, H, cfg.rules);
    if (!w) { o.status = 20; return o; }
    if (dump_path || cp_cmd) {
      std::ostringstream rq;
      rq << w->H << " " << limit << " " << seed;
      for (const auto* a : {&w->ES, &w->LS, &w->EF, &w->LF}) for (int x : *a) rq << " " << x;
      for (const auto& e : cur) rq << " " << e.machine << " " << e.start << " " << e.end;
      reg.write(rq); rq << "\n";
      if (dump_path) { std::lock_guard<std::mutex> lk(dump_mu); dump << rq.str() << std::flush; }
      if (cp_cmd) {
        std::string line; bool aborted = false; double all;
        const auto tq = Clock::now();
        cps[wid]->send(rq.str());
        while (!cps[wid]->poll_line(line))
          if (!aborted && mgr.should_abort_horizon(H)) { cps[wid]->send("A\n"); aborted = true; }
        std::istringstream ss(line);
        ss >> o.status >> all >> used >> o.cmax;
        if (o.status == 10) { o.sched.resize(cur.size()); for (auto& e : o.sched) ss >> e.machine >> e.start >> e.end; }
        if (o.status == 0) used = aborted ? std::min(limit, std::chrono::duration<double>(Clock::now() - tq).count()) : limit;
      }
    }
    if (!cp_cmd) {
      rcfjssp::KissatSolver solver;
      solver.set_seed(seed);
      rcfjssp::SATEncoder enc(sub, *w, cfg.rules, solver);
      if (!enc.build()) { o.status = 20; return o; }
      reg.encode(enc);
      if (enc.exp_infeasible()) { o.status = 20; return o; }
      const auto t0 = Clock::now();
      {
        std::lock_guard<std::mutex> lk(active_mu);
        if (mgr.should_abort_horizon(H)) return o;
        active_solvers.push_back({H, &solver, t0 + std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(limit))});
      }
      o.status = solver.solve();
      {
        std::lock_guard<std::mutex> lk(active_mu);
        active_solvers.erase(std::remove_if(active_solvers.begin(), active_solvers.end(),
                                            [&](const ActiveSolver& e) { return e.solver == &solver; }), active_solvers.end());
      }
      used = std::chrono::duration<double>(Clock::now() - t0).count();
      if (o.status == 10) std::tie(o.cmax, o.sched) = enc.decode();
    }
    if (o.status == 10 && !reg.contains(o.sched)) { std::cerr << "REGION VIOLATED\n"; std::exit(5); }
    return o;
  };
  // Tối thiểu hoá trong một vùng bằng chuỗi câu hỏi "Cmax <= H?", tổng giờ solver <= theta.
  // Trả về 1 = giải trọn vùng, 0 = hết giờ, -1 = lỗi thời vì luồng khác có lịch tốt hơn.
  auto minimise = [&](int wid, const rcfjssp::Region& reg, int step, double theta, int seed,
                      rcfjssp::Solution& cur, const char* tag, bool& improved, bool& first_ok) {
    const auto sub = reg.restrict(inst);
    if (!sub) return 1;
    int lo = mgr.lower_bound() - 1;   // Cmax <= lo là không thể trong vùng
    double left = theta;
    for (int q = 0; ; ++q) {
      if (cur.cmax - 1 <= lo) return 1;
      if (left <= 0.02) return 0;
      const int H = std::max(lo + 1, cur.cmax - step);
      double used = 0;
      Outcome r = solve_region(wid, reg, *sub, H, seed + q, left, cur.sched, used);
      left -= used;
      us_solver += static_cast<int64_t>(used * 1e6);
      if (r.status == 10) {
        if (q == 0) first_ok = true;
        cur.cmax = r.cmax; cur.sched = r.sched;
        save_solution(r.cmax, r.sched);
        std::ostringstream ex; ex << "kind=" << tag << " step=" << step << " dt=" << std::fixed << std::setprecision(1) << used << "s";
        if (mgr.report_lns(H, r.cmax, wid, ex.str())) { improved = true; terminate_obsolete(); }
        al.add_elite(cur);
        step *= 2;
      } else if (r.status == 20) {
        lo = H; step = std::max(1, step / 2);
      } else if (mgr.should_abort_horizon(H)) {
        return -1;
      } else {
        // Hết giờ với bước lớn thì hỏi lại dễ hơn là vô ích: theta đã cạn.
        return 0;
      }
    }
  };
  std::atomic<bool> seeded{false};
  auto run_alns = [&](int wid, rcfjssp::Solution cur, std::mt19937& rng, int seed) {
    if (!seeded.exchange(true)) al.add_elite(cur);
    const auto t0 = Clock::now();
    const auto task = al.next(cur, rng);
    if (alns_check && task.op < 3) {   // vùng phá/sửa phải chứa chính lịch hiện tại
      const auto sub = task.region.restrict(inst);
      double u; const auto r = sub ? solve_region(wid, task.region, *sub, cur.cmax, seed, 60.0, cur.sched, u) : Outcome{};
      if (!task.region.contains(cur.sched) || r.status == 20) { std::cerr << "CHECK FAILED " << task.op << "\n"; std::exit(6); }
    }
    bool improved = false, first_ok = false, d1 = false, d2 = false;
    const int r = minimise(wid, task.region, task.step, task.theta, seed, cur, al.name(task.op), improved, first_ok);
    if (r >= 0 || improved) al.finish(task, improved, r == 1, first_ok);
    if (improved && alns == 2) minimise(wid, rcfjssp::Region{}, 1, task.theta, seed + 500, cur, "Full", d1, d2);
    us_all += std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - t0).count();
  };

  std::vector<std::thread> workers;
''')
sub("            run_lns(wid, search, (cfg.seed + wid + 1 + 1000 * iter) & 0x7fffffff);",
    "            if (alns) run_alns(wid, search.current(), alns_rng, (cfg.seed + wid + 1 + 1000 * iter) & 0x7fffffff);\n"
    "            else run_lns(wid, search, (cfg.seed + wid + 1 + 1000 * iter) & 0x7fffffff);")
sub("      for (int iter = 1; !mgr.is_done()", "      std::mt19937 alns_rng(cfg.seed * 1000003u + wid);\n      for (int iter = 1; !mgr.is_done()")
sub('''  auto snap = mgr.snapshot();
  std::cout << "[RESULT]''', '''  if (alns) {
    std::cout << "[ALNS] rho=" << al.rho << " theta=" << al.theta << " solver_share=" << double(us_solver) / std::max<int64_t>(1, us_all);
    for (int p = 0; p < al.kOps; ++p) std::cout << " | " << al.name(p) << ": " << al.stat[p].tried << " tried, " << al.stat[p].improved
                                                << " improved, " << al.stat[p].unsat << " unsat, " << al.stat[p].timeout << " timeout";
    std::cout << "\\n";
  }
  auto snap = mgr.snapshot();
  std::cout << "[RESULT]''')
# EXP_MIX=1: SAT-LNS chọn thêm ba toán tử khoá cứng của paper (TimeWindow, Block,
# MachineRemoval), dùng chung luật tự chỉnh step/scale với các kiểu vùng có sẵn.
sub("  auto run_lns = [&](int wid, rcfjssp::LnsSearch& search, int seed) {", "  auto run_lns_plain = [&](int wid, rcfjssp::LnsSearch& search, int seed) {")
a = s.index("  auto run_lns_plain = [&]("); b = s.index("  // ALNS của paper (EXP_ALNS=1")
plain = s[a:b]
end = plain.rindex("  };\n") + 5
plain, rest = plain[:end], plain[end:]
mixed = plain.replace("run_lns_plain", "run_lns")
def msub(x, y):
    global mixed
    assert mixed.count(x) == 1, x
    mixed = mixed.replace(x, y)
msub("    auto sub = rcfjssp::restrict_windows(inst, *win, search.current().sched, task.nb, cfg.rules);\n",
     "    const int op = int(task.kind) - int(Kind::kTimeWindow);\n    std::optional<rcfjssp::TimeWindow> sub;\n"
     "    if (op < 0) sub = rcfjssp::restrict_windows(inst, *win, search.current().sched, task.nb, cfg.rules);\n")
msub("    Outcome res;\n    if (sub.has_value()) {", """    Outcome res;
    if (op >= 0) {
      // `sub` để trống: UNSAT trong vùng này không bao giờ được báo thành cận dưới.
      const auto& cur = search.current().sched;
      const auto reg = mix_ops[wid]->hard_fix(op, search.current(), std::clamp(task.size / 100.0, 0.05, 0.95), mix_rng[wid]);
      const auto small = reg.restrict(inst);
      double used = 0;
      if (alns_check) {
        const auto r = small ? solve_region(wid, reg, *small, search.current().cmax, seed, 60.0, cur, used) : Outcome{};
        if (!reg.contains(cur) || r.status == 20) { std::cerr << "CHECK FAILED " << op << "\\n"; std::exit(6); }
        ++mix_checked;
      }
      if (small) res = solve_region(wid, reg, *small, H, seed, task.time_factor * cfg.lns_time, cur, used);
      else res.status = 20;
    } else if (sub.has_value()) {""")
s = s[:a] + s[b:]
sub("  std::vector<std::thread> workers;\n", """  std::vector<std::unique_ptr<rcfjssp::AlnsState>> mix_ops;
  std::vector<std::mt19937> mix_rng;
  std::atomic<int> mix_checked{0};
  for (int w = 0; w < cfg.threads; ++w) {
    mix_ops.emplace_back(new rcfjssp::AlnsState(inst));
    mix_rng.emplace_back(cfg.seed * 7919u + w);
  }
""" + mixed + "\n  std::vector<std::thread> workers;\n")
sub("  if (cfg.lns_threads > 0) {\n    std::cout << \"[LNS]\";", "  if (alns_check) std::cout << \"[CHECK] \" << mix_checked << \" regions ok\\n\";\n  if (cfg.lns_threads > 0) {\n    std::cout << \"[LNS]\";")

out = Path(sys.argv[1]); here = Path(__file__).resolve().parent; mp = here.parents[1] / "multi_process"
for h in ("bound_manager", "instance", "kissat_solver", "lns", "sat_encoder"):
    t = (mp / f"{h}.hpp").read_text(encoding="utf-8")
    if h == "sat_encoder":
        a = " private:\n  class KissatClauseDB"
        assert t.count(a) == 1
        t = t.replace(a, '''  bool exp_infeasible() const { return infeasible_; }
  // end(i) <= start(j); k > 0: chỉ khi cả hai nằm trên máy k. Gọi sau build().
  void exp_precedence(int i, int j, int k) {
    const auto &a = inst_.ops[i], &b = inst_.ops[j];
    auto link = [&](int not_i, int not_j, int p) {
      const int hi = std::min(w_.LS[i] - 1, w_.LS[j] - p);
      for (int t = w_.ES[j] - p; t <= hi; ++t) add_clause({not_i, not_j, neg(x_lit(j, t + p)), x_lit(i, t)});
      // Kể cả khi j bắt đầu muộn nhất vẫn không kịp thì hai mode này loại trừ nhau.
      if (w_.LS[j] - p < w_.ES[i]) add_clause({not_i, not_j});
    };
    for (size_t q = 0; q < a.modes.size(); ++q) {
      if (m_[i][q] == kFalse || (k && a.modes[q].machine != k)) continue;
      if (!k) { link(neg(m_[i][q]), kFalse, a.modes[q].pt); continue; }
      for (size_t r = 0; r < b.modes.size(); ++r)
        if (b.modes[r].machine == k && m_[j][r] != kFalse) link(neg(m_[i][q]), neg(m_[j][r]), a.modes[q].pt);
    }
  }

''' + a)
    if h == "lns":
        for x, y in (
            ("enum Kind { kAll, kJobs, kSpan, kNumKinds };", "enum Kind { kAll, kJobs, kSpan, kTimeWindow, kBlock, kMachine, kNumKinds };"),
            ('{"all", "jobs", "span"}', '{"all", "jobs", "span", "TimeWindow", "Block", "MachineRemoval"}'),
            ("      case kSpan: free_span(task); break;\n", "      case kSpan: free_span(task); break;\n"
             "      case kTimeWindow: case kBlock: case kMachine:   // phần trăm bị phá, vùng do run_lns dựng\n"
             "        task.size = static_cast<int>(std::lround(20 * scale_[task.kind])); break;\n"),
            ("    return rng_() % 2 ? kJobs : kSpan;", "    if (mix_) return static_cast<Kind>(kJobs + rng_() % 5);\n    return rng_() % 2 ? kJobs : kSpan;"),
            ("  std::mt19937 rng_;\n", "  std::mt19937 rng_;\n  const bool mix_ = std::getenv(\"EXP_MIX\") != nullptr;\n"),
            ("#include <cmath>\n", "#include <cmath>\n#include <cstdlib>\n"),
        ):
            assert t.count(x) == 1, x
            t = t.replace(x, y)
    (out.parent / f"{h}.hpp").write_text(t, encoding="utf-8", newline="\n")
(out.parent / "region.hpp").write_text((here / "region.hpp").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
(out.parent / "replay.cpp").write_text((here / "replay.cpp").read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
out.write_text(s, encoding="utf-8", newline="\n")
