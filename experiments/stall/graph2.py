"""Kiểm thêm: cung cổ chai bỏ đi thì được bao nhiêu, họ nào găng ở mọi lịch tốt, và cận dưới từ các cung nguyên liệu bắt buộc."""
from collections import Counter
from graph import *
LB = {0: 321, 3: 336, 5: 316, 8: 320}
for i in BEST:
    I = info(i); d, ops, jo, succ = I; n = len(ops); P = pool(i)
    if i == 3: P = [(371, "", load(O / "lcbrtu_3_371.json")[0])] + P
    P = [x for k, x in enumerate(P) if x[0] <= BEST[i] * 1.03 and all(tuple(x[2]) != tuple(y[2]) for y in P[:k])]
    c, _, s = P[0]; m = measure(I, s); p = [e - a for _, a, e in s]; out = []
    A = m["A"]
    for e in m["crit"]:
        if e[3] == "job": continue
        # bỏ mọi cung cùng cặp nút để không bị cung trùng che
        h = relax(n, [x for x in A if x[:2] != e[:2] or x[3] == "job"], [0] * n); out.append((c - max(a + b for a, b in zip(h, p)), e[3], s[e[0]][2]))
    out.sort(reverse=True); good = [o for o in out if o[0] > 0]
    print(f"\nlcbrtu_{i} ({c}): {len(good)}/{len(out)} cung lựa chọn găng mà bỏ riêng nó thì Cmax giảm; (mức giảm, họ, thời điểm): {good[:8]}")
    tot = Counter()
    for *_, t in P: tot.update(e[3] for e in measure(I, t)["crit"])
    print(f"  cung găng cộng trên {len(P)} lịch trong 3%:", dict(tot))
    pm = [min(t for t, _ in o["modes"].values()) for o in ops]; J = d["jobs"]
    must = set()
    for r, ar in d["arb"].items():
        sup = ar["init"] + sum(x["prod"].get(r, 0) for x in J)
        for a, x in enumerate(J):
            for b, y in enumerate(J):
                if x["prod"].get(r) and y["req"].get(r) and a != b and sup - x["prod"][r] < y["req"][r] - EPS: must.add((a, b))
    E = [(a, b, pm[a], "job") for a, b in succ.items()] + [(jo[a][-1], jo[b][0], pm[jo[a][-1]], "nl") for a, b in must]
    h = relax(n, E, [0] * n)
    pairs = {(a, b) for x in J for a in [J.index(x)] for b, y in enumerate(J) if any(r in y["req"] for r in x["prod"])}
    print(f"  cung nguyên liệu bắt buộc: {len(must)}/{len(pairs)} cặp job tạo-dùng; đường dài nhất {max(a + b for a, b in zip(h, pm))} so với cận hiện có {LB[i]}")
