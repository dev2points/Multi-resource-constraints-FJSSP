#!/bin/bash
# run_config.sh THƯ_MỤC_BIN   So cấu hình Kissat: bài SAT khó (3 seed mới, 20 giây) và bài UNSAT (40 giây)
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; O=$here/logs
for i in 0 3 5 8; do
  "$1/config" "$R/Experiment/lcbrtu_$i.fjs" "$O/cs_$i.txt" 20 6 3 default sat unsat | cut -d' ' -f1-6 > "$O/cfg_sat_$i.txt"
  "$1/config" "$R/Experiment/lcbrtu_$i.fjs" "$O/cu_$i.txt" 40 6 1 default sat unsat | cut -d' ' -f1-6 > "$O/cfg_unsat_$i.txt"
  echo "config $i done $(date +%T)"
done
