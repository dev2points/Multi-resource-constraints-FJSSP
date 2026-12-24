#!/bin/bash
# replay_all.sh THƯ_MỤC_DUMP THƯ_MỤC_RA SỐ_MẪU GIỚI_HẠN SEED BIẾN_THỂ_A BIẾN_THỂ_B INSTANCE...
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; B=$1; O=$2; K=$3; L=$4; S=$5; VA=$6; VB=$7; shift 7; mkdir -p "$O"; O=$(cd "$O" && pwd)
PY=${CPO_PYTHON:-/mnt/c/Users/$USER_WIN/venvs/fjssp-cp/Scripts/python.exe}; W=$(wslpath -w "$R")
for i in "$@"; do
  for t in $VA $VB; do awk -v K=$K '{a[NR]=$0} END{for(q=0;q<K;q++)print a[int((q+0.5)*NR/K)+1]}' "$B/${t}_lcbrtu_${i}_s$S.dump"; done > "$O/sub_$i.txt"
  "$B/replay" "$R/Experiment/lcbrtu_$i.fjs" "$O/sub_$i.txt" $L 6 | sort -n > "$O/replay_sat_$i.txt"
  "$PY" -X utf8 "$W\\experiments\\sat_vs_cp\\cp_server.py" "$W\\Experiment\\lcbrtu_$i.fjs" --hint --replay "$(wslpath -w "$O/sub_$i.txt")" --limit $L --jobs 6 | tr -d '\r' > "$O/replay_cphint_$i.txt"
  echo "lcbrtu_$i"; paste -d' ' "$O/replay_sat_$i.txt" "$O/replay_cphint_$i.txt" | awk '{n[$2" "$6]++; if(($2==10&&$6==20)||($2==20&&$6==10)) bad++} END{for(k in n) printf "  sat/cp %s: %d", k, n[k]; print "  mau thuan:", bad+0}'
done
