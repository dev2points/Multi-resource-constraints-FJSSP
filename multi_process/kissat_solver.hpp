#pragma once

#include <stdexcept>

extern "C" {
#include "kissat.h"
}

namespace rcfjssp {

/**
 * Wrapper RAII tối giản cho C API của Kissat (libkissat.a).
 */
class KissatSolver {
 public:
  KissatSolver() : solver_(kissat_init()) {
    if (!solver_) {
      throw std::runtime_error("kissat_init() failed");
    }
    kissat_set_option(solver_, "quiet", 1);
  }

  ~KissatSolver() {
    if (solver_) {
      kissat_release(solver_);
    }
  }

  KissatSolver(const KissatSolver&) = delete;
  KissatSolver& operator=(const KissatSolver&) = delete;
  KissatSolver(KissatSolver&&) = delete;
  KissatSolver& operator=(KissatSolver&&) = delete;

  static const char* version() { return kissat_version(); }

  void add(int lit) { kissat_add(solver_, lit); }

  int solve() { return kissat_solve(solver_); }

  int val(int lit) const { return kissat_value(solver_, lit); }

  // Kissat 4.0.5 does not invoke the kissat_set_terminate() callback inside
  // search; external interruption must set solver->termination.flagged via
  // kissat_terminate(). Safe to call asynchronously while solver is alive.
  void terminate() {
    if (solver_) {
      kissat_terminate(solver_);
    }
  }

  void reserve(int max_var) { kissat_reserve(solver_, max_var); }

  void set_seed(int seed) { kissat_set_option(solver_, "seed", seed); }

 private:
  kissat* solver_ = nullptr;
};

} // namespace rcfjssp
