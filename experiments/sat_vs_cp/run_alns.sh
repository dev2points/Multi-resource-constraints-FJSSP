#!/bin/bash
# run_alns.sh THƯ_MỤC_BIN [GIÂY] [SEED...]   ALNS của paper (có pha cải thiện) với SAT và với CP
here=$(cd "$(dirname "$0")" && pwd); B=$1; T=${2:-180}; shift 2; SEEDS=${*:-1 2 3}; O=$here/logs
for s in $SEEDS; do for i in 0 3 5 8; do
  for t in asatF acphF; do bash "$here/run_one.sh" $t lcbrtu_$i $s $T "$B" "$O" || echo "FAILED $t $i $s" & done; wait
  echo "done lcbrtu_$i seed $s: $(grep -h -o 'RESULT. Cmax=[0-9]*' $O/asatF_lcbrtu_${i}_s$s.log $O/acphF_lcbrtu_${i}_s$s.log | tr '\n' ' ')"
done; done
bash "$here/replay_all.sh" "$B" "$O/alns" 24 10 ${SEEDS%% *} asatF acphF 0 3 5 8
echo ALL DONE
