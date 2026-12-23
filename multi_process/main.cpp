#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <tuple>
#include <utility>
#include <vector>

#include "bound_manager.hpp"
#include "instance.hpp"
#include "kissat_solver.hpp"
#include "lns.hpp"
#include "sat_encoder.hpp"

namespace {

struct Config {
  std::string instance_path;
  int lb = -1; // -1 => tự tính bằng compute_lb(inst, rules)
  int ub = -1; // bắt buộc hoặc truyền qua --ub
  int threads = 4;
  rcfjssp::SplitMode mode = rcfjssp::SplitMode::HYBRID_GAP;
  double gap_threshold = 0.10;
  double time_limit = 600.0;
  std::string schedule_output;
  std::string init_schedule;      // lịch JSON để xuất phát (đã khả thi)
  int seed = 0;
  int lns_threads = 0;            // số luồng chạy SAT-LNS; 0 = SAT thuần
  double lns_time = 10.0;         // giới hạn cho mỗi bài toán con LNS (giây)
  bool transitive_closure = true;
  rcfjssp::Rules rules;
};

Config parse_args(int argc, char** argv) {
  Config cfg;
  for (int i = 1; i < argc; ++i) {
    std::string arg = argv[i];
    auto need_val = [&](const std::string& name) -> std::string {
      if (i + 1 >= argc) {
        std::cerr << "Missing value for " << name << "\n";
        std::exit(1);
      }
      return argv[++i];
    };

    if (arg == "--instance") {
      cfg.instance_path = need_val(arg);
    } else if (arg == "--lb") {
      cfg.lb = std::stoi(need_val(arg));
    } else if (arg == "--ub") {
      cfg.ub = std::stoi(need_val(arg));
    } else if (arg == "--threads") {
      cfg.threads = std::max(1, std::stoi(need_val(arg)));
    } else if (arg == "--mode") {
      auto m = rcfjssp::parse_split_mode(need_val(arg));
      if (!m.has_value()) {
        std::cerr << "Invalid --mode (use: equidistant, bisect, upper, linear, hybrid)\n";
        std::exit(1);
      }
      cfg.mode = *m;
    } else if (arg == "--gap-threshold") {
      cfg.gap_threshold = std::stod(need_val(arg));
    } else if (arg == "--time-limit") {
      cfg.time_limit = std::stod(need_val(arg));
    } else if (arg == "--schedule-output") {
      cfg.schedule_output = need_val(arg);
    } else if (arg == "--init-schedule") {
      cfg.init_schedule = need_val(arg);
    } else if (arg == "--seed") {
      cfg.seed = std::stoi(need_val(arg));
    } else if (arg == "--lns-threads") {
      cfg.lns_threads = std::max(0, std::stoi(need_val(arg)));
    } else if (arg == "--lns-time") {
      cfg.lns_time = std::max(0.1, std::stod(need_val(arg)));
    } else if (arg == "--no-tools") {
      cfg.rules.tools = false;
    } else if (arg == "--no-utilities") {
      cfg.rules.utilities = false;
    } else if (arg == "--no-machine-buffers") {
      cfg.rules.machine_buffers = false;
    } else if (arg == "--no-resources") {
      cfg.rules.resources = false;
    } else if (arg == "--no-transitive-closure") {
      cfg.transitive_closure = false;
    } else if (arg == "--transitive-closure") {
      cfg.transitive_closure = true;
    } else if (arg == "--help" || arg == "-h") {
      std::cout << "Usage: rcfjssp_mt INSTANCE.fjs [--ub N] [--lb N] [--threads T]\n"
                << "                  [--mode equidistant|bisect|upper|linear|hybrid]\n"
                << "                  [--gap-threshold G] [--time-limit SEC]\n"
                << "                  [--schedule-output OUT.json] [--init-schedule IN.json]\n"
                << "                  [--seed S] [--lns-threads L] [--lns-time SEC]\n"
                << "                  [--no-tools] [--no-utilities] [--no-machine-buffers] [--no-resources]\n"
                << "                  [--no-transitive-closure | --transitive-closure]\n";
      std::exit(0);
    } else if (!arg.empty() && arg[0] != '-' && cfg.instance_path.empty()) {
      cfg.instance_path = arg;
    } else {
      std::cerr << "Unknown argument: " << arg << "\n";
      std::exit(1);
    }
  }
  if (cfg.instance_path.empty()) {
    std::cerr << "Error: missing INSTANCE.fjs (see --help)\n";
    std::exit(1);
  }
  cfg.lns_threads = std::min(cfg.lns_threads, cfg.threads);
  return cfg;
}

} // namespace

int main(int argc, char** argv) {
  Config cfg = parse_args(argc, argv);

  rcfjssp::Instance inst;
  try {
    inst = rcfjssp::parse_fjs(cfg.instance_path);
  } catch (const std::exception& ex) {
    std::cerr << "Parse error: " << ex.what() << "\n";
    return 1;
  }

  int init_lb = (cfg.lb >= 0) ? cfg.lb : rcfjssp::compute_lb(inst, cfg.rules);
  int init_ub = cfg.ub;
  if (init_ub < 0) {
    int sum_pmin = 0;
    for (const auto& o : inst.ops) sum_pmin += o.p_min;
    init_ub = sum_pmin * 2;
  }

  rcfjssp::Solution start;
  if (!cfg.init_schedule.empty()) {
    try {
      start = rcfjssp::load_schedule_json(inst, cfg.init_schedule, cfg.rules);
    } catch (const std::exception& ex) {
      std::cerr << "Init schedule error: " << ex.what() << "\n";
      return 1;
    }
    init_ub = std::min(init_ub, start.cmax);
  }

  std::cout << "[INST] " << cfg.instance_path << ": "
            << inst.n_jobs << " jobs, " << inst.ops.size() << " ops, "
            << inst.n_mach << " machines, " << inst.n_tool << " tools, "
            << inst.n_util << " utils, " << inst.n_wip << " wip, "
            << inst.n_arb << " resources\n"
            << "Kissat version  : " << rcfjssp::KissatSolver::version() << "\n"
            << "Initial bounds  : [" << init_lb << ", " << init_ub << "]\n"
            << "Threads         : " << cfg.threads << "\n"
            << "Split mode      : " << rcfjssp::split_mode_name(cfg.mode) << "\n"
            << "Gap threshold   : " << (cfg.gap_threshold * 100.0) << "%\n"
            << "Transitive clos.: " << (cfg.transitive_closure ? "on" : "off") << "\n"
            << "Time limit      : " << cfg.time_limit << "s\n";
  if (cfg.lns_threads > 0) {
    std::cout << "SAT-LNS         : " << cfg.lns_threads << " threads, "
              << cfg.lns_time << "s/subproblem\n";
  }
  std::cout << std::flush;

  rcfjssp::BoundManager mgr(init_lb, init_ub, cfg.mode,
                            cfg.gap_threshold, cfg.time_limit);

  // Lịch tốt nhất đang có: ghi ra file và làm điểm xuất phát cho các luồng LNS.
  std::mutex best_mu;
  rcfjssp::Solution best = std::move(start);
  int best_saved_cmax = init_ub;
  if (best.cmax == init_ub && !cfg.schedule_output.empty()) {
    rcfjssp::export_schedule_json(inst, best.sched, cfg.rules, cfg.schedule_output);
  }

  auto save_solution = [&](int cmax, const std::vector<rcfjssp::ScheduleEntry>& sched) {
    std::lock_guard<std::mutex> lk(best_mu);
    if (cmax < best.cmax) {
      best.cmax = cmax;
      best.sched = sched;
    }
    if (cmax < best_saved_cmax) {
      best_saved_cmax = cmax;
      if (!cfg.schedule_output.empty()) {
        rcfjssp::export_schedule_json(inst, sched, cfg.rules, cfg.schedule_output);
      }
    }
  };

  // Registry các KissatSolver đang chạy solve() để gọi kissat_terminate() từ
  // luồng khác (Kissat 4.0.5 không gọi callback của kissat_set_terminate).
  using Clock = std::chrono::steady_clock;
  struct ActiveSolver {
    int horizon;
    rcfjssp::KissatSolver* solver;
    Clock::time_point deadline;
  };
  std::mutex active_mu;
  std::vector<ActiveSolver> active_solvers;

  auto terminate_obsolete = [&]() {
    const auto now = Clock::now();
    std::lock_guard<std::mutex> lk(active_mu);
    for (auto& entry : active_solvers) {
      if (now >= entry.deadline || mgr.should_abort_horizon(entry.horizon)) {
        entry.solver->terminate();
      }
    }
  };

  std::mutex stop_mu;
  std::condition_variable stop_cv;
  bool all_workers_done = false;
  std::thread watchdog;
  if (cfg.time_limit > 0.0 || cfg.lns_threads > 0) {
    watchdog = std::thread([&]() {
      std::unique_lock<std::mutex> lk(stop_mu);
      while (!all_workers_done) {
        const bool out_of_time = mgr.is_time_exceeded();
        if (out_of_time) mgr.request_stop();
        if (out_of_time || cfg.lns_threads > 0) {
          lk.unlock();
          terminate_obsolete();
          if (out_of_time) return;
          lk.lock();
          if (all_workers_done) return;
        }
        stop_cv.wait_for(lk, std::chrono::milliseconds(50));
      }
    });
  }

  // Mã hoá và giải: "có lịch nào Cmax <= win.H trong các cửa sổ `win` không?".
  // status: 10 = SAT, 20 = UNSAT, 0 = bị ngắt vì quá `deadline` hoặc vì win.H đã lỗi
  // thời (xem should_abort_horizon).
  struct Outcome {
    int status = 0;
    int cmax = 0;
    std::vector<rcfjssp::ScheduleEntry> sched;
  };
  auto solve_windows = [&](const rcfjssp::TimeWindow& win, int seed,
                           Clock::time_point deadline) {
    Outcome out;
    rcfjssp::KissatSolver solver;
    solver.set_seed(seed);
    rcfjssp::SATEncoder enc(inst, win, cfg.rules, solver, cfg.transitive_closure);
    if (!enc.build()) {
      out.status = 20;
      return out;
    }
    {
      std::lock_guard<std::mutex> lk(active_mu);
      if (mgr.should_abort_horizon(win.H)) return out;
      active_solvers.push_back({win.H, &solver, deadline});
    }
    out.status = solver.solve();
    {
      std::lock_guard<std::mutex> lk(active_mu);
      active_solvers.erase(
          std::remove_if(active_solvers.begin(), active_solvers.end(),
                         [&](const ActiveSolver& e) { return e.solver == &solver; }),
          active_solvers.end());
    }
    if (out.status == 10) std::tie(out.cmax, out.sched) = enc.decode();
    return out;
  };

  auto report_unsat = [&](int H, int wid) {
    if (mgr.report_unsat(H, wid)) terminate_obsolete();
  };

  // Giải đầy đủ horizon H do BoundManager cấp: SAT hạ UB, UNSAT nâng LB.
  auto run_horizon = [&](int wid, int H) {
    auto win = rcfjssp::preprocess_windows(inst, H, cfg.rules);
    if (!win.has_value()) {
      report_unsat(H, wid);
      return;
    }
    const Outcome res = solve_windows(*win, cfg.seed, Clock::time_point::max());
    if (res.status == 10) {
      save_solution(res.cmax, res.sched);
      if (mgr.report_sat(H, res.cmax, wid)) terminate_obsolete();
    } else if (res.status == 20) {
      report_unsat(H, wid);
    } else {
      mgr.report_aborted(H, wid, "terminated_early");
    }
  };

  // Giải một bài toán con LNS quanh lịch hiện tại của luồng `wid`. Horizon luôn nhỏ
  // hơn UB, nên bài toán con tự lỗi thời khi luồng khác đã đạt tới horizon đó.
  using Kind = rcfjssp::LnsSearch::Kind;
  struct LnsStats {
    std::atomic<int64_t> tried{0}, improved{0}, unsat{0}, timeout{0};
  };
  std::array<LnsStats, Kind::kNumKinds> lns_stats;

  auto run_lns = [&](int wid, rcfjssp::LnsSearch& search, int seed) {
    const auto task = search.next(mgr.lower_bound(), mgr.upper_bound());
    const int H = task.horizon;
    auto win = rcfjssp::preprocess_windows(inst, H, cfg.rules);
    if (!win.has_value()) {
      report_unsat(H, wid);  // đúng với toàn bài toán: chưa giới hạn vùng
      return;
    }

    auto& stats = lns_stats[task.kind];
    ++stats.tried;
    const auto t0 = Clock::now();
    auto sub = rcfjssp::restrict_windows(inst, *win, search.current().sched, task.nb, cfg.rules);
    Outcome res;
    if (sub.has_value()) {
      const std::chrono::duration<double> limit(task.time_factor * cfg.lns_time);
      res = solve_windows(*sub, seed, t0 + std::chrono::duration_cast<Clock::duration>(limit));
    } else {
      res.status = 20;
    }
    const double seconds = std::chrono::duration<double>(Clock::now() - t0).count();
    const double effort = seconds / cfg.lns_time;

    if (res.status == 10) {
      save_solution(res.cmax, res.sched);
      std::ostringstream extra;
      extra << "kind=" << rcfjssp::LnsSearch::kind_name(task.kind) << " size=" << task.size
            << " dt=" << std::fixed << std::setprecision(1) << seconds << "s";
      if (mgr.report_lns(H, res.cmax, wid, extra.str())) {
        ++stats.improved;
        terminate_obsolete();
      }
      search.on_solution(task, res.cmax, std::move(res.sched), effort);
    } else if (res.status == 20) {
      ++stats.unsat;
      // UNSAT trong vùng không nói gì về toàn bài toán, trừ khi vùng không cắt bớt gì.
      if (sub.has_value() && sub->same_as(*win)) report_unsat(H, wid);
      search.on_unsat(task, effort);
    } else if (!mgr.should_abort_horizon(H)) {
      ++stats.timeout;
      search.on_timeout(task);
    }
  };

  std::vector<std::thread> workers;
  workers.reserve(cfg.threads);
  for (int wid = 0; wid < cfg.threads; ++wid) {
    workers.emplace_back([&, wid]() {
      // Các luồng cuối chạy LNS. Chúng giải horizon đầy đủ như luồng thường cho tới
      // khi có lịch đầu tiên để xuất phát.
      const int lane = wid - (cfg.threads - cfg.lns_threads);
      rcfjssp::LnsSearch search(inst, std::max(0, lane), cfg.seed * 1000003u + wid);

      for (int iter = 1; !mgr.is_done() && !mgr.is_time_exceeded(); ++iter) {
        if (lane >= 0) {
          {
            std::lock_guard<std::mutex> lk(best_mu);
            if (best.cmax < search.current().cmax) search.adopt(best);
          }
          if (!search.current().empty()) {
            run_lns(wid, search, (cfg.seed + wid + 1 + 1000 * iter) & 0x7fffffff);
            continue;
          }
        }
        if (auto h_opt = mgr.claim_next(wid)) {
          run_horizon(wid, *h_opt);
        } else if (cfg.lns_threads == 0) {
          break;
        } else {
          // Hết H trống nhưng LNS còn chạy: chờ, vì UB mới có thể mở ra H khác.
          std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
      }
    });
  }

  for (auto& th : workers) {
    th.join();
  }
  if (watchdog.joinable()) {
    {
      std::lock_guard<std::mutex> lk(stop_mu);
      all_workers_done = true;
    }
    stop_cv.notify_all();
    watchdog.join();
  }

  if (cfg.lns_threads > 0) {
    std::cout << "[LNS]";
    for (int k = 0; k < Kind::kNumKinds; ++k) {
      const auto& st = lns_stats[k];
      std::cout << (k ? " | " : " ") << rcfjssp::LnsSearch::kind_name(Kind(k)) << ": "
                << st.tried << " tried, " << st.improved << " improved, " << st.unsat
                << " unsat, " << st.timeout << " timeout";
    }
    std::cout << "\n";
  }

  auto snap = mgr.snapshot();
  std::cout << "[RESULT] Cmax=" << snap.ub
            << " | LB=" << snap.lo
            << " | OPTIMAL=" << (snap.done ? "true" : "false")
            << " | gap=" << snap.gap_pct << "%"
            << " | elapsed=" << mgr.elapsed_sec() << "s\n";
  if (!cfg.schedule_output.empty() && std::filesystem::exists(cfg.schedule_output)) {
    std::cout << "[OUT] Saved best schedule to " << cfg.schedule_output << "\n";
  }
  return 0;
}
