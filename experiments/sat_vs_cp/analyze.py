#!/usr/bin/env python3
"""Tổng hợp logs/: đường Cmax theo thời gian và so hai bộ giải trên cùng bài toán con."""
import json, re, statistics as st
from pathlib import Path
L = Path(__file__).resolve().parent / "logs"
TS = (10, 30, 60, 120, 181)
print("CẢ LƯỢT: Cmax trung bình theo giây", TS)
for i in (0, 3, 5, 8):
    for t in ("sat", "cph"):
        cur, fin, tr, to, ok = [], [], 0, 0, 0
        for f in sorted(L.glob(f"{t}_lcbrtu_{i}_s*.log")):
            x = f.read_text(encoding="utf-8")
            ev = [(float(a), int(b)) for a, b in re.findall(r"\[t=([\d.]+)s\].*?UB=(\d+)", x)]
            cur.append([min((u for a, u in ev if a <= T), default=9999) for T in TS])
            fin.append(int(re.search(r"\[RESULT\] Cmax=(\d+)", x)[1]))
            s = json.loads(f.with_suffix(".json").read_text())["schedule"]
            ok += x.strip().endswith("ACCEPTED") and max(v[2] for v in s.values()) == fin[-1]
            k = re.findall(r"(\d+) tried, \d+ improved, \d+ unsat, (\d+) timeout", x)
            tr += sum(int(a) for a, _ in k); to += sum(int(b) for _, b in k)
        print(f"  lcbrtu_{i} {t:3s}", [round(st.mean(c), 1) for c in zip(*cur)], "cuối", fin,
              f"TB {st.mean(fin):.1f} | thử {tr}, hết giờ {100*to/tr:.0f}% | hợp lệ {ok}/{len(fin)}")
def load(p): return [(int(b), float(c)) for _, b, c, *_ in (l.split() for l in open(p) if l.strip())]
print("CÙNG BÀI TOÁN CON (giới hạn 10 giây)")
tot = {}
for i in (0, 3, 5, 8):
    r = {n: load(L / f"replay_{n}_{i}.txt") for n in ("sat", "cp", "cphint")}
    assert len({len(v) for v in r.values()}) == 1, {n: len(v) for n, v in r.items()}
    for q in range(len(r["sat"])):
        a = {n: v[q] for n, v in r.items()}
        assert not {10, 20} <= {v[0] for v in a.values()}, ("MÂU THUẪN", i, q, a)
        truth = max(v[0] for v in a.values())
        for key in (("nguồn", "sat" if q < 24 else "cp"), ("inst", i), ("đáp án", truth), ("tất cả", "")):
            tot.setdefault(key, []).append(a)
for key, v in tot.items():
    line = f"  {key[0]} {key[1]!s:4s} n={len(v):3d}"
    for n in ("sat", "cp", "cphint"):
        line += f" | {n}: xong {sum(a[n][0] > 0 for a in v):3d}, TB {st.mean(min(a[n][1], 10) for a in v):.2f}s"
    both = [a for a in v if a["sat"][0] and a["cphint"][0]]
    if both: line += f" | cả hai xong {len(both)}: trung vị sat {st.median(a['sat'][1] for a in both):.2f}s cphint {st.median(a['cphint'][1] for a in both):.2f}s, sat nhanh hơn {sum(a['sat'][1] < a['cphint'][1] for a in both)}"
    line += f" | chỉ sat {sum(a['sat'][0] > 0 and not a['cphint'][0] for a in v)}, chỉ cphint {sum(a['cphint'][0] > 0 and not a['sat'][0] for a in v)}"
    print(line)
