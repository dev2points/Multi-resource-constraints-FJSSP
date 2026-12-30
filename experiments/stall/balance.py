"""Tổng tạo = tổng cần ở mỗi tầng? Nếu đúng thì job cuối của một tầng chỉ bắt đầu khi MỌI job tầng trước đã xong."""
import random
from collections import defaultdict
from pathlib import Path
from chain import parse
from pool import pool, load, BEST, R
O = Path(__file__).resolve().parent / "logs"; rnd = random.Random(6)
for i in range(10):
    _, _, arb, J = parse(R / f"Experiment/lcbrtu_{i}.fjs")
    T = {j + 1: 0 if not a[0] else 2 if not a[1] else 1 for j, a in enumerate(J)}
    prod, req = defaultdict(float), defaultdict(float)
    for a in J:
        for r, q in a[1].items(): prod[r] += q
        for r, q in a[0].items(): req[r] += q
    W = {j + 1: sum(min(p for _, p in o[1]) for o in a[2]) for j, a in enumerate(J)}
    A, B, C = ([j for j in T if T[j] == q] for q in range(3))
    print(f"lcbrtu_{i}: tầng {len(A)}-{len(B)}-{len(C)}, tổng tạo == tổng cần: {all(abs(prod[r] - req[r]) < 1e-6 for r in arb)}, P nhỏ nhất tầng cuối {min(W[j] for j in C)}", end="")
    if i not in BEST: print(); continue
    c, n, s = pool(i)[0]; _, job = load(R / n)
    st, en = {}, {}
    for q, (_, a, b) in enumerate(s): st[job[q]] = min(st.get(job[q], 9999), a); en[job[q]] = max(en.get(job[q], 0), b)
    m12, e1 = max(en[j] for j in A + B), min(st[j] for j in B); m23 = c - e1
    print(f" | lịch tốt nhất: tầng 1 xong hết {max(en[j] for j in A)}, tầng 2 bắt đầu {e1}, tầng 2 xong hết {m12}, còn lại {c - m12}")
    q = lambda tag, H, js, f=0, t=0: f"{tag} {H} 100 {rnd.randrange(1 << 30)} {','.join(map(str, js))} {f} {t}\n"
    out = [q(f"m12:{m12}:{m12 - d}", m12 - d, A + B) for d in (1, 3, 6, 10, 15, 20, 28)] + [q(f"m23:{m23}:{m23 - d}", m23 - d, B + C) for d in (1, 4, 8, 14, 20, 30)]
    out += [q(f"e1:{e1}:{e1 - d}", BEST[i], A + [j], j, e1 - d) for j in B for d in (1, 4, 10, 18)]
    (O / f"q_bal_{i}.txt").write_text("".join(out))
