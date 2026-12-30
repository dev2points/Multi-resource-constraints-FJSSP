#pragma once
// Thay Kissat bằng bộ ghi mệnh đề, để xuất DIMACS (dùng khi cần UNSAT core của solver khác).
#include <vector>
namespace rcfjssp {
class KissatSolver {
 public:
  std::vector<int> lits;
  void add(int l) { lits.push_back(l); }
  int solve() { return 0; }
  int val(int) const { return 0; }
  void terminate() {}
  void set_seed(int) {}
};
}  // namespace rcfjssp
