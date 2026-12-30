"""Sinh câu hỏi nới lỏng theo tầng: job thành phẩm đầu tiên bắt đầu sớm nhất lúc nào; riêng tầng cuối cần ít nhất bao lâu."""
import random
from pathlib import Path
from chain import parse
from pool import pool, load, BEST, R
O = Path(__file__).resolve().parent / "logs"; rnd = random.Random(2)
for i, b in BEST.items():
    J = parse(R / f"Experiment/lcbrtu_{i}.fjs")[3]; T = {j + 1: 0 if not a[0] else 2 if not a[1] else 1 for j, a in enumerate(J)}
    c, n, s = pool(i)[0]; _, job = load(R / n)
    st = {}
    for q, (_, a, _) in enumerate(s): st[job[q]] = min(st.get(job[q], 9999), a)
    A, C = [j for j in T if T[j] < 2], [j for j in T if T[j] == 2]; F = min(st[j] for j in C); out = []
    for j in C:
        for d in (4, 10, 18, 28): out.append(f"first:J{j}:{F}:{F - d} {b - 1} 40 {rnd.randrange(1 << 30)} {','.join(map(str, A + [j]))} {j} {F - d}\n")
    span = c - F
    for d in (2, 8, 15, 25, 35, 45): out.append(f"last:{span}:{span - d} {span - d} 40 {rnd.randrange(1 << 30)} {','.join(map(str, C))} 0 0\n")
    rnd.shuffle(out); (O / f"q_tier_{i}.txt").write_text("".join(out)); print(i, "tầng cuối", C, "bắt đầu", F, "độ dài", span, len(out))
