"""UNSAT core cho biết operation nào đang chặn việc giảm Cmax thêm 1.
core.py CNF MAP SCHEDULE(start...) DELTA GROW  -> mỗi vòng: status, số cận trong core, số operation trong core, giây.
Giả định: start_i nằm trong S_i ± delta_i. UNSAT thì chỉ nới các cận có mặt trong core thêm GROW rồi giải tiếp
(cùng solver, giữ mệnh đề đã học)."""
import sys, time
from pysat.formula import CNF
from pysat.solvers import Cadical195
cnf, mp, sch, delta, grow = sys.argv[1], sys.argv[2], [int(x) for x in open(sys.argv[3])], int(sys.argv[4]), int(sys.argv[5])
W = [tuple(map(int, l.split())) for l in open(mp)]
n = len(W); L, U = [delta] * n, [delta] * n
s = Cadical195(bootstrap_with=CNF(from_file=cnf)); t0 = time.time(); total_ops = set()
for r in range(200):
    lit = {}
    for i, (es, ls, b) in enumerate(W):
        a = sch[i] - L[i] - 1      # start_i > a
        if a >= ls: lit[None] = 1
        if es <= a < ls: lit[-(b + a - es)] = (i, 0)
        a = sch[i] + U[i]          # start_i <= a
        if es <= a < ls: lit[b + a - es] = (i, 1)
    t1 = time.time(); ok = s.solve(assumptions=list(lit)); dt = time.time() - t1
    if ok:
        print(f"round {r} SAT {dt:.2f}s total {time.time() - t0:.2f}s", flush=True); break
    c = [lit[x] for x in (s.get_core() or [])]
    ops = {i for i, _ in c}; total_ops |= ops
    print(f"round {r} UNSAT {dt:.2f}s bounds {len(c)}/{len(lit)} ops {len(ops)}/{n} left {sum(d == 0 for _, d in c)} total {time.time() - t0:.2f}s", flush=True)
    if not c: print("UNSAT toàn vùng gốc"); break
    if grow <= 0: break
    for i, d in c:
        if d: U[i] += grow
        else: L[i] += grow
