// Bài toán nới lỏng: chỉ giữ một số job. Vô nghiệm ở đây thì bài toán gốc cũng vô nghiệm.
//   relax INSTANCE QUERIES JOBS
// dòng vào: tag H limit seed "job,job,..."|all  FIRST T      (FIRST>0: operation đầu của job FIRST bắt đầu <= T; 0: bỏ qua)
// Nguyên liệu mà mọi nguồn tạo đã bị bỏ thì coi như có sẵn vô hạn; kho WIP có job tiêu thụ hoặc nguồn tạo bị bỏ thì bỏ giới hạn.
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <fstream>
#include <iostream>
#include <mutex>
#include <set>
#include <sstream>
#include <thread>
#include "instance.hpp"
#include "kissat_solver.hpp"
#include "sat_encoder.hpp"
#include "lns.hpp"
using namespace rcfjssp;
static Instance keep(const Instance& a, const std::set<int>& js, std::vector<int>& first) {
  Instance r = a; r.jobs.clear(); r.ops.clear(); r.edges.clear();
  for (auto& [k, v] : r.mach_ops) v.clear();
  const int64_t big = int64_t{1} << 40;
  for (auto& j : a.jobs) if (!js.count(j.job_id + 1)) {
    for (auto& [m, q] : j.req) r.wcap[r.arb[m].wip_buf] = big;                       // tồn kho không còn được lấy ra
    for (auto& [m, q] : j.prod) { r.arb[m].init += q; r.wcap[r.arb[m].wip_buf] = big; }  // coi như đã có từ đầu
  }
  first.assign(a.jobs.size() + 1, -1);
  for (auto& j : a.jobs) if (js.count(j.job_id + 1)) {
    JobData d = j; d.job_id = r.jobs.size(); d.ops.clear();
    for (int i : j.ops) {
      OpData o = a.ops[i]; o.op_id = r.ops.size(); o.job_id = d.job_id; o.pred = o.succ = -1;
      if (!d.ops.empty()) { o.pred = d.ops.back(); r.ops.back().succ = o.op_id; r.edges.emplace_back(o.pred, o.op_id); }
      else first[j.job_id + 1] = o.op_id;
      for (auto& m : o.modes) r.mach_ops[m.machine].push_back(o.op_id);
      d.ops.push_back(o.op_id); r.ops.push_back(o);
    }
    r.jobs.push_back(d);
  }
  r.n_jobs = r.jobs.size(); return r;
}
int main(int, char** v) {
  const Instance inst = parse_fjs(v[1]);
  std::vector<std::string> lines; std::string l; std::ifstream in(v[2]);
  while (std::getline(in, l)) if (!l.empty()) lines.push_back(l);
  std::atomic<size_t> next{0}; std::mutex out;
  auto work = [&] {
    for (size_t q; (q = next++) < lines.size();) {
      std::istringstream ss(lines[q]); std::string tag, js; int H, seed, f, T; double limit;
      ss >> tag >> H >> limit >> seed >> js >> f >> T;
      std::set<int> J;
      if (js == "all") for (auto& j : inst.jobs) J.insert(j.job_id + 1);
      else { std::replace(js.begin(), js.end(), ',', ' '); std::istringstream z(js); for (int j; z >> j;) J.insert(j); }
      std::vector<int> first; const Instance sub = keep(inst, J, first);
      const Rules rules; const auto t0 = std::chrono::steady_clock::now();
      int st = 20, cmax = 0, start = -1;
      auto w = preprocess_windows(sub, H, rules);
      int es = w && f ? w->ES[first[f]] : -1;
      if (w && f) { w->LS[first[f]] = std::min(w->LS[first[f]], T); if (w->ES[first[f]] > T) w.reset(); else w = propagate_windows(sub, *w, rules); }
      if (w) {
        KissatSolver s; s.set_seed(seed); SATEncoder enc(sub, *w, rules, s);
        if (enc.build()) {
          std::mutex m; std::condition_variable cv; bool done = false;
          std::thread dog([&] { std::unique_lock<std::mutex> lk(m); if (!cv.wait_until(lk, t0 + std::chrono::duration<double>(limit), [&] { return done; })) s.terminate(); });
          st = s.solve();
          { std::lock_guard<std::mutex> lk(m); done = true; }
          cv.notify_all(); dog.join();
          if (st == 10) { auto d = enc.decode(); cmax = d.first; if (f) start = d.second[first[f]].start; }
        }
      }
      const double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      std::lock_guard<std::mutex> lk(out);
      std::cout << tag << " " << st << " " << sec << " cmax " << cmax << " start " << start << " es_cũ " << es << std::endl;
    }
  };
  std::vector<std::thread> t; for (int k = 0; k < std::stoi(v[3]); ++k) t.emplace_back(work);
  for (auto& x : t) x.join();
}
