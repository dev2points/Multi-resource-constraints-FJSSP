"""Gom mọi lịch cuối đã có trong repo cho bốn instance khó (định dạng của checker.py)."""
import json, re
from pathlib import Path
R = Path(__file__).resolve().parents[2]
BEST = {0: 335, 3: 372, 5: 337, 8: 360}
def load(p):
    s = json.loads(Path(p).read_text(encoding="utf-8"))["schedule"]
    k = sorted(s, key=lambda x: tuple(map(int, re.match(r"J(\d+)\.O(\d+)", x).groups())))
    return [tuple(s[x]) for x in k], [int(re.match(r"J(\d+)", x)[1]) for x in k]   # [(máy, start, end)] theo job; job của từng op
def pool(i):
    out = []
    pats = ["experiments/sat_vs_cp/logs/*_lcbrtu_%d_s*.json", "experiments/sat_vs_cp/logs/mix_greedy/*_lcbrtu_%d_s*.json",
            "experiments/sat_vs_cp/logs/mix_stuck/*_lcbrtu_%d_s*.json", "multi_process/logs/*/lcbrtu_%d.json",
            "multi_process/logs/best/lcbrtu_%d_*.json", "alns_cp/logs/*/lcbrtu_%d*.json"]
    for p in pats:
        for f in sorted(R.glob(p % i)):
            s, _ = load(f)
            out.append((max(e for _, _, e in s), str(f.relative_to(R)).replace("\\", "/"), s))
    return sorted(out, key=lambda x: x[0])
