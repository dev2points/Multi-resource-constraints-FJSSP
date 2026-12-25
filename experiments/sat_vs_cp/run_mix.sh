#!/bin/bash
# run_mix.sh THƯ_MỤC_BIN [GIÂY] [SEED...]   SAT-LNS hiện tại (sat) so với SAT-LNS + ba toán tử khoá cứng (mix)
# Hai biến thể của cùng instance + seed chạy song song, 3 luồng mỗi bên.
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; B=$1; T=${2:-180}; shift $(($# < 2 ? $# : 2)); SEEDS=${*:-1 2 3}
pair() {  # THƯ_MỤC_RA GIÂY SEED INSTANCE
  for t in sat mix; do bash "$here/run_one.sh" $t lcbrtu_$4 $3 $2 "$B" "$1" || echo "FAILED $t $4 $3" & done; wait
  echo "$(basename "$1") lcbrtu_$4 seed $3: $(grep -h -o 'RESULT. Cmax=[0-9]*' $1/sat_lcbrtu_$4_s$3.log $1/mix_lcbrtu_$4_s$3.log | tr '\n' ' ')"
}
# A) Từ lịch greedy
for s in $SEEDS; do for i in 0 3 5 8; do pair "$here/logs/mix_greedy" $T $s $i; done; done
# B) Từ lịch mà lượt 1800 giây của SAT-LNS đã kẹt (335/372/337/363)
export INIT_DIR=$R/multi_process/logs/hybrid_4t_1800s_lns3_newenc INIT_EXT=json
for s in ${SEEDS%% *} $(echo $SEEDS | cut -s -d' ' -f2); do for i in 0 3 5 8; do pair "$here/logs/mix_stuck" $T $s $i; done; done
echo ALL DONE
