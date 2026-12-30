#!/bin/bash
# run_probe.sh THƯ_MỤC_BIN radius|rules|merge...
here=$(cd "$(dirname "$0")" && pwd); R=$here/../..; B=$1; shift
for w in "$@"; do for i in 0 3 5 8; do
  "$B/probe" "$R/Experiment/lcbrtu_$i.fjs" "$here/logs/q_${w}_$i.txt" 6 > "$here/logs/a_${w}_$i.txt"; echo "$w $i done $(date +%T)"
done; done
