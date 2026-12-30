"""Tìm lại trong dump những bài toán con đã cho lịch tốt hơn nhưng mất nhiều giây (dt >= 2), để so cấu hình Kissat.
Mỗi luồng có biên độ dời nhỏ riêng (5/4/7 cho luồng 0/1/2) nên biết dòng dump nào là của luồng nào.
hardsat.py HOME THƯ_MỤC_RA"""
import re, sys
from collections import Counter
from pathlib import Path
R = Path(__file__).resolve().parents[2]; HOME, O = Path(sys.argv[1]), Path(sys.argv[2])
SMALL = {5: 0, 4: 1, 7: 2}
def parse(l):
    v = list(map(int, (x.split(".")[0] for x in l.split()))); n = (len(v) - 3) // 7
    ES, LS = v[3:3 + n], v[3 + n:3 + 2 * n]; S = v[3 + 4 * n + 1::3]; E = v[3 + 4 * n + 2::3]
    d = [s - e for s, e in zip(S, ES)] + [b - s for s, b in zip(S, LS)]
    return v[0], max(E), Counter(d), max(d)
tot = 0
for i in (0, 3, 5, 8):
    out = []
    for dump, log in [(HOME / f"satcp/sat_lcbrtu_{i}_s{s}.dump", R / f"experiments/sat_vs_cp/logs/sat_lcbrtu_{i}_s{s}.log") for s in (1, 2, 3)] + \
                     [(HOME / f"satcp3/sat_lcbrtu_{i}_s3.dump", R / f"experiments/sat_vs_cp/logs/mix_greedy/sat_lcbrtu_{i}_s3.log")]:
        lines = dump.read_text().splitlines(); P = [parse(l) for l in lines]
        ev = re.findall(r"\[W(\d)\] LNS-SAT H=(\d+) .*?decoded=(\d+) \[NEW UB\] kind=(\w+) size=(\d+) dt=([\d.]+)s", log.read_text(encoding="utf-8"))
        for w, H, dec, kind, size, dt in ev:
            w, H, dec, size, dt = int(w), int(H), int(dec), int(size), float(dt)
            if dt < 2: continue
            end = next((q for q, p in enumerate(P) if p[1] <= dec), len(P))
            for q in range(end - 1, -1, -1):
                h, c, cnt, mx = P[q]
                if h != H: 
                    if c > dec + 60: break
                    continue
                if kind == "all": ok = mx == size
                else: ok = SMALL.get(max(SMALL, key=lambda a: cnt[a])) == w and mx > 14
                if ok: out.append((lines[q], dt, kind)); break
    (O / f"hard_{i}.txt").write_text("".join(l + "\n" for l, _, _ in out)); tot += len(out)
    print(i, len(out), Counter(k for _, _, k in out), "dt", sorted(d for _, d, _ in out))
print("tổng", tot)
