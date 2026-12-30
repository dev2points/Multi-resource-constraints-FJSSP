"""Ghi lịch tìm được khi giải lại bài toán con (đầu ra của `config`) thành JSON của checker.py.  save_schedule.py KẾT_QUẢ INSTANCE_FJS OUT.json"""
import json, subprocess, sys
from pathlib import Path
from pool import load, R
import re
ref = json.loads((R / "multi_process/logs/hybrid_4t_1800s_lns3_newenc/lcbrtu_3.json").read_text())
keys = sorted(ref["schedule"], key=lambda x: tuple(map(int, re.match(r"J(\d+)\.O(\d+)", x).groups())))
best = min((l.split() for l in open(sys.argv[1]) if l.split()[3] == "10"), key=lambda v: int(v[5]))
v = list(map(int, best[6:])); assert len(v) == 3 * len(keys)
ref["schedule"] = {k: v[3 * q:3 * q + 3] for q, k in enumerate(keys)}
for k in ("cmax", "makespan", "Cmax"): 
    if k in ref: ref[k] = int(best[5])
Path(sys.argv[3]).write_text(json.dumps(ref, indent=1)); print("Cmax", best[5], "status", best[3], "giây", best[4])
print(subprocess.run([sys.executable, str(R / "checker.py"), sys.argv[2], sys.argv[3]], capture_output=True, text=True).stdout[-300:])
