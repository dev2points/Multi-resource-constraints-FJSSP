// So cấu hình Kissat trên cùng bài toán con (định dạng EXP_DUMP).
// config INSTANCE DUMP LIMIT JOBS SEEDS CONFIG...  ->  "bài seed cấu_hình status giây cmax [máy start end]..."
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <fstream>
#include <iostream>
#include <mutex>
#include <random>
#include <sstream>
#include <thread>
#include <memory>
#include "instance.hpp"
#include "pblib/pb2cnf.h"
#define private public
#include "kissat_solver.hpp"
#undef private
#include "sat_encoder.hpp"
using namespace rcfjssp;
int main(int argc, char** v) {
  const Instance inst = parse_fjs(v[1]); const size_t n = inst.ops.size();
  const double limit = std::stod(v[3]); const int seeds = std::stoi(v[5]);
  std::vector<std::string> lines; std::string l; std::ifstream in(v[2]);
  while (std::getline(in, l)) if (!l.empty()) lines.push_back(l);
  struct Job { size_t q; int s; std::string c; }; std::vector<Job> todo;
  for (size_t q = 0; q < lines.size(); ++q) for (int s = 0; s < seeds; ++s) for (int c = 6; c < argc; ++c) todo.push_back({q, s, v[c]});
  std::shuffle(todo.begin(), todo.end(), std::mt19937(5));
  std::atomic<size_t> next{0}; std::mutex out;
  auto work = [&] {
    for (size_t z; (z = next++) < todo.size();) {
      const auto& J = todo[z];
      std::istringstream ss(lines[J.q]); TimeWindow w; double lim; int seed;
      ss >> w.H >> lim >> seed;
      for (auto* a : {&w.ES, &w.LS, &w.EF, &w.LF}) { a->resize(n); for (int& x : *a) ss >> x; }
      const auto t0 = std::chrono::steady_clock::now();
      KissatSolver s;
      if (J.c != "default" && !kissat_set_configuration(s.solver_, J.c.c_str())) std::exit(4);
      s.set_seed(J.s == 0 && seeds == 1 ? seed : 1000 + 17 * J.s);
      const Rules rules; SATEncoder enc(inst, w, rules, s);
      int st = 20, cmax = 0; std::vector<ScheduleEntry> sol;
      if (enc.build()) {
        std::mutex m; std::condition_variable cv; bool done = false;
        std::thread dog([&] {
          std::unique_lock<std::mutex> lk(m);
          if (!cv.wait_until(lk, t0 + std::chrono::duration<double>(limit), [&] { return done; })) s.terminate();
        });
        st = s.solve();
        { std::lock_guard<std::mutex> lk(m); done = true; }
        cv.notify_all(); dog.join();
        if (st == 10) std::tie(cmax, sol) = enc.decode();
      }
      const double sec = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      std::lock_guard<std::mutex> lk(out);
      std::cout << J.q << " " << J.s << " " << J.c << " " << st << " " << sec << " " << cmax;
      for (auto& e : sol) std::cout << " " << e.machine << " " << e.start << " " << e.end;
      std::cout << std::endl;
    }
  };
  std::vector<std::thread> t;
  for (int k = 0; k < std::stoi(v[4]); ++k) t.emplace_back(work);
  for (auto& x : t) x.join();
}
