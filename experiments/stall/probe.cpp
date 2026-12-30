// Trả lời hàng loạt câu hỏi "có lịch Cmax <= H với lo_i <= start_i <= hi_i không?" bằng đúng
// mã hoá + Kissat của multi_process.
//   probe INSTANCE QUERIES JOBS     dòng vào: tag H limit seed rules lo hi lo hi ...  (operation xếp theo job)
//                                   dòng ra : tag status giây số_biến số_mệnh_đề cmax [máy start end]...
//   probe INSTANCE --info           đặc điểm instance
// rules: 4 bit tools, utilities, machine_buffers, resources (15 = đủ ràng buộc).
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <sstream>
#include <thread>
#include "instance.hpp"
#include "kissat_solver.hpp"
#include "sat_encoder.hpp"
#include "lns.hpp"
using namespace rcfjssp;

static void info(const Instance& inst) {
  double sum = 0; int cnt = 0; std::map<int, double> tool, util; double pmin = 0;
  int chain = 0;
  for (auto& o : inst.ops) {
    for (auto& m : o.modes) { sum += m.pt; ++cnt; }
    pmin += o.p_min;
    if (o.tool) tool[o.tool] += o.p_min;
    for (auto& [r, c] : inst.ucap) {
      double e = 1e18;
      for (auto& m : o.modes) { auto it = m.utils.find(r); e = std::min(e, it == m.utils.end() ? 0.0 : double(it->second) * m.pt); }
      util[r] += e / c;
    }
  }
  for (auto& j : inst.jobs) { int c = 0; for (int i : j.ops) c += inst.ops[i].p_min; chain = std::max(chain, c); }
  double bt = 0, bu = 0;
  for (auto& [r, e] : tool) bt = std::max(bt, e / inst.tcap.at(r));
  for (auto& [r, e] : util) bu = std::max(bu, e);
  std::cout << "jobs " << inst.n_jobs << " ops " << inst.ops.size() << " mach " << inst.n_mach << " flex " << inst.flexibility
            << " mean_pt " << sum / cnt << " lb " << compute_lb(inst, Rules{}) << " chain " << chain
            << " machine " << pmin / inst.n_mach << " tool " << bt << " util " << bu << "\n";
}

int main(int argc, char** v) {
  const Instance inst = parse_fjs(v[1]);
  if (argc == 3) { info(inst); return 0; }
  std::vector<int> order;
  for (auto& j : inst.jobs) for (int i : j.ops) order.push_back(i);
  const size_t n = order.size();
  std::vector<std::string> lines; std::string l;
  std::ifstream in(v[2]);
  while (std::getline(in, l)) if (!l.empty()) lines.push_back(l);
  std::atomic<size_t> next{0}; std::mutex out;
  auto work = [&] {
    for (size_t q; (q = next++) < lines.size();) {
      std::istringstream ss(lines[q]); std::string tag; int H, seed, rb; double limit;
      ss >> tag >> H >> limit >> seed >> rb;
      Rules rules; rules.tools = rb & 1; rules.utilities = rb & 2; rules.machine_buffers = rb & 4; rules.resources = rb & 8;
      std::vector<ScheduleEntry> s(n); Neighborhood nb(n, 0);
      for (int i : order) { int lo, hi; if (!(ss >> lo >> hi)) std::exit(4); s[i].start = lo; nb.right[i] = hi - lo; }
      const auto t0 = std::chrono::steady_clock::now();
      int st = 20, cmax = 0, vars = 0; int64_t cls = 0; std::vector<ScheduleEntry> sol;
      auto w = preprocess_windows(inst, H, rules);
      if (w) w = restrict_windows(inst, *w, s, nb, rules);
      if (w) {
        KissatSolver sv; sv.set_seed(seed);
        SATEncoder enc(inst, *w, rules, sv);
        if (enc.build()) {
          vars = enc.num_vars(); cls = enc.num_clauses();
          std::mutex m; std::condition_variable cv; bool done = false;
          std::thread dog([&] {
            std::unique_lock<std::mutex> lk(m);
            if (!cv.wait_until(lk, t0 + std::chrono::duration<double>(limit), [&] { return done; })) sv.terminate();
          });
          st = sv.solve();
          { std::lock_guard<std::mutex> lk(m); done = true; }
          cv.notify_all(); dog.join();
          if (st == 10) std::tie(cmax, sol) = enc.decode();
        }
      }
      const double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      std::lock_guard<std::mutex> lk(out);
      std::cout << tag << " " << st << " " << std::fixed << std::setprecision(3) << sec << " " << vars << " " << cls << " " << cmax;
      if (st == 10) for (int i : order) std::cout << " " << sol[i].machine << " " << sol[i].start << " " << sol[i].end;
      std::cout << std::endl;
    }
  };
  std::vector<std::thread> t;
  for (int k = 0; k < std::stoi(v[3]); ++k) t.emplace_back(work);
  for (auto& x : t) x.join();
}
