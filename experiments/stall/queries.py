"""Sinh câu hỏi cho probe.   queries.py radius|rules|merge  THƯ_MỤC_RA"""
import random, sys
from itertools import combinations
from pathlib import Path
from pool import pool, load, BEST, R
what, O = sys.argv[1], Path(sys.argv[2]); rnd = random.Random(7); BIG = 9999
def line(tag, H, limit, lo, hi, rules=15): return f"{tag} {H} {limit} {rnd.randrange(1 << 30)} {rules} " + " ".join(f"{max(0, a)} {b}" for a, b in zip(lo, hi)) + "\n"
def around(s, d): return [x[1] - d for x in s], [x[1] + d for x in s]
def jobs_nb(s, job, k):
    lo, hi = around(s, 6); js = rnd.sample(sorted(set(job)), k)
    for q, j in enumerate(job):
        if j in js: lo[q], hi[q] = 0, BIG
    return lo, hi
def span_nb(s, C, L):
    lo, hi = around(s, 6); a = rnd.randint(-L // 2, C - L // 2)
    for q, x in enumerate(s):
        if a <= x[1] < a + L: lo[q], hi[q] = min(lo[q], a), max(hi[q], a + L)
    return lo, hi
def elites(i):   # lịch cuối của các lượt 180 giây từ greedy (SAT, cửa sổ hẹp)
    return [(c, n, s) for c, n, s in pool(i) if ("/logs/sat_" in n or "/mix_greedy/" in n)]
for i, b in BEST.items():
    P = pool(i); best = P[0]; assert best[0] == b
    _, job = load(R / best[1]); out = []
    if what == "radius":
        for d in (10, 12, 14, 16, 18, 20, 22, 24): out.append(line(f"d{d}", b - 1, 120, *around(best[2], d)))
    if what == "rules":
        for dh in (1, 5, 15):
            for name, m in (("all", 15), ("no_tools", 14), ("no_utilities", 13), ("no_buffers", 11), ("no_stock", 7)):
                out.append(line(f"{name}:-{dh}", b - dh, 30, *around(best[2], 12), rules=m))
    if what == "merge":
        E = elites(i)
        for x, y in combinations(range(len(E)), 2):   # E đã xếp theo Cmax: x là lịch tốt hơn
            A, B = E[x], E[y]
            lo = [min(p[1], q[1]) - 6 for p, q in zip(A[2], B[2])]; hi = [max(p[1], q[1]) + 6 for p, q in zip(A[2], B[2])]
            out.append(line(f"merge:{A[0]}:{x}:{y}", A[0] - 1, 10, lo, hi))
            nb = jobs_nb(A[2], job, rnd.randint(3, 6)) if rnd.random() < .5 else span_nb(A[2], A[0], rnd.randint(100, 200))
            out.append(line(f"lns:{A[0]}:{x}:{y}", A[0] - 1, 10, *nb))
    if what == "stage":   # chọn k job cùng tầng (nguyên liệu -> bán thành phẩm -> thành phẩm) so với k job bất kỳ
        from chain import parse
        J = parse(R / f"Experiment/lcbrtu_{i}.fjs")[3]
        tier = {j + 1: 0 if not a[0] else 2 if not a[1] else 1 for j, a in enumerate(J)}
        seen = []
        for c, n, s in P:
            if not b < c <= b * 1.10 or s in seen: continue
            seen.append(s)
            for rep in range(3):
                k = rnd.randint(2, 4)
                for name in ("same", "random"):
                    if name == "same":
                        q = rnd.randrange(3); g = [j for j in tier if tier[j] == q]
                    else: g = list(tier)
                    pick = rnd.sample(g, min(k, len(g))); lo, hi = around(s, 6)
                    for z, j in enumerate(job):
                        if j in pick: lo[z], hi[z] = 0, BIG
                    out.append(line(f"{name}{k}:{c}:{rep}", c - 1, 10, lo, hi))
        print("tầng", [sum(v == q for v in tier.values()) for q in range(3)], "lịch", len(seen))
    if what == "core":   # lịch chắc chắn còn cải thiện được (Cmax > tốt nhất đã biết)
        E = [e for e in elites(i) if e[0] > b]; E = [E[0], E[len(E) // 2], E[-1]]
        for q, (c, n, s) in enumerate(E):
            out.append(line(f"core:{c}:{q}", c - 1, 60, *around(s, 24)))
            (O / f"start_{i}_{q}.txt").write_text("".join(f"{x[1]}\n" for x in s))
        (O / f"q_core_{i}.txt").write_text("".join(out))
        out = [line(f"d{d}:{c}:{q}", c - 1, 60, *around(s, d)) for q, (c, n, s) in enumerate(E) for d in (8, 12, 16, 20)]
        (O / f"q_eradius_{i}.txt").write_text("".join(out)); print(i, "core", [e[0] for e in E]); continue
    rnd.shuffle(out)
    (O / f"q_{what}_{i}.txt").write_text("".join(out)); print(i, what, len(out))
