#!/usr/bin/env python3
"""Bảng 2x2 (cách chọn vùng x bộ giải), thống kê toán tử và so trên cùng vùng ALNS."""
import json, re, statistics as st
from pathlib import Path
H = Path(__file__).resolve().parent; L = H / "logs"
TS = (10, 30, 60, 120, 181); V = ("sat", "cph", "asatF", "acphF"); G = {v: [] for v in V}; C = {v: [] for v in V}
for i in (0, 3, 5, 8):
    for t in V:
        fin, cur, ok = [], [], 0
        for f in sorted(L.glob(f"{t}_lcbrtu_{i}_s*.log")):
            x = f.read_text(encoding="utf-8")
            ev = [(float(a), int(b)) for a, b in re.findall(r"\[t=([\d.]+)s\].*?UB=(\d+)", x)]
            cur.append([min((u for a, u in ev if a <= T), default=9999) for T in TS])
            fin.append(int(re.search(r"\[RESULT\] Cmax=(\d+)", x)[1]))
            s = json.loads(f.with_suffix(".json").read_text())["schedule"]
            ok += x.strip().endswith("ACCEPTED") and max(v[2] for v in s.values()) == fin[-1]
        m = [st.mean(c) for c in zip(*cur)]; C[t].append(m); G[t].append(st.mean(fin))
        print(f"lcbrtu_{i} {t:6s}", [round(a, 1) for a in m], fin, f"TB {st.mean(fin):.1f} hợp lệ {ok}/{len(fin)}")
for t in V: print(f"TB {t:6s}", [round(st.mean(c), 1) for c in zip(*C[t])], f"{st.mean(G[t]):.1f}")
for t in ("asatF", "acphF"):
    tot, share, th, rho = {}, [], [], []
    for f in L.glob(f"{t}_*.log"):
        l = next(a for a in f.read_text(encoding="utf-8").splitlines() if a.startswith("[ALNS]"))
        rho.append(float(re.search(r"rho=([\d.]+)", l)[1])); th.append(float(re.search(r"theta=([\d.]+)", l)[1])); share.append(float(re.search(r"share=([\d.]+)", l)[1]))
        for n, *c in re.findall(r"([\w-]+): (\d+) tried, (\d+) improved, (\d+) unsat, (\d+) timeout", l):
            tot[n] = [a + int(b) for a, b in zip(tot.get(n, [0] * 4), c)]
    print(t, f"solver_share {st.mean(share):.2f} theta {sorted(th)} rho {sorted(rho)} tổng", [sum(c) for c in zip(*tot.values())])
    for n, c in tot.items(): print(f"   {n:15s} thử {c[0]:4d} cải thiện {c[1]:3d} hết vùng {c[2]:4d} hết giờ {c[3]:4d}")
def load(p): return [(int(b), float(c)) for _, b, c, *_ in (l.split() for l in open(p) if l.strip())]
A = []
for i in (0, 3, 5, 8):
    a, b = load(L / f"alns/replay_sat_{i}.txt"), load(L / f"alns/replay_cphint_{i}.txt"); assert len(a) == len(b) == 48
    for q, (x, y) in enumerate(zip(a, b)):
        assert {x[0], y[0]} != {10, 20}; A.append((i, "sat" if q < 24 else "cp", x, y, max(x[0], y[0])))
def rep(n, v):
    both = [r for r in v if r[2][0] and r[3][0]]
    print(f"{n:10s} n={len(v)} sat xong {sum(r[2][0]>0 for r in v)} cp xong {sum(r[3][0]>0 for r in v)} chỉ sat {sum(r[2][0]>0 and not r[3][0] for r in v)} chỉ cp {sum(r[3][0]>0 and not r[2][0] for r in v)} trung vị {st.median(r[2][1] for r in both):.2f}/{st.median(r[3][1] for r in both):.2f}s TB {st.mean(min(r[2][1],10) for r in v):.2f}/{st.mean(min(r[3][1],10) for r in v):.2f}s")
rep("tất cả", A)
for s in ("sat", "cp"): rep("nguồn " + s, [r for r in A if r[1] == s])
for s in (10, 20): rep(f"đáp án {s}", [r for r in A if r[4] == s])
for i in (0, 3, 5, 8): rep(f"lcbrtu_{i}", [r for r in A if r[0] == i])
def orig(i):
    x = (H.parents[1] / f"alns_cp/logs/paper_4w_1r_1800s/lcbrtu_{i}.log").read_text(encoding="utf-8")
    return min(int(b) for a, b in re.findall(r"\] t=\s*([\d.]+)s .*?best=\s*(\d+)", x) if float(a) <= 181)
print("alns_cp.py gốc tại 180s (4 workers, 1 seed):", [orig(i) for i in (0, 3, 5, 8)])
