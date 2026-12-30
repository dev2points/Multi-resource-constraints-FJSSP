#!/bin/bash
# run_core.sh THƯ_MỤC_BIN PYTHON_CÓ_PYSAT   Nới vùng theo UNSAT core (CaDiCaL) so với nới đều (Kissat)
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; O=$here/logs; B=$1; P=$2; T=$(mktemp -d)
for i in 0 3 5 8; do "$B/dumpcnf" "$R/Experiment/lcbrtu_$i.fjs" "$O/q_core_$i.txt" "$T/c$i"; done
for i in 0 3 5 8; do for q in 0 1 2; do echo "$i $q"; done; done | xargs -P 6 -L 1 bash -c \
  'timeout 90 "'$P'" "'$here'/core.py" "'$T'/c$0.$1.cnf" "'$T'/c$0.$1.map" "'$O'/start_$0_$1.txt" 8 4 > "'$O'/core_$0_$1.txt" 2>&1; echo "core $0 $1: $(tail -1 "'$O'/core_$0_$1.txt")"'
rm -r "$T"
