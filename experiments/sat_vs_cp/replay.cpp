// Giải lại các bài toán con đã ghi (cùng định dạng với cp_server.py) bằng Kissat.
// replay INSTANCE DUMP LIMIT JOBS  ->  "chỉ_số status giây cmax"
#include <atomic>
#include <condition_variable>
#include <fstream>
#include <iostream>
#include <mutex>
#include <sstream>
#include <thread>
#include "instance.hpp"
#include "kissat_solver.hpp"
#include "sat_encoder.hpp"
#include "region.hpp"
using namespace rcfjssp;
int main(int, char** v) {
  Instance inst = parse_fjs(v[1]);
  const size_t n = inst.ops.size();
  const double limit = std::stod(v[3]);
  std::vector<std::string> lines; std::string l;
  std::ifstream in(v[2]);
  while (std::getline(in, l)) if (!l.empty()) lines.push_back(l);
  std::atomic<size_t> next{0}; std::mutex out;
  auto work = [&] {
    for (size_t q; (q = next++) < lines.size();) {
      std::istringstream ss(lines[q]); TimeWindow w; double lim; int seed;
      ss >> w.H >> lim >> seed;
      for (auto* a : {&w.ES, &w.LS, &w.EF, &w.LF}) { a->resize(n); for (int& x : *a) ss >> x; }
      for (size_t z = 0; z < 3 * n; ++z) { int x; ss >> x; }
      Region reg; reg.read(ss); auto sub = reg.restrict(inst);
      if (!sub) std::exit(4);
      auto t0 = std::chrono::steady_clock::now();
      KissatSolver s; s.set_seed(seed);
      const Rules rules; SATEncoder enc(*sub, w, rules, s);
      int st = 20, cmax = 0;
      if (enc.build() && (reg.encode(enc), !enc.exp_infeasible())) {
        std::mutex m; std::condition_variable cv; bool done = false;
        std::thread dog([&] {
          std::unique_lock<std::mutex> lk(m);
          if (!cv.wait_until(lk, t0 + std::chrono::duration<double>(limit), [&] { return done; })) s.terminate();
        });
        st = s.solve();
        { std::lock_guard<std::mutex> lk(m); done = true; }
        cv.notify_all(); dog.join();
        if (st == 10) { auto d = enc.decode(); cmax = d.first; if (!reg.contains(d.second)) { std::cerr << "REGION VIOLATED\n"; std::exit(5); } }
      }
      double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      std::lock_guard<std::mutex> lk(out);
      std::cout << q << " " << st << " " << sec << " " << cmax << std::endl;
    }
  };
  std::vector<std::thread> t;
  for (int k = 0; k < std::stoi(v[4]); ++k) t.emplace_back(work);
  for (auto& x : t) x.join();
}
