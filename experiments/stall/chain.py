"""Cấu trúc nguyên liệu giữa các job và chuỗi job găng trong lịch tốt nhất."""
from collections import defaultdict
from pool import pool, load, BEST, R
def parse(path):
    t = iter(float(x) for x in open(path).read().split()); nx = lambda: next(t)
    nj, nm = int(nx()), int(nx()); nx(); nu, nt, nw, na = (int(nx()) for _ in range(4)); nx(); nx()
    mbuf = [int(nx()) for _ in range(nm)]
    for _ in range(nu): nx(); nx()
    for _ in range(nt): nx(); nx()
    wcap = {int(nx()): nx() for _ in range(nw)}
    arb = {}
    for _ in range(na): r = int(nx()); arb[r] = (int(nx()), nx(), nx())
    jobs = []
    for _ in range(nj):
        req = {int(nx()): nx() for _ in range(int(nx()))}; prod = {int(nx()): nx() for _ in range(int(nx()))}
        ops = []
        for _ in range(int(nx())):
            tool = int(nx()); modes = []
            for _ in range(int(nx())):
                m = int(nx()), int(nx())
                for _ in range(nu): nx(); nx()
                modes.append(m)
            ops.append((tool, modes))
        jobs.append((req, prod, ops))
    return mbuf, wcap, arb, jobs
if __name__ == "__main__":
    for i in (0, 3, 5, 8, 1, 2):
        mbuf, wcap, arb, jobs = parse(R / f"Experiment/lcbrtu_{i}.fjs")
        print(f"\nlcbrtu_{i}: buffer máy {mbuf} | kho WIP {wcap} | {len(arb)} nguyên liệu, {sum(len(j[0]) for j in jobs)} lượt cần, {sum(len(j[1]) for j in jobs)} lượt tạo, có sẵn {sum(a[1] > 0 for a in arb.values())}")
        if i not in BEST: continue
        c, n, s = pool(i)[0]; _, job = load(R / n)
        st, en = {}, {}
        for q, (m, a, b) in enumerate(s): st[job[q]] = min(st.get(job[q], 9999), a); en[job[q]] = max(en.get(job[q], 0), b)
        work = [sum(min(p for _, p in o[1]) for o in j[2]) for j in jobs]
        for j in sorted(st, key=st.get):
            w = 0
            print(f"   J{j:<2d} {st[j]:3d}-{en[j]:3d} (dài {en[j] - st[j]:3d}, tối thiểu {work[j - 1]:3d}) cần {dict(jobs[j - 1][0])} tạo {dict(jobs[j - 1][1])}")
