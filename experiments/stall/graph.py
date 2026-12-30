"""Đồ thị phụ thuộc của một lịch: dựng, kiểm bằng checker.py, đường găng, và số cung khác nhau giữa các lịch.
Mọi nút là thời điểm bắt đầu operation; cung (a, b, w, họ): S_b >= S_a + w. Ghép chỗ / ghép dòng theo FIFO."""
import sys, statistics as st
from collections import Counter, defaultdict
from itertools import permutations
import networkx as nx
from pool import pool, load, BEST, R
sys.path.insert(0, str(R)); import checker
O = R / "experiments/stall/logs"; EPS = 1e-6
SEL = ("máy", "buffer", "nguyên liệu", "kho", "tool", "utility")

def info(i):
    d = checker.parse(R / f"Experiment/lcbrtu_{i}.fjs"); ops, jo = [], []
    for jx, j in enumerate(d["jobs"]):
        jo.append(list(range(len(ops), len(ops) + len(j["ops"]))))
        ops += [dict(job=jx, tool=o["tool"], modes=o["modes"]) for o in j["ops"]]
    succ = {a: b for q in jo for a, b in zip(q, q[1:])}
    return d, ops, jo, succ

def flow(free, rel, use):
    """rel: (thời điểm, nguồn, lượng) nhả ra; use: (thời điểm, đích, lượng) lấy. Trả về cặp (nguồn, đích) theo FIFO."""
    rel, use = sorted(rel), sorted(use); out = set(); q = 0; left = rel[0][2] if rel else 0
    for t, b, need in use:
        x = min(free, need); free -= x; need -= x
        while need > EPS:
            assert q < len(rel) and rel[q][0] <= t, "ghép dòng sai"
            x = min(left, need); left -= x; need -= x; out.add((rel[q][1], b))
            if left <= EPS: q += 1; left = rel[q][2] if q < len(rel) else 0
    return out

def build(I, s):
    d, ops, jo, succ = I; n = len(ops); p = [e - a for _, a, e in s]; S = [a for _, a, _ in s]; E = [e for *_, e in s]; A = []
    for a, b in succ.items(): A.append((a, b, p[a], "job"))
    for k in range(1, d["n_mach"] + 1):
        on = sorted((i for i in range(n) if s[i][0] == k), key=lambda i: S[i])
        for a, b in zip(on, on[1:]): A.append((a, b, p[a], "máy"))
        leave = lambda i: S[succ[i]] if i in succ else E[i]
        for a, b in flow(d["mbuf"][k - 1] + 1, [(leave(i), i, 1) for i in on], [(S[i], i, 1) for i in on]):
            if a in succ:
                if succ[a] != b: A.append((succ[a], b, 0, "buffer"))
            else: A.append((a, b, p[a], "buffer"))
    first = [q[0] for q in jo]; last = [q[-1] for q in jo]; J = d["jobs"]
    for r, ar in d["arb"].items():
        for a, b in flow(ar["init"], [(E[last[j]], last[j], x["prod"][r]) for j, x in enumerate(J) if x["prod"].get(r)],
                         [(S[first[j]], first[j], x["req"][r]) for j, x in enumerate(J) if x["req"].get(r)]):
            A.append((a, b, p[a], "nguyên liệu"))
    for z, W in d["wcap"].items():
        rs = [r for r in d["arb"] if d["arb"][r]["buf"] == z]
        amt = lambda x, f: sum(x[f].get(r, 0) for r in rs)
        for a, b in flow(W - sum(d["arb"][r]["init"] for r in rs), [(S[first[j]], first[j], amt(x, "req")) for j, x in enumerate(J) if amt(x, "req")],
                         [(E[last[j]], last[j], amt(x, "prod")) for j, x in enumerate(J) if amt(x, "prod")]):
            A.append((a, b, -p[b], "kho"))
    for r, c in d["tcap"].items():
        on = [i for i in range(n) if ops[i]["tool"] == r]
        for a, b in flow(c, [(E[i], i, 1) for i in on], [(S[i], i, 1) for i in on]): A.append((a, b, p[a], "tool"))
    for r, c in d["ucap"].items():
        u = lambda i: ops[i]["modes"][s[i][0]][1][r]
        on = [i for i in range(n) if u(i) > 0]
        for a, b in flow(c, [(E[i], i, u(i)) for i in on], [(S[i], i, u(i)) for i in on]): A.append((a, b, p[a], "utility"))
    return A, p

def relax(n, A, init):
    h = list(init)
    for _ in range(n + 1):
        ch = False
        for a, b, w, _ in A:
            if h[a] + w > h[b]: h[b] = h[a] + w; ch = True
        if not ch: return h
    raise ValueError("chu trình dương")

def measure(I, s):
    d, ops, jo, succ = I; n = len(ops); A, p = build(I, s); C = max(e for *_, e in s)
    assert all(s[b][1] >= s[a][1] + w for a, b, w, _ in A), "lịch gốc vi phạm cung"
    h = relax(n, A, [0] * n); L = max(h[i] + p[i] for i in range(n))
    bad = checker.check(d, {i: (s[i][0], h[i], h[i] + p[i]) for i in range(n)}, {})
    q = relax(n, [(b, a, w, f) for a, b, w, f in A], p)     # đuôi: từ S_i tới Cmax
    slack = [L - h[i] - q[i] for i in range(n)]
    crit = [e for e in A if h[e[0]] + e[2] + q[e[1]] == L]
    without = {f: max(x + y for x, y in zip(relax(n, [e for e in A if e[3] not in f], [0] * n), p)) for f in
               (("buffer",), ("nguyên liệu",), ("kho",), ("nguyên liệu", "kho"), ("tool",), ("utility",), ("máy", "buffer"))}
    def cut(cost_op):
        G = nx.DiGraph()
        def add(a, b, c):
            if G.has_edge(a, b): G[a][b]["capacity"] += c
            else: G.add_edge(a, b, capacity=c)
        for i in range(n):
            if slack[i] == 0:
                # chi phí 1 nếu đổi được sang máy nhanh hơn, còn lại không phá được
                faster = any(t < p[i] for t, _ in ops[i]["modes"].values())
                add(("i", i), ("o", i), 1 if cost_op and faster else 10**6)
                add(("i", i), ("s", i), 10**6)
                if h[i] == 0: add("src", ("i", i), 10**6)
                if q[i] == p[i]: add(("o", i), "dst", 10**6)
        seen = defaultdict(set)
        for a, b, w, f in crit: seen[a, b, w > 0].add(f)
        for (a, b, long), f in seen.items(): add((("o" if long else "i"), a), ("i", b), 10**6 if "job" in f else len(f))
        v, (X, Y) = nx.minimum_cut(G, "src", "dst")
        fam = Counter()
        for (a, b, long), f in seen.items():
            if (("o" if long else "i"), a) in X and ("i", b) in Y: fam.update(f)
        ch = sum(("i", i) in X and ("o", i) in Y for i in range(n) if slack[i] == 0)
        if ch: fam["máy nhanh hơn"] = ch
        return v, dict(fam)
    return dict(C=C, L=L, bad=bad, A=A, crit=crit, slack=slack, without=without, cut=cut(False), cut2=cut(True))

def broken(A, a, b):
    """Số cung của lịch a mà lịch b vi phạm. Cung máy/buffer chỉ tính khi các operation liên quan không đổi máy."""
    c = Counter()
    for x, y, w, f in A:
        if f == "job": continue
        px, py = a[x][2] - a[x][1], a[y][2] - a[y][1]; qx, qy = b[x][2] - b[x][1], b[y][2] - b[y][1]
        w2 = qx if w == px and w > 0 else -qy if w < 0 else 0
        if f in ("máy", "buffer") and (a[x][0] != b[x][0] or a[y][0] != b[y][0]): continue
        c[f] += b[y][1] < b[x][1] + w2
    return c

if __name__ == "__main__":
    for i in BEST:
        I = info(i); d, ops, *_ = I; n = len(ops); P, seen = [], set()
        P0 = pool(i)
        if i == 3: s = load(O / "lcbrtu_3_371.json")[0]; P0 = [(371, "371", s)] + P0
        for c, nm, s in P0:
            if tuple(s) not in seen: seen.add(tuple(s)); P.append((c, nm, s))
        M = [measure(I, s) for *_, s in P]
        print(f"\n== lcbrtu_{i}: {len(P)} lịch; dồn trái qua đồ thị hợp lệ {sum(not m['bad'] for m in M)}/{len(M)}; đường dài nhất < Cmax ở {sum(m['L'] < m['C'] for m in M)} lịch {[(m['C'], m['L']) for m in M if m['L'] < m['C']]}")
        m = M[0]; tot, cr = Counter(e[3] for e in m["A"]), Counter(e[3] for e in m["crit"])
        print(f"  lịch tốt nhất {m['C']}: operation găng {sum(x == 0 for x in m['slack'])}/{n}, chùng <=3: {sum(x <= 3 for x in m['slack'])}, trung vị {st.median(m['slack'])}")
        print("  cung găng/tổng:", {f: f"{cr[f]}/{tot[f]}" for f in ("job",) + SEL})
        print("  Cmax nếu bỏ cung, giữ nguyên lựa chọn khác:", {"+".join(k): v for k, v in m["without"].items()})
        print("  số cung tối thiểu phải phá để cắt mọi đường găng:", m["cut"], "| cho cả đổi sang máy nhanh hơn:", m["cut2"])
        T = [k for k, x in enumerate(P) if x[0] <= BEST[i] * 1.03]
        print(f"  {len(T)} lịch trong 3%: tỉ lệ op găng trung vị {st.median(sum(x == 0 for x in M[k]['slack']) / n for k in T):.0%}, số cung tối thiểu {[M[k]['cut'][0] for k in T]}, tính cả đổi máy {[M[k]['cut2'][0] for k in T]}")
        rows = []
        for a, b in permutations(T, 2):
            if P[b][0] >= P[a][0]: continue            # chỉ cặp có cải thiện: a -> b tốt hơn
            br = broken(M[a]["A"], P[a][2], P[b][2]); mc = sum(x[0] != y[0] for x, y in zip(P[a][2], P[b][2]))
            sh = sum(abs(x[1] - y[1]) > 14 for x, y in zip(P[a][2], P[b][2]))
            rows.append((sum(br.values()), mc, sh, br, P[a][0], P[b][0]))
        if rows:
            rows.sort(key=lambda r: r[0] + r[1]); sel = sum(v for f, v in tot.items() if f != "job")
            print(f"  {len(rows)} cặp kém -> tốt hơn (tổng ~{sel} cung lựa chọn): cung phải phá trung vị {st.median(r[0] for r in rows)}, op đổi máy trung vị {st.median(r[1] for r in rows)}, op dời >14 trung vị {st.median(r[2] for r in rows)}")
            for r in rows[:3]: print(f"    gần nhất {r[4]}->{r[5]}: phá {r[0]} cung {dict(r[3])}, đổi máy {r[1]}, dời >14 {r[2]}")
            print("    trung bình theo họ:", {f: round(st.mean(r[3][f] for r in rows), 1) for f in SEL})
