#!/bin/bash
# Giải lại mẫu bài toán con với giới hạn dài hơn 10 lần: bài hết giờ ở 10 giây thật ra là SAT hay UNSAT?
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; D=$1; L=${2:-100}; O=$here/logs
python3 "$here/sample.py" "$D" "$O"
for name in stuck late; do for i in 0 3 5 8; do
  "$D/replay" "$R/Experiment/lcbrtu_$i.fjs" "$O/${name}_$i.txt" $L 6 | sort -n > "$O/time_${name}_$i.txt"
  echo "$name $i: $(awk '{a=$2; if($3>10||a==0) t++; if($3>10&&a==10) s++; if($3>10&&a==20) u++; if(a==0) x++} END{print NR" bài, >10s: "t+0", sau đó SAT "s+0", UNSAT "u+0", vẫn hết giờ "x+0}' "$O/time_${name}_$i.txt")"
done; done
