#!/bin/bash
# build.sh THƯ_MỤC_RA   (chạy trong Linux/WSL)
set -e
here=$(cd "$(dirname "$0")" && pwd); M=$here/../../multi_process; mkdir -p "$1"
for p in probe config relax; do g++ -std=c++17 -O3 -pthread -I "$M" -I "$M/kissat/src" -isystem "$M/pblib" -isystem "$M/pblib/pblib" "$here/$p.cpp" "$M/kissat/build/libkissat.a" "$M/pblib/build/libpb.a" -lm -o "$1/$p" & done; wait
# Bản ghi DIMACS: cùng bộ mã hoá, nhưng KissatSolver chỉ ghi lại mệnh đề.
S=$1/stub_src; mkdir -p "$S"; cp "$M"/instance.hpp "$M"/sat_encoder.hpp "$M"/lns.hpp "$here/stub/kissat_solver.hpp" "$here/dumpcnf.cpp" "$S"
g++ -std=c++17 -O2 -pthread -I "$S" -isystem "$M/pblib" -isystem "$M/pblib/pblib" "$S/dumpcnf.cpp" "$M/pblib/build/libpb.a" -o "$1/dumpcnf"
