#include <cstdlib>
#include <iostream>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include <vector>

#include "bound_manager.hpp"
#include "cadical.hpp"
#include "instance.hpp"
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
                << "                  [--schedule-output OUT.json]\n"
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

  std::cout << "[INST] " << cfg.instance_path << ": "
            << inst.n_jobs << " jobs, " << inst.ops.size() << " ops, "
            << inst.n_mach << " machines, " << inst.n_tool << " tools, "
            << inst.n_util << " utils, " << inst.n_wip << " wip, "
            << inst.n_arb << " resources\n"
            << "CaDiCaL version : " << CaDiCaL::Solver::version() << "\n"
            << "Incremental SAT : on (per-worker CDCL reuse)\n"
            << "Initial bounds  : [" << init_lb << ", " << init_ub << "]\n"
            << "Threads         : " << cfg.threads << "\n"
            << "Split mode      : " << rcfjssp::split_mode_name(cfg.mode) << "\n"
            << "Gap threshold   : " << (cfg.gap_threshold * 100.0) << "%\n"
            << "Transitive clos.: " << (cfg.transitive_closure ? "on" : "off") << "\n"
            << "Time limit      : " << cfg.time_limit << "s\n"
            << std::flush;

  rcfjssp::BoundManager mgr(init_lb, init_ub, cfg.mode,
                            cfg.gap_threshold, cfg.time_limit);

  std::mutex out_mu;
  int best_saved_cmax = init_ub;

  // Tiền xử lý cửa sổ tại cận trên ban đầu init_ub để mỗi worker chỉ build
  // công thức SAT đúng một lần, sau đó tái sử dụng incremental (giữ nguyên
  // toàn bộ learnt clauses kể cả khi bị interrupt bởi BoundTerminator).
  auto base_win = rcfjssp::preprocess_windows(inst, init_ub, cfg.rules);
  if (!base_win.has_value()) {
    std::cout << "[RESULT] Cmax=" << init_ub
              << " | LB=" << init_lb
              << " | OPTIMAL=true"
              << " | gap=0%"
              << " | elapsed=" << mgr.elapsed_sec() << "s\n";
    return 0;
  }

  std::vector<std::thread> workers;
  workers.reserve(cfg.threads);
  for (int wid = 0; wid < cfg.threads; ++wid) {
    workers.emplace_back([&, wid]() {
      auto first_h = mgr.claim_next(wid);
      if (!first_h.has_value()) return;

      CaDiCaL::Solver solver;
      rcfjssp::SATEncoder enc(inst, *base_win, cfg.rules, solver, cfg.transitive_closure);
      if (!enc.build()) {
        mgr.report_unsat(init_ub, wid);
        return;
      }
      int last_perm_ub = init_ub;

      std::optional<int> h_opt = first_h;
      while (h_opt.has_value()) {
        int H = *h_opt;

        // Cắt tỉa nhanh nếu tiền xử lý riêng cho H đã chứng minh vô nghiệm
        if (!rcfjssp::preprocess_windows(inst, H, cfg.rules).has_value()) {
          mgr.report_unsat(H, wid);
          h_opt = mgr.claim_next(wid);
          continue;
        }

        // Bơm unit clause vĩnh viễn cho incumbent UB mới nhất (an toàn vì UB chỉ giảm)
        int cur_ub = mgr.snapshot().ub;
        if (cur_ub < last_perm_ub) {
          auto ub_assumps = enc.makespan_assumptions(cur_ub - 1);
          if (!ub_assumps.has_value()) {
            mgr.report_unsat(cur_ub - 1, wid);
            break;
          }
          for (int lit : *ub_assumps) {
            solver.add(lit);
            solver.add(0);
          }
          last_perm_ub = cur_ub;
        }

        // Nếu H đã lỗi thời trước khi vào solve(), không cần giải
        if (mgr.should_abort_horizon(H)) {
          mgr.report_aborted(H, wid, "terminated_early");
          h_opt = mgr.claim_next(wid);
          continue;
        }

        // Dùng assumption cho horizon H hiện tại -> giữ nguyên toàn bộ learnt clauses
        auto assumps = enc.makespan_assumptions(H);
        if (!assumps.has_value()) {
          mgr.report_unsat(H, wid);
          h_opt = mgr.claim_next(wid);
          continue;
        }
        for (int lit : *assumps) {
          solver.assume(lit);
        }

        rcfjssp::BoundTerminator term(mgr, H);
        solver.connect_terminator(&term);
        int res = solver.solve();
        solver.disconnect_terminator();

        if (res == 10) {
          auto [decoded_cmax, sched] = enc.decode();
          bool improved = mgr.report_sat(H, decoded_cmax, wid);
          if (improved && !cfg.schedule_output.empty()) {
            std::lock_guard<std::mutex> lk(out_mu);
            if (decoded_cmax < best_saved_cmax) {
              best_saved_cmax = decoded_cmax;
              rcfjssp::export_schedule_json(inst, sched, cfg.rules, cfg.schedule_output);
            }
          }
        } else if (res == 20) {
          mgr.report_unsat(H, wid);
        } else {
          mgr.report_aborted(H, wid, "terminated_early");
        }

        h_opt = mgr.claim_next(wid);
      }
    });
  }

  for (auto& th : workers) {
    th.join();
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
