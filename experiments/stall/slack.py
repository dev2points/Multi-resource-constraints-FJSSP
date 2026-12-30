"""Chênh lệch giữa hai lịch tốt là do đổi thứ tự hay chỉ do dời trong độ chùng (slack)?
Giữ nguyên máy và thứ tự, dồn trái / dồn phải theo chuỗi job và chuỗi máy (bỏ qua tool, utility, kho nên là ước lượng trên)."""
import statistics as st
from itertools import combinations
from pool import pool, load, BEST, R
from distance import dist
def justify(s, job, C):
    n = len(s); d = [e - a for _, a, e in s]
    pred = [[] for _ in range(n)]
    for i in range(1, n):
        if job[i] == job[i - 1]: pred[i].append(i - 1)
    by = {}
    for i in sorted(range(n), key=lambda i: s[i][1]):
        if s[i][0] in by: pred[i].append(by[s[i][0]])
        by[s[i][0]] = i
    o = sorted(range(n), key=lambda i: (s[i][1], s[i][2])); es = [0] * n; ls = [C - d[i] for i in range(n)]
    for i in o:
        for p in pred[i]: es[i] = max(es[i], es[p] + d[p])
    for i in reversed(o):
        for p in pred[i]: ls[p] = min(ls[p], ls[i] - d[p])
    return es, ls
if __name__ == "__main__":
    for i in (0, 3, 5, 8):
        _, job = load(R / f"multi_process/logs/hybrid_4t_1800s_lns3_newenc/lcbrtu_{i}.json")
        P = []
        for c, n, s in pool(i):
            if c <= BEST[i] * 1.03 and all(s != q[2] for q in P): P.append((c, n, s))
        w = []
        for c, n, s in P:
            es, ls = justify(s, job, c); w += [b - a for a, b in zip(es, ls)]
        a = P[0][2]; es, ls = justify(a, job, P[0][0])
        out = [st.mean(not (es[k] - 14 <= b[2][k][1] <= ls[k] + 14) for k in range(len(a))) for b in P[1:]]
        print(f"lcbrtu_{i}: {len(P)} lịch, độ chùng TB {st.mean(w):.1f}, trung vị {st.median(w):.0f}, op có chùng <=2: {st.mean(x <= 2 for x in w):.0%} | op của lịch khác nằm ngoài (khoảng chùng ±14) của lịch tốt nhất: TB {st.mean(out):.0%}, ít nhất {min(out):.0%}")
