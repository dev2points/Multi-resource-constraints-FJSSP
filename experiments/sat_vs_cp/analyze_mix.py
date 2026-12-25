#!/usr/bin/env python3
"""SAT-LNS hiện tại (sat) so với SAT-LNS + ba toán tử khoá cứng (mix), so theo cặp instance + seed."""
import json, re, statistics as st
from pathlib import Path
L = Path(__file__).resolve().parent / "logs"
TS = (10, 30, 60, 120, 181)
for D in ("mix_greedy", "mix_stuck"):
    print(f"=== {D}: Cmax trung bình theo giây {TS}")
    fin, cur, ops, ok, n = {}, {"sat": [], "mix": []}, {}, 0, 0
    for i in (0, 3, 5, 8):
        for t in ("sat", "mix"):
            rows = []
            for f in sorted((L / D).glob(f"{t}_lcbrtu_{i}_s*.log")):
                x = f.read_text(encoding="utf-8")
                if "[RESULT]" not in x: continue
                c = int(re.search(r"\[RESULT\] Cmax=(\d+)", x)[1])
                ev = [(float(a), int(b)) for a, b in re.findall(r"\[t=([\d.]+)s\].*?UB=(\d+)", x)]
                start = c if not ev else max(u for _, u in ev)
                rows.append([min((u for a, u in ev if a <= T), default=start) for T in TS])
                fin[i, int(f.stem.split("_s")[-1]), t] = c
                n += 1
                js = f.with_suffix(".json")   # không có lịch mới thì không có file
                ok += x.strip().endswith("ACCEPTED") and js.exists() and max(v[2] for v in json.loads(js.read_text())["schedule"].values()) == c
                l = next(a for a in x.splitlines() if a.startswith("[LNS]"))
                for k, *v in re.findall(r"(\w+): (\d+) tried, (\d+) improved, (\d+) unsat, (\d+) timeout", l):
                    ops.setdefault(t, {}).setdefault(k, [0] * 4)
                    ops[t][k] = [a + int(b) for a, b in zip(ops[t][k], v)]
            if not rows: continue
            m = [st.mean(c) for c in zip(*rows)]; cur[t].append(m)
            print(f"lcbrtu_{i} {t}", [round(a, 1) for a in m], "cuối", [v for (a, s, u), v in sorted(fin.items()) if a == i and u == t])
    if not n: continue
    for t in cur: print(f"TB {t}", [round(st.mean(c), 1) for c in zip(*cur[t])])
    d = [fin[k[0], k[1], "mix"] - v for k, v in fin.items() if k[2] == "sat" and (k[0], k[1], "mix") in fin]
    print(f"mix - sat theo cặp: TB {st.mean(d):+.2f}, độ lệch chuẩn {st.pstdev(d):.2f}, mix tốt hơn {sum(x < 0 for x in d)}, hoà {sum(x == 0 for x in d)}, kém {sum(x > 0 for x in d)} | {d}")
    print(f"lịch cuối hợp lệ {ok}/{n}")
    for t, o in ops.items():
        for k, v in o.items():
            if v[0]: print(f"   {t} {k:15s} thử {v[0]:4d} cải thiện {v[1]:3d} ({v[1] / v[0]:.0%}) vùng rỗng {v[2]:4d} hết giờ {v[3]:4d}")
