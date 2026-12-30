"""Lấy mẫu bài toán con đã ghi (EXP_DUMP) của SAT-LNS: lúc kẹt ở lịch tốt nhất, và lúc còn cải thiện được.
sample.py THƯ_MỤC_DUMP THƯ_MỤC_RA"""
import random, sys
from pathlib import Path
BEST = {0: 335, 3: 372, 5: 337, 8: 360}
D, O = Path(sys.argv[1]), Path(sys.argv[2]); rnd = random.Random(1)
for i, b in BEST.items():
    def cur(l):   # Cmax của lịch hiện tại lúc hỏi
        v = l.split(); n = (len(v) - 3) // 7
        return max(int(x) for x in v[3 + 4 * n + 2::3])
    stuck = [l for s in (1, 2) for l in (D / f"sat_lcbrtu_{i}_s{s}.dump").open() if cur(l) == b]
    late = [l for l in (D / f"sat_lcbrtu_{i}_s3.dump").open() if b < cur(l) <= b * 1.04]
    known = [l for s in (1, 2) for l in (D / f"sat_lcbrtu_{i}_s{s}.dump").open() if cur(l) > b]
    for name, v, k in (("stuck", stuck, 75), ("late", late + known, 45)):
        v = rnd.sample(v, min(k, len(v)))
        (O / f"{name}_{i}.txt").write_text("".join(v))
        print(i, name, len(stuck) if name == "stuck" else len(late) + len(known), "->", len(v))
