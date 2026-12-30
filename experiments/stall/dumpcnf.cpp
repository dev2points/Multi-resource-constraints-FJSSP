// dumpcnf INSTANCE QUERY_FILE OUT_PREFIX : mỗi dòng câu hỏi (định dạng của probe) -> OUT_PREFIX.<q>.cnf
// và OUT_PREFIX.<q>.map ("ES LS x_base" theo job). x_base + (t - ES) = "bắt đầu không muộn hơn t".
#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>
#include "instance.hpp"
#include "kissat_solver.hpp"
#include "pblib/pb2cnf.h"
#define private public
#include "sat_encoder.hpp"
#undef private
#include "lns.hpp"
using namespace rcfjssp;
int main(int, char** v) {
  const Instance inst = parse_fjs(v[1]);
  std::vector<int> order;
  for (auto& j : inst.jobs) for (int i : j.ops) order.push_back(i);
  std::ifstream in(v[2]); std::string l;
  for (int q = 0; std::getline(in, l); ++q) {
    std::istringstream ss(l); std::string tag; int H, seed, rb; double limit;
    ss >> tag >> H >> limit >> seed >> rb;
    std::vector<ScheduleEntry> s(order.size()); Neighborhood nb(order.size(), 0);
    for (int i : order) { int lo, hi; ss >> lo >> hi; s[i].start = lo; nb.right[i] = hi - lo; }
    const Rules rules;
    auto w = preprocess_windows(inst, H, rules);
    if (w) w = restrict_windows(inst, *w, s, nb, rules);
    if (!w) { std::cout << q << " " << tag << " empty\n"; continue; }
    KissatSolver sv; SATEncoder enc(inst, *w, rules, sv);
    if (!enc.build()) { std::cout << q << " " << tag << " empty\n"; continue; }
    std::ofstream c(std::string(v[3]) + "." + std::to_string(q) + ".cnf"), m(std::string(v[3]) + "." + std::to_string(q) + ".map");
    std::string buf = "p cnf " + std::to_string(enc.num_vars()) + " " + std::to_string(enc.num_clauses()) + "\n";
    for (int x : sv.lits) { buf += std::to_string(x); buf += x ? ' ' : '\n'; }
    c << buf;
    for (int i : order) m << w->ES[i] << " " << w->LS[i] << " " << enc.x_base_[i] << "\n";
    std::cout << q << " " << tag << " vars " << enc.num_vars() << " clauses " << enc.num_clauses() << "\n";
  }
}
