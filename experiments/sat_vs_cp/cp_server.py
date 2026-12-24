#!/usr/bin/env python3
"""Giải bài toán con của SAT-LNS bằng CP Optimizer (1 worker), cùng cửa sổ với SAT.

Chế độ server:  cp_server.py INSTANCE [--hint]          (đọc yêu cầu từ stdin)
Chế độ replay:  cp_server.py INSTANCE [--hint] --replay DUMP [--limit S] [--jobs N]

Một dòng yêu cầu: H limit seed, rồi ES LS EF LF của mọi operation, rồi (máy, start,
end) của lịch hiện tại. Trả về: status giây_tổng giây_solver cmax [máy start end]...
status: 10 = có lịch, 20 = vùng rỗng, 0 = hết giờ hoặc bị ngắt.
"""
import argparse, os, sys, threading, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cp"))
import cp as cp_mod  # noqa: E402
from docplex.cp.model import CpoModel  # noqa: E402
from docplex.cp.solver.solver import CpoSolver  # noqa: E402

RULES = dict(tools=True, utilities=True, machine_buffers=True, resources=True)
EXE = os.environ.get("CPO_EXE", r"D:\cpoptimizer\bin\x64_win64\cpoptimizer.exe")


CpoModel.minimize = lambda self, cmax: cmax <= HORIZON.value  # xem build()
HORIZON = threading.local()


class Sub:
    def __init__(self, line, n):
        t = line.split()
        self.H, self.limit, self.seed = int(t[0]), float(t[1]), int(t[2])
        v = list(map(int, t[3:]))
        self.forbid = self.prec = self.mprec = ()
        rest = v[7 * n:]
        if rest:  # vùng ALNS: ba danh sách, mỗi danh sách có số phần tử đứng trước
            got = []
            for w in (2, 2, 3):
                k = rest[0]; got.append([tuple(rest[1 + w * q:1 + w * q + w]) for q in range(k)])
                rest = rest[1 + w * k:]
            assert not rest
            self.forbid, self.prec, self.mprec = got
        self.ES, self.LS, self.EF, self.LF = (v[a * n:(a + 1) * n] for a in range(4))
        self.sched = [tuple(v[4 * n + 3 * i:4 * n + 3 * i + 3]) for i in range(n)]


def build(inst, s, hint):
    # Bài toán quyết định như SAT: thay mục tiêu bằng ràng buộc Cmax <= H.
    HORIZON.value = s.H
    mdl, op, mode = cp_mod.build_cp_model(inst, s.H, RULES)
    for o in inst.ops:
        i = o.op_id
        for iv in [op[i]] + [mode[(i, m.machine)] for m in o.modes]:
            iv.set_start((s.ES[i], s.LS[i])); iv.set_end((s.EF[i], s.LF[i]))
    for i, k in s.forbid:
        mdl.add(mdl.presence_of(mode[(i, k)]) == 0)
    for i, j in s.prec:
        mdl.add(mdl.end_before_start(op[i], op[j]))
    for i, j, k in s.mprec:
        mdl.add(mdl.end_before_start(mode[(i, k)], mode[(j, k)]))
    if hint:
        st = mdl.create_empty_solution()
        for o in inst.ops:
            i = o.op_id; k, a, b = s.sched[i]
            if s.ES[i] <= a <= s.LS[i] and s.EF[i] <= b <= s.LF[i]:
                st.add_interval_var_solution(op[i], presence=True, start=a, end=b)
            for m in o.modes:
                st.add_interval_var_solution(mode[(i, m.machine)], presence=(m.machine == k))
        mdl.set_starting_point(st)
    return mdl, mode


class Runner:
    def __init__(self, inst, hint):
        self.inst, self.hint, self.solver, self.killed = inst, hint, None, False
        self.lock = threading.Lock()

    def abort(self):
        with self.lock:
            self.killed = True
            p = getattr(getattr(self.solver, "agent", None), "process", None)
            if p is not None:
                p.kill()

    def solve(self, s, limit=None):
        t0 = time.perf_counter()
        limit = limit or s.limit
        mdl, mode = build(self.inst, s, self.hint)
        left = limit if SOLVER_ONLY else max(0.05, limit - (time.perf_counter() - t0))
        st, inner, sol = 0, 0.0, None
        try:
            sv = CpoSolver(mdl, execfile=EXE, TimeLimit=left, Workers=1, SolutionLimit=1,
                           RandomSeed=s.seed % 1000000, LogVerbosity="Quiet", trace_log=False)
            with self.lock:
                self.solver = sv
                if self.killed:
                    raise RuntimeError("aborted")
            sol = sv.solve()
            inner = float(sol.get_solver_infos().get_solve_time() or 0.0)
            status = sol.get_solve_status()
            st = 10 if sol.is_solution() else 20 if status == "Infeasible" else 0
        except Exception as e:
            if not self.killed:
                print("CP error:", repr(e), file=sys.stderr, flush=True)
        finally:
            with self.lock:
                self.solver, self.killed = None, False
        out = []
        if st == 10:
            for o in self.inst.ops:
                for m in o.modes:
                    v = sol.get_var_solution(mode[(o.op_id, m.machine)])
                    if v is not None and v.is_present():
                        out.append((m.machine, int(v.get_start()), int(v.get_end()))); break
        return st, time.perf_counter() - t0, inner, max((x[2] for x in out), default=0), out


SOLVER_ONLY = "--solver-only" in sys.argv  # giới hạn chỉ tính thời gian solver
_INST = {}


def replay_one(path, hint, s, limit):
    inst = _INST.get(path) or _INST.setdefault(path, cp_mod.parse_fjs(path))
    return Runner(inst, hint).solve(s, limit)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("instance"); ap.add_argument("--hint", action="store_true")
    ap.add_argument("--solver-only", action="store_true"); ap.add_argument("--replay"); ap.add_argument("--limit", type=float)
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    inst = cp_mod.parse_fjs(a.instance); n = len(inst.ops)

    if a.replay:
        subs = [Sub(l, n) for l in open(a.replay) if l.strip()]
        with ProcessPoolExecutor(a.jobs) as ex:
            k = len(subs)
            for q, r in enumerate(ex.map(replay_one, [a.instance] * k, [a.hint] * k, subs, [a.limit] * k)):
                print(q, r[0], f"{r[1]:.3f} {r[2]:.3f}", r[3], flush=True)
        return

    run = Runner(inst, a.hint); cond = threading.Condition(); box = []; busy = [False]

    def reader():
        for line in sys.stdin:
            if line.startswith("A"):
                if busy[0]:
                    run.abort()
            else:
                with cond:
                    box.append(line); busy[0] = True; cond.notify()
        os._exit(0)

    threading.Thread(target=reader, daemon=True).start()
    while True:
        with cond:
            while not box:
                cond.wait()
            line = box.pop()
        st, sec, inner, cmax, out = run.solve(Sub(line, n))
        busy[0] = False
        flat = " ".join(f"{k} {x} {y}" for k, x, y in out)
        sys.stdout.write(f"{st} {sec:.3f} {inner:.3f} {cmax} {flat}\n"); sys.stdout.flush()


if __name__ == "__main__":
    main()
