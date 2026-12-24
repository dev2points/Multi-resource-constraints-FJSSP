#!/bin/bash
# build.sh THƯ_MỤC_RA   (chạy trong Linux/WSL)
set -e
here=$(cd "$(dirname "$0")" && pwd); M=$here/../../multi_process; mkdir -p "$1"
python3 "$here/make_main.py" "$1/main_exp.cpp"
F="-std=c++17 -O3 -pthread -I $1 -I $M/kissat/src -isystem $M/pblib -isystem $M/pblib/pblib"
L="$M/kissat/build/libkissat.a $M/pblib/build/libpb.a -lm"
g++ $F "$1/main_exp.cpp" $L -o "$1/lns_exp" &
g++ $F "$1/replay.cpp" $L -o "$1/replay" &
wait %1; wait %2
