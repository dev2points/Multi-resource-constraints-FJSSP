#!/bin/bash
# run_one.sh sat|mix|cp|cph|asat|acph (mix = SAT-LNS thêm ba toán tử khoá cứng; a = ALNS của paper; hậu tố F = thêm pha cải thiện đầy đủ) INSTANCE SEED GIÂY THƯ_MỤC_BIN THƯ_MỤC_RA   (3 luồng LNS, không có luồng chứng minh)
set -e
R=$(cd "$(dirname "$0")/../.." && pwd); T=$1; I=$2; S=$3; N=${T}_${I}_s$S; mkdir -p "$6"
PY=${CPO_PYTHON:-/mnt/c/Users/$USER_WIN/venvs/fjssp-cp/Scripts/python.exe}
case $T in a*F) export EXP_ALNS=2;; a*) export EXP_ALNS=1;; esac
W=$(wslpath -w "$R"); H=; case $T in *cph*) H=--hint;; esac; case $T in a*) H="$H --solver-only";; esac
case $T in mix*) export EXP_MIX=1;; esac
case $T in *sat*|mix*) ;; *) export EXP_CP_CMD="'$PY' -X utf8 '$W\\experiments\\sat_vs_cp\\cp_server.py' '$W\\Experiment\\$I.fjs' $H";; esac
export EXP_DUMP=$5/$N.dump
"$5/lns_exp" "$R/Experiment/$I.fjs" --threads 3 --lns-threads 3 --mode hybrid --seed $S --time-limit $4 \
  --init-schedule "${INIT_DIR:-$R/multi_process/logs/hybrid_4t_1800s_lns3_newenc}/$I.${INIT_EXT:-greedy.json}" \
  --schedule-output "$6/$N.json" > "$6/$N.log" 2>&1
python3 "$R/checker.py" "$R/Experiment/$I.fjs" "$6/$N.json" | tail -1 >> "$6/$N.log"
