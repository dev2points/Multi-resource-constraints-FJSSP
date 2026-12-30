"""Tổng hợp mọi phép đo trong logs/."""
import statistics as st
from collections import defaultdict
from pathlib import Path
L = Path(__file__).resolve().parent / "logs"; I = (0, 3, 5, 8)
def rows(p): return [l.split() for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
print("== 1. Bài toán con lúc LNS chạy, giải lại với 100 giây")
for name in ("stuck", "late"):
    T = [0] * 8
    for i in I:
        r = [(int(a), float(b)) for _, a, b, _ in rows(L / f"time_{name}_{i}.txt")]
        if not r: continue
        ok10 = [x for x in r if x[0] and x[1] <= 10]; slow = [x for x in r if not (x[0] and x[1] <= 10)]
        v = [len(r), sum(x[0] == 10 for x in ok10), sum(x[0] == 20 for x in ok10), len(slow), sum(x[0] == 10 for x in slow), sum(x[0] == 20 for x in slow), sum(x[0] == 0 for x in slow),
             round(100 * 10 * len(slow) / (10 * len(slow) + sum(x[1] for x in ok10)))]
        T = [a + b for a, b in zip(T, v)]
        print(f"  {name} lcbrtu_{i}: {v[0]} bài | trong 10s: SAT {v[1]}, UNSAT {v[2]} | quá 10s: {v[3]} (chiếm {v[7]}% giờ máy) -> tới 100s: SAT {v[4]}, UNSAT {v[5]}, vẫn chưa xong {v[6]}")
    print(f"  {name} TỔNG: {T[0]} bài | SAT {T[1]}, UNSAT {T[2]} | quá 10s {T[3]} -> SAT {T[4]}, UNSAT {T[5]}, chưa xong {T[6]}")
print("== 2. Bán kính ±d quanh lịch tốt nhất, hỏi Cmax - 1 (giới hạn 120 giây)")
S = {"10": "SAT", "20": "UNSAT", "0": "?"}
for i in I:
    r = {int(x[0][1:]): x for x in rows(L / f"a_radius_{i}.txt")}
    if r: print(f"  lcbrtu_{i}:", "  ".join(f"±{d}: {S[r[d][1]]} {float(r[d][2]):.1f}s" for d in sorted(r)))
print("== 3. Bỏ từng nhóm ràng buộc, vùng ±12 quanh lịch tốt nhất (30 giây)")
for i in I:
    r = rows(L / f"a_rules_{i}.txt"); d = defaultdict(dict)
    for x in r: n, h = x[0].split(":"); d[n][int(h)] = f"{S[x[1]]} {float(x[2]):.1f}s"
    for n in ("all", "no_tools", "no_utilities", "no_buffers", "no_stock"):
        if n in d: print(f"  lcbrtu_{i} {n:13s}", "  ".join(f"H=best{h}: {d[n][h]:12s}" for h in sorted(d[n], reverse=True)))
print("== 4. Trộn hai lịch (hull ±6) so với vùng jobs/span thường, cùng H = Cmax của lịch tốt hơn - 1, 10 giây")
tot = defaultdict(lambda: defaultdict(list))
for i in I:
    for x in rows(L / f"a_merge_{i}.txt"):
        k, c, a, b = x[0].split(":"); tot[k][i].append((int(x[1]), float(x[2]), int(x[5]), int(c), int(a), int(b)))
for k in tot:
    al = [x for i in I for x in tot[k][i]]
    for n, v in [(f"lcbrtu_{i}", tot[k][i]) for i in I] + [("tổng", al)]:
        if v: print(f"  {k:5s} {n:9s} n={len(v):3d} SAT {sum(x[0] == 10 for x in v):3d} ({st.mean(x[0] == 10 for x in v):.0%}) UNSAT {sum(x[0] == 20 for x in v):3d} hết giờ {sum(x[0] == 0 for x in v):3d} | TB {st.mean(min(x[1], 10) for x in v):.1f}s | tốt nhất đạt {min([x[2] for x in v if x[0] == 10], default='-')}, giảm TB {st.mean([x[3] - x[2] for x in v if x[0] == 10] or [0]):.1f}")
print("== 5. Cấu hình Kissat trên cùng bài (3 seed mới)")
for kind, lim in (("sat", 20), ("unsat", 40)):
    d = defaultdict(dict)
    for i in I:
        for q, s, c, st_, t, *_ in rows(L / f"cfg_{kind}_{i}.txt"): d[c][i, int(q), int(s)] = (int(st_), min(float(t), lim))
    for c, v in d.items():
        ok = [x[1] for x in v.values() if x[0]]
        print(f"  bài {kind.upper():5s} {c:8s} n={len(v)} xong ≤10s {sum(x[0] > 0 and x[1] <= 10 for x in v.values()) / len(v):.0%}, ≤{lim}s {len(ok) / len(v):.0%} | TB {st.mean(x[1] for x in v.values()):.1f}s, trung vị {st.median(x[1] for x in v.values()):.1f}s")
    if kind == "sat" and d:   # cùng một bài, đổi seed: thời gian dao động bao nhiêu?
        r = defaultdict(list)
        for (i, q, s), x in d["default"].items(): r[i, q].append(x[1])
        print("  default, cùng bài đổi seed: tỉ số chậm nhất / nhanh nhất, trung vị", round(st.median(max(x) / min(x) for x in r.values()), 1),
              "| nhanh nhất trong 3 seed: TB", round(st.mean(min(x) for x in r.values()), 1), "s")
print("== 6. Nới theo UNSAT core (CaDiCaL, tối đa 90 giây) và nới đều (Kissat, 60 giây) từ lịch chưa tốt nhất")
for i in I:
    e = defaultdict(dict)
    for x in rows(L / f"a_eradius_{i}.txt"): dd, c, q = x[0].split(":"); e[int(q)][int(dd[1:])] = f"±{dd[1:]} {S[x[1]]} {float(x[2]):.0f}s"; e[int(q)]["c"] = c
    for q in range(3):
        p = L / f"core_{i}_{q}.txt"
        if not p.exists(): continue
        z = p.read_text().splitlines(); f = z[0] if z else "(không có)"
        print(f"  lcbrtu_{i} Cmax {e[q].get('c', '?')}: core vòng đầu [{f[:95]}] | {len(z)} vòng, cuối: {z[-1][:80] if z else ''} | đều: {', '.join(e[q][k] for k in (8, 12, 16, 20) if k in e[q])}")
print("== 7. Chọn job cùng tầng so với chọn ngẫu nhiên (10 giây)")
g = defaultdict(list)
for i in I:
    for x in rows(L / f"a_stage_{i}.txt"): n = x[0].split(":")[0]; g[n[:-1]].append((int(x[1]), min(float(x[2]), 10))); g[n].append((int(x[1]), min(float(x[2]), 10)))
for n, v in sorted(g.items()): print(f"  {n:8s} n={len(v)} SAT {sum(x[0] == 10 for x in v)} ({st.mean(x[0] == 10 for x in v):.0%}) UNSAT {sum(x[0] == 20 for x in v)} hết giờ {sum(x[0] == 0 for x in v)} | TB {st.mean(x[1] for x in v):.1f}s | SAT mỗi 100 giây máy {100 * sum(x[0] == 10 for x in v) / sum(x[1] for x in v):.2f}")
print("== 8. Từng cặp tầng riêng lẻ (giới hạn 100 giây): mức nhỏ nhất tìm được, mức lớn nhất đã chứng minh không thể")
for i in I:
    d = defaultdict(lambda: [None, None])
    for x in rows(L / f"a_bal_{i}.txt"):
        k, now, h = x[0].split(":"); h = int(h); e = d[k, int(now)]
        if k == "e1": continue
        if x[1] == "10": e[0] = min(e[0] or 9999, int(x[4]))
        if x[1] == "20": e[1] = max(e[1] or 0, h)
    for (k, now), e in sorted(d.items()):
        if k != "e1": print(f"  lcbrtu_{i} {'tầng 1+2' if k == 'm12' else 'tầng 2+3'}: trong lịch tốt nhất {now}, tìm được {e[0]}, chứng minh > {e[1]}")
print("== 9. Nhiều lượt ngắn so với một lượt dài (SAT-LNS hiện tại)")
import re
R = Path(__file__).resolve().parents[2]; f = lambda p: int(re.search(r"\[RESULT\] Cmax=(\d+)", p.read_text(encoding="utf-8"))[1])
a, b = [], []
for i in I:
    v = [f(p) for g in ("logs", "logs/mix_greedy") for p in sorted((R / "experiments/sat_vs_cp" / g).glob(f"sat_lcbrtu_{i}_s*.log"))]
    a.append(min(v)); b.append(f(R / f"multi_process/logs/hybrid_4t_1800s_lns3_newenc/lcbrtu_{i}.log")); print(f"  lcbrtu_{i}: {len(v)} lượt 180 giây {sorted(v)} -> {a[-1]} | một lượt 1800 giây {b[-1]}")
print("  tổng", sum(a), "so với", sum(b))
