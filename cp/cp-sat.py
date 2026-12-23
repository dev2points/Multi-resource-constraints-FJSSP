#!/usr/bin/env python3
"""
Mô hình Constraint Programming (CP) cho RCFJSSP theo bài báo:
Kasapidis, Paraskevopoulos, Mourtos, Repoussis (EJOR 2025)
"A unified solution framework for flexible job shop scheduling problems
 with multiple resource constraints".

Triển khai bằng Google OR-Tools CP-SAT (`ortools.sat.python.cp_model`):
  - Biến interval cho từng operation và optional interval cho từng mode (alternative).
  - Ràng buộc precedence trong từng job.
  - No-overlap trên từng máy.
  - Family G (Tools): AddCumulative.
  - Family H (Utilities): AddCumulative (trên optional mode intervals).
  - Family I (Machine Buffers & Blocking - LCB): AddCumulative với dung lượng
    (y_k + 1) gồm cả processing intervals và buffer-waiting intervals [e_i, s_j).
    (Chính xác tương đương điều kiện: khi máy bận thì mức đệm <= y_k.)
  - Non-renewable resources (>= 0) & WIP buffers (<= W_z): AddReservoirConstraint.

Xuất lịch JSON tương thích trực tiếp với `checker.py`.

Ví dụ sử dụng:
    /home/ap/Research/venv/bin/python cp/cp.py Experiment/lcbrtu_0.fjs \\
        --workers 4 --time-limit 60 --schedule-output cp/out.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ortools.sat.python import cp_model


# ==============================================================================
# 1. CẤU TRÚC DỮ LIỆU & PARSER (.fjs)
# ==============================================================================

@dataclass
class Mode:
    machine: int
    pt: int
    utils: Dict[int, int] = field(default_factory=dict)


@dataclass
class OpData:
    op_id: int
    job_id: int
    pos: int
    tool: int
    modes: List[Mode] = field(default_factory=list)
    p_min: int = 0
    p_max: int = 0
    pred: Optional[int] = None
    succ: Optional[int] = None


@dataclass
class JobData:
    job_id: int
    req: Dict[int, int] = field(default_factory=dict)
    prod: Dict[int, int] = field(default_factory=dict)
    ops: List[int] = field(default_factory=list)

    @property
    def first_op(self) -> int:
        return self.ops[0]

    @property
    def last_op(self) -> int:
        return self.ops[-1]


@dataclass
class ArbRes:
    wip_buf: int
    init: int
    max_cap: int


@dataclass
class Instance:
    n_jobs: int
    n_mach: int
    flexibility: float
    n_util: int
    n_tool: int
    n_wip: int
    n_arb: int
    mbuf: List[int]
    ucap: Dict[int, int]
    tcap: Dict[int, int]
    wcap: Dict[int, int]
    arb: Dict[int, ArbRes]
    jobs: List[JobData]
    ops: List[OpData]
    machines: List[int]
    mach_ops: Dict[int, List[int]]
    edges: List[Tuple[int, int]]


def _detect_scale(vals: List[float]) -> int:
    scale = 1
    for v in vals:
        while abs(v * scale - round(v * scale)) > 1e-7 and scale < 1_000_000:
            scale *= 10
    return scale


def _to_int(v: float, scale: int) -> int:
    return int(round(v * scale))


def parse_fjs(path: str) -> Instance:
    toks = Path(path).read_text(encoding="utf-8").split()
    p = 0

    def nxt() -> float:
        nonlocal p
        v = float(toks[p])
        p += 1
        return v

    n_jobs = int(nxt())
    n_mach = int(nxt())
    flex = nxt()
    n_util = int(nxt())
    n_tool = int(nxt())
    n_wip = int(nxt())
    n_arb = int(nxt())
    _seed1 = nxt()
    _seed2 = nxt()

    mbuf = [int(nxt()) for _ in range(n_mach)]

    raw_ucap: Dict[int, float] = {}
    util_vals: List[float] = []
    res_vals: List[float] = []

    for _ in range(n_util):
        uid = int(nxt())
        v = nxt()
        raw_ucap[uid] = v
        util_vals.append(v)

    tcap: Dict[int, int] = {}
    for _ in range(n_tool):
        tid = int(nxt())
        tcap[tid] = int(nxt())

    raw_wcap: Dict[int, float] = {}
    for _ in range(n_wip):
        wid = int(nxt())
        v = nxt()
        raw_wcap[wid] = v
        res_vals.append(v)

    raw_arb: Dict[int, Tuple[int, float, float]] = {}
    for _ in range(n_arb):
        rid = int(nxt())
        bid = int(nxt())
        init = nxt()
        mc = nxt()
        raw_arb[rid] = (bid, init, mc)
        res_vals.extend([init, mc])

    raw_jobs = []
    for _ in range(n_jobs):
        n_req = int(nxt())
        req: Dict[int, float] = {}
        for _ in range(n_req):
            r = int(nxt())
            v = nxt()
            req[r] = v
            res_vals.append(v)
        n_prod = int(nxt())
        prod: Dict[int, float] = {}
        for _ in range(n_prod):
            r = int(nxt())
            v = nxt()
            prod[r] = v
            res_vals.append(v)
        n_ops = int(nxt())
        raw_ops = []
        for _ in range(n_ops):
            t = int(nxt())
            tool = 0 if t <= 0 else t
            nm = int(nxt())
            modes = []
            for _ in range(nm):
                mid = int(nxt())
                pt = int(nxt())
                us: Dict[int, float] = {}
                for _ in range(n_util):
                    uid = int(nxt())
                    uv = nxt()
                    us[uid] = uv
                    util_vals.append(uv)
                modes.append((mid, pt, us))
            raw_ops.append((tool, modes))
        raw_jobs.append((req, prod, raw_ops))

    u_scale = _detect_scale(util_vals)
    r_scale = _detect_scale(res_vals)

    ucap = {uid: _to_int(v, u_scale) for uid, v in raw_ucap.items()}
    wcap = {wid: _to_int(v, r_scale) for wid, v in raw_wcap.items()}
    arb = {
        rid: ArbRes(buf, _to_int(init, r_scale), _to_int(mc, r_scale))
        for rid, (buf, init, mc) in raw_arb.items()
    }

    machines = list(range(1, n_mach + 1))
    mach_ops: Dict[int, List[int]] = {k: [] for k in machines}
    jobs: List[JobData] = []
    ops: List[OpData] = []
    edges: List[Tuple[int, int]] = []

    for jx, (req, prod, raw_ops) in enumerate(raw_jobs):
        jd = JobData(
            job_id=jx,
            req={r: _to_int(v, r_scale) for r, v in req.items()},
            prod={r: _to_int(v, r_scale) for r, v in prod.items()},
        )
        for ox, (tool, modes) in enumerate(raw_ops):
            op_id = len(ops)
            od_modes = []
            for mid, pt, us in modes:
                od_modes.append(
                    Mode(
                        machine=mid,
                        pt=pt,
                        utils={uid: _to_int(uv, u_scale) for uid, uv in us.items()},
                    )
                )
                mach_ops[mid].append(op_id)
            pts = [m.pt for m in od_modes]
            od = OpData(
                op_id=op_id,
                job_id=jx,
                pos=ox,
                tool=tool,
                modes=od_modes,
                p_min=min(pts),
                p_max=max(pts),
            )
            jd.ops.append(op_id)
            ops.append(od)
        for a in range(len(jd.ops) - 1):
            u, v = jd.ops[a], jd.ops[a + 1]
            ops[u].succ = v
            ops[v].pred = u
            edges.append((u, v))
        jobs.append(jd)

    return Instance(
        n_jobs=n_jobs,
        n_mach=n_mach,
        flexibility=flex,
        n_util=n_util,
        n_tool=n_tool,
        n_wip=n_wip,
        n_arb=n_arb,
        mbuf=mbuf,
        ucap=ucap,
        tcap=tcap,
        wcap=wcap,
        arb=arb,
        jobs=jobs,
        ops=ops,
        machines=machines,
        mach_ops=mach_ops,
        edges=edges,
    )


# ==============================================================================
# 2. CẬN TRÊN / CẬN DƯỚI CƠ SỞ
# ==============================================================================

def compute_base_bounds(inst: Instance) -> Tuple[int, int]:
    max_chain = 0
    sum_pmin = 0
    sum_pmax = 0
    for j in inst.jobs:
        ch = sum(inst.ops[i].p_min for i in j.ops)
        max_chain = max(max_chain, ch)
        sum_pmin += ch
        sum_pmax += sum(inst.ops[i].p_max for i in j.ops)
    avg_lb = math.ceil(sum_pmin / inst.n_mach) if inst.n_mach > 0 else 0
    lb = max(max_chain, avg_lb)
    # Horizon an toàn (nếu không truyền --horizon / --ub)
    ub = sum_pmax * 2
    return lb, ub


# ==============================================================================
# 3. MÔ HÌNH CP-SAT (KASAPIDIS ET AL., EJOR 2025)
# ==============================================================================

def build_and_solve_cp(
    inst: Instance,
    horizon: Optional[int],
    time_limit: float,
    workers: int,
    rules: Dict[str, bool],
    log_progress: bool = False,
) -> Tuple[str, Optional[int], Optional[float], Optional[Dict[int, Tuple[int, int, int]]], float]:
    base_lb, default_ub = compute_base_bounds(inst)
    H = horizon if horizon is not None else default_ub

    model = cp_model.CpModel()

    # -- Biến chính cho từng operation & mode (alternative) --
    s_var: Dict[int, cp_model.IntVar] = {}
    e_var: Dict[int, cp_model.IntVar] = {}
    d_var: Dict[int, cp_model.IntVar] = {}
    op_itv: Dict[int, cp_model.IntervalVar] = {}
    pres: Dict[Tuple[int, int], cp_model.BoolVar] = {}
    mode_itv: Dict[Tuple[int, int], cp_model.IntervalVar] = {}

    for o in inst.ops:
        i = o.op_id
        s_var[i] = model.NewIntVar(0, H, f"s_{i}")
        e_var[i] = model.NewIntVar(0, H, f"e_{i}")
        d_var[i] = model.NewIntVar(o.p_min, o.p_max, f"d_{i}")
        op_itv[i] = model.NewIntervalVar(s_var[i], d_var[i], e_var[i], f"op_{i}")

        alt_lits = []
        for md in o.modes:
            k = md.machine
            lit = model.NewBoolVar(f"m_{i}_{k}")
            pres[(i, k)] = lit
            mode_itv[(i, k)] = model.NewOptionalIntervalVar(
                s_var[i], md.pt, e_var[i], lit, f"mi_{i}_{k}"
            )
            alt_lits.append(lit)
        # Alternative constraint: đúng 1 mode được chọn
        model.AddExactlyOne(alt_lits)

    # -- Ràng buộc thứ tự (precedence) trong từng job --
    for i, j in inst.edges:
        model.Add(s_var[j] >= e_var[i])

    # -- Hàm mục tiêu: Minimize Cmax --
    cmax = model.NewIntVar(base_lb, H, "Cmax")
    for j in inst.jobs:
        model.Add(cmax >= e_var[j.last_op])
    model.Minimize(cmax)

    # -- Không chồng lấp trên từng máy (NoOverlap) --
    for k in inst.machines:
        itvs = [mode_itv[(i, k)] for i in inst.mach_ops[k]]
        if len(itvs) >= 2:
            model.AddNoOverlap(itvs)

    # -- Family G: Tools Capacity (Cumulative) --
    if rules.get("tools", True) and inst.n_tool > 0:
        for r, cap in inst.tcap.items():
            grp = [o.op_id for o in inst.ops if o.tool == r]
            if min(len(grp), inst.n_mach) > cap:
                model.AddCumulative(
                    [op_itv[i] for i in grp],
                    [1] * len(grp),
                    cap,
                )

    # -- Family H: Utilities Capacity (Cumulative trên optional mode intervals) --
    if rules.get("utilities", True) and inst.n_util > 0:
        for r, cap in inst.ucap.items():
            u_itvs = []
            u_dems = []
            worst = 0
            for k in inst.machines:
                mx = 0
                for i in inst.mach_ops[k]:
                    for md in inst.ops[i].modes:
                        if md.machine == k:
                            val = md.utils.get(r, 0)
                            if val > 0:
                                u_itvs.append(mode_itv[(i, k)])
                                u_dems.append(val)
                                if val > mx:
                                    mx = val
                            break
                worst += mx
            if u_itvs and worst > cap:
                model.AddCumulative(u_itvs, u_dems, cap)

    # -- Family I: Machine Buffers & Blocking (LCB) --
    # Dùng AddCumulative với capacity = y_k + 1:
    #   + processing interval của máy k tiêu thụ 1 đơn vị trong [s_i, e_i)
    #   + buffer-waiting interval của op i (có succ j) tiêu thụ 1 đơn vị trong [e_i, s_j)
    # Tương đương chính xác với: tại mọi t, nếu máy k đang bận thì số op chờ <= y_k.
    if rules.get("machine_buffers", True):
        for k in inst.machines:
            yk = inst.mbuf[k - 1]
            ok = inst.mach_ops[k]
            if not ok:
                continue
            buf_itvs = []
            for i in ok:
                j = inst.ops[i].succ
                if j is None:
                    continue
                wait = model.NewIntVar(0, H, f"bw_{i}_{k}")
                model.Add(wait == s_var[j] - e_var[i])
                buf_itvs.append(
                    model.NewOptionalIntervalVar(
                        e_var[i], wait, s_var[j], pres[(i, k)], f"bi_{i}_{k}"
                    )
                )
            if len(buf_itvs) > yk:
                proc_itvs = [mode_itv[(i, k)] for i in ok]
                all_itvs = proc_itvs + buf_itvs
                model.AddCumulative(all_itvs, [1] * len(all_itvs), yk + 1)

    # -- Non-renewable resources (>= 0) & WIP Buffers (<= W_z) --
    if rules.get("resources", True) and inst.n_arb > 0:
        # 1) Từng tài nguyên không tái tạo: tồn kho >= 0 tại mọi thời điểm
        for r, ar in inst.arb.items():
            times: List[cp_model.LinearExprT] = [0]
            changes: List[int] = [ar.init]
            max_lvl = ar.init
            has_event = False
            for j in inst.jobs:
                c = j.req.get(r, 0)
                if c > 0:
                    times.append(s_var[j.first_op])
                    changes.append(-c)
                    has_event = True
                p_val = j.prod.get(r, 0)
                if p_val > 0:
                    times.append(e_var[j.last_op])
                    changes.append(p_val)
                    max_lvl += p_val
                    has_event = True
            if has_event:
                model.AddReservoirConstraint(times, changes, 0, max_lvl)

        # 2) Từng kho WIP z: tổng tồn kho các tài nguyên thuộc z <= W_z
        for z, wz in inst.wcap.items():
            res_in_z = [r for r, ar in inst.arb.items() if ar.wip_buf == z]
            if not res_in_z:
                continue
            init_z = sum(inst.arb[r].init for r in res_in_z)
            times = [0]
            changes = [init_z]
            has_event = False
            for j in inst.jobs:
                cw = sum(j.req.get(r, 0) for r in res_in_z)
                pw = sum(j.prod.get(r, 0) for r in res_in_z)
                if cw > 0:
                    times.append(s_var[j.first_op])
                    changes.append(-cw)
                    has_event = True
                if pw > 0:
                    times.append(e_var[j.last_op])
                    changes.append(pw)
                    has_event = True
            if has_event:
                model.AddReservoirConstraint(times, changes, 0, wz)

    # -- Giải bằng CP-SAT --
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit)
    solver.parameters.num_search_workers = max(1, int(workers))
    solver.parameters.log_search_progress = bool(log_progress)

    t0 = time.perf_counter()
    status = solver.Solve(model)
    elapsed = time.perf_counter() - t0
    status_name = solver.StatusName(status)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        best_cmax = int(round(solver.ObjectiveValue()))
        best_lb = float(solver.BestObjectiveBound())
        sched: Dict[int, Tuple[int, int, int]] = {}
        for o in inst.ops:
            i = o.op_id
            chosen_k = -1
            for md in o.modes:
                if solver.BooleanValue(pres[(i, md.machine)]):
                    chosen_k = md.machine
                    break
            st = int(solver.Value(s_var[i]))
            en = int(solver.Value(e_var[i]))
            sched[i] = (chosen_k, st, en)
        return status_name, best_cmax, best_lb, sched, elapsed

    best_lb = float(solver.BestObjectiveBound()) if status != cp_model.INFEASIBLE else None
    return status_name, None, best_lb, None, elapsed


def export_schedule_json(
    inst: Instance,
    sched: Dict[int, Tuple[int, int, int]],
    rules: Dict[str, bool],
    out_path: str,
) -> None:
    p = Path(out_path)
    if p.parent:
        p.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path + ".tmp"
    payload = {
        "rules": {
            "tools": bool(rules.get("tools", True)),
            "utilities": bool(rules.get("utilities", True)),
            "machine_buffers": bool(rules.get("machine_buffers", True)),
            "resources": bool(rules.get("resources", True)),
        },
        "schedule": {
            f"J{j.job_id + 1}.O{ox + 1}": [sched[op_id][0], sched[op_id][1], sched[op_id][2]]
            for j in inst.jobs
            for ox, op_id in enumerate(j.ops)
        },
    }
    Path(tmp_path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, out_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Mô hình CP-SAT (OR-Tools) cho RCFJSSP theo Kasapidis et al. (EJOR 2025)"
    )
    parser.add_argument("instance", help="Đường dẫn file instance (.fjs)")
    parser.add_argument("--horizon", "--ub", dest="horizon", type=int, default=None,
                        help="Cận trên horizon H (mặc định: 2 * sum(p_max))")
    parser.add_argument("--workers", "--threads", dest="workers", type=int, default=4,
                        help="Số worker threads cho CP-SAT (mặc định: 4)")
    parser.add_argument("--time-limit", type=float, default=1800.0,
                        help="Giới hạn thời gian giải, giây (mặc định: 1800)")
    parser.add_argument("--schedule-output", type=str, default=None,
                        help="Ghi lịch nghiệm ra file JSON (tương thích checker.py)")
    parser.add_argument("--log-progress", action="store_true",
                        help="In log tìm kiếm nội bộ của CP-SAT")
    parser.add_argument("--no-tools", action="store_true")
    parser.add_argument("--no-utilities", action="store_true")
    parser.add_argument("--no-machine-buffers", action="store_true")
    parser.add_argument("--no-resources", action="store_true")
    args = parser.parse_args()

    rules = {
        "tools": not args.no_tools,
        "utilities": not args.no_utilities,
        "machine_buffers": not args.no_machine_buffers,
        "resources": not args.no_resources,
    }

    inst = parse_fjs(args.instance)
    base_lb, default_ub = compute_base_bounds(inst)
    H = args.horizon if args.horizon is not None else default_ub

    print(
        f"[INST] {args.instance}: {inst.n_jobs} jobs, {len(inst.ops)} ops, "
        f"{inst.n_mach} machines, {inst.n_tool} tools, {inst.n_util} utils, "
        f"{inst.n_wip} wip, {inst.n_arb} resources\n"
        f"Solver          : OR-Tools CP-SAT\n"
        f"Initial bounds  : [LB_base={base_lb}, H={H}]\n"
        f"Workers         : {args.workers}\n"
        f"Time limit      : {args.time_limit}s",
        flush=True,
    )

    status, cmax, lb, sched, elapsed = build_and_solve_cp(
        inst,
        horizon=args.horizon,
        time_limit=args.time_limit,
        workers=args.workers,
        rules=rules,
        log_progress=args.log_progress,
    )

    if cmax is not None and sched is not None:
        lb_val = lb if lb is not None else 0.0
        gap = ((cmax - lb_val) / lb_val * 100.0) if lb_val > 0 else 0.0
        optimal = status == "OPTIMAL"
        print(
            f"[RESULT] STATUS={status} | Cmax={cmax} | LB={lb_val:.2f} | "
            f"OPTIMAL={'true' if optimal else 'false'} | gap={gap:.2f}% | elapsed={elapsed:.2f}s"
        )
        if args.schedule_output:
            export_schedule_json(inst, sched, rules, args.schedule_output)
            print(f"[OUT] Saved best schedule to {args.schedule_output}")
    else:
        print(f"[RESULT] STATUS={status} | LB={lb} | elapsed={elapsed:.2f}s")
        sys.exit(1 if status == "INVALID" else 0)


if __name__ == "__main__":
    main()
