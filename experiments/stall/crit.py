"""Nới riêng operation găng (±20, phần còn lại ±8) có hơn nới ngẫu nhiên cùng số lượng không?   crit.py gen | show"""
import random, sys, statistics as st
from collections import defaultdict
from graph import info, measure, O
from pool import pool, BEST
rnd = random.Random(11); W, B = 20, 8
if sys.argv[1] == "gen":
    for i in BEST:
        I = info(i); E = []
        for c, nm, s in pool(i):
            if c > BEST[i] and ("/logs/sat_" in nm or "/mix_greedy/" in nm) and all(s != x[1] for x in E): E.append((c, s))
        k = min(6, len(E)); E = [E[round(q * (len(E) - 1) / (k - 1))] for q in range(k)]; out = []
        for q, (c, s) in enumerate(E):
            sl = measure(I, s)["slack"]; n = len(s); order = sorted(range(n), key=lambda x: (sl[x], rnd.random()))
            m = min(sum(x == 0 for x in sl), n // 2); u = round(B + (W - B) * m / n)     # u: nới đều cùng tổng độ rộng
            K = {"gang": set(order[:m]), "ngaunhien": set(rnd.sample(range(n), m)), "chung": set(order[-m:]), "deu": None}; seed = rnd.randrange(1 << 30)
            for name, pick in K.items():
                w = [u if pick is None else W if x in pick else B for x in range(n)]
                out.append(f"{name}:{c}:{q}:{m} {c - 1} 45 {seed} 15 " + " ".join(f"{max(0, x[1] - d)} {x[1] + d}" for x, d in zip(s, w)) + "\n")
        rnd.shuffle(out); (O / f"q_crit_{i}.txt").write_text("".join(out)); print(i, [c for c, _ in E], len(out))
else:
    T = defaultdict(list)
    for i in BEST:
        D = defaultdict(dict)
        for l in (O / f"a_crit_{i}.txt").read_text().splitlines():
            v = l.split(); name, c, q, m = v[0].split(":"); r = (v[1], float(v[2]), v[5] if v[1] == "10" else ""); T[name].append(r); D[int(q), int(c), int(m)][name] = r
        for k, x in sorted(D.items()): print(f"lcbrtu_{i} Cmax {k[1]} nới {k[2]} op:", " | ".join(f"{a} { {'10':'SAT->','20':'rỗng','0':'hết giờ'}[x[a][0]]}{x[a][2]} {x[a][1]:.0f}s" for a in ("gang", "ngaunhien", "chung", "deu")))
    for a, v in T.items(): print(f"{a:10s} n={len(v)} SAT {sum(x[0] == '10' for x in v)} rỗng {sum(x[0] == '20' for x in v)} hết giờ {sum(x[0] == '0' for x in v)} | TB {st.mean(x[1] for x in v):.1f}s")
    print("\nTừ lịch kém sang lịch tốt hơn (trong 3%): operation găng có dời nhiều hơn không?")
    for i in BEST:
        I = info(i); P = [x for x in pool(i) if x[0] <= BEST[i] * 1.03]; g, o, gm, om = [], [], [], []
        for a in P:
            sl = None
            for b in P:
                if b[0] >= a[0]: continue
                sl = sl or measure(I, a[2])["slack"]
                for z, x, y in zip(sl, a[2], b[2]): (g if z == 0 else o).append(abs(x[1] - y[1]) > 14); (gm if z == 0 else om).append(x[0] != y[0])
        print(f"  lcbrtu_{i}: dời >14: găng {st.mean(g):.0%}, còn lại {st.mean(o):.0%} | đổi máy: găng {st.mean(gm):.0%}, còn lại {st.mean(om):.0%}")
