#!/bin/bash
# run_all.sh THƯ_MỤC_BIN [GIÂY] [SEED...]   Kết quả vào experiments/sat_vs_cp/logs
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; B=$1; T=${2:-180}; shift 2; SEEDS=${*:-1 2 3}
O=$here/logs; mkdir -p "$O"
PY=${CPO_PYTHON:-/mnt/c/Users/$USER_WIN/venvs/fjssp-cp/Scripts/python.exe}; W=$(wslpath -w "$R")
# 1) Cả lượt: hai biến thể của cùng instance + seed chạy song song, 3 luồng mỗi bên.
for s in $SEEDS; do for i in 0 3 5 8; do
  for t in sat cph; do bash "$here/run_one.sh" $t lcbrtu_$i $s $T "$B" "$O" || echo "FAILED $t $i $s" & done; wait
  echo "done lcbrtu_$i seed $s: $(grep -h -o 'RESULT. Cmax=[0-9]*' $O/sat_lcbrtu_${i}_s$s.log $O/cph_lcbrtu_${i}_s$s.log | tr '\n' ' ')"
done; done
# 2) Cùng bài toán con: 24 bài rải đều theo thời gian từ mỗi bên, giới hạn 10 giây, 6 bài một lúc.
S1=${SEEDS%% *}
for i in 0 3 5 8; do
  for t in sat cph; do awk -v K=24 '{a[NR]=$0} END{for(q=0;q<K;q++)print a[int((q+0.5)*NR/K)+1]}' "$B/${t}_lcbrtu_${i}_s$S1.dump"; done > "$O/sub_$i.txt"
  "$B/replay" "$R/Experiment/lcbrtu_$i.fjs" "$O/sub_$i.txt" 10 6 | sort -n > "$O/replay_sat_$i.txt"
  for h in "" --hint; do "$PY" -X utf8 "$W\\experiments\\sat_vs_cp\\cp_server.py" "$W\\Experiment\\lcbrtu_$i.fjs" $h --replay "$W\\experiments\\sat_vs_cp\\logs\\sub_$i.txt" --limit 10 --jobs 6 | tr -d '\r' > "$O/replay_cp${h#--}_$i.txt"; done
  echo "replayed lcbrtu_$i"
done
echo ALL DONE
