#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SAT Encoding Solver cho bài toán RCFJSSP
(Resource-Constrained Flexible Job Shop Scheduling Problem)

Triển khai đầy đủ và chính xác theo đặc tả trong `encoding.tex`:
  - Mục 2: Tiền xử lý (lọc Tools/Utilities, chuẩn hoá GCD, lặp time-window & stock preprocessing)
  - Mục 3: Biến mệnh đề (s, x, f, xf, m, e, a, b, busy)
  - Mục 4: Các bộ ràng buộc CNF
      * Liên kết start/finish (Cách 2: m_{i,k} -> (xf_{i,t+p_{i,k}} <-> x_{i,t}))
      * Ordering (x, s, xf, f)
      * Mode Selection (EXACTLYONE)
      * Precedence (x_{j,t} -> xf_{i,t})
      * Active state (biểu diễn 1 chiều tăng propagation)
      * Machine No-Overlap (Cách 2: AMO ladder trên a_{i,k,t})
      * Family G: Tools Capacity (sequential counter)
      * Family H: Utilities Capacity (Cách 1: PB mã hoá BDD)
      * Family I: Machine Buffers & Blocking (Cách 1: busy + totalizer)
      * Non-Renewable Resources & WIP Buffers (PB mã hoá BDD + chuẩn hoá GCD)
  - Mục 5: Transitive closure & incremental makespan assumptions
  - Mục 6: Tính LB và heuristic tìm UB (với right-shift repair) trong time budget
  - Mục 7: Các chiến lược tìm kiếm `tighten`, `hybrid`, `hybridg`

Yêu cầu: python-sat (`pysat`). Trên máy có thể chạy bằng `py -3.14 main.py ...`
"""

import argparse
import json
import math
import os
import random
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from pysat.card import CardEnc, EncType as CardEncType, ITotalizer
from pysat.formula import CNF, IDPool
from pysat.solvers import Solver


# ==============================================================================
# 1. CẤU TRÚC DỮ LIỆU & PARSER (.fjs)
# ==============================================================================

@dataclass
class OpData:
    op_id: int
    job_id: int
    pos: int
    tool: Optional[int]
    modes: Dict[int, Tuple[int, Dict[int, int]]]  # machine -> (pt, {util_id: use})
    p_min: int
    pred: Optional[int] = None
    succ: Optional[int] = None


@dataclass
class JobData:
    job_id: int
    req: Dict[int, int]
    prod: Dict[int, int]
    ops: List[int]  # global op_ids in precedence order

    @property
    def first_op(self) -> int:
        return self.ops[0]

    @property
    def last_op(self) -> int:
        return self.ops[-1]


@dataclass
class Instance:
    n_jobs: int
    n_mach: int
    flexibility: float
    n_util: int
    n_tool: int
    n_wip: int
    n_arb: int
    mbuf: List[int]                          # 0-indexed: mbuf[k - 1]
    ucap: Dict[int, int]                     # util_id -> cap
    tcap: Dict[int, int]                     # tool_id -> cap
    wcap: Dict[int, int]                     # wip_id -> cap
    arb: Dict[int, Tuple[int, int, int]]     # res_id -> (wip_buf_id, init, max_cap)
    jobs: List[JobData]
    ops: List[OpData]
    machines: List[int]                      # 1..n_mach
    mach_ops: Dict[int, List[int]]           # machine_id -> list of op_ids
    edges: List[Tuple[int, int]]             # (pred_op, succ_op)


def _to_scaled_int(val: float, scale: int) -> int:
    return int(round(val * scale))


def _detect_scale(values: Sequence[float]) -> int:
    scale = 1
    for v in values:
        while abs(v * scale - round(v * scale)) > 1e-7 and scale < 10**6:
            scale *= 10
    return scale


def parse_fjs(path: str) -> Instance:
    with open(path, 'r', encoding='utf-8') as f:
        toks = f.read().split()
    p = 0

    def nxt() -> float:
        nonlocal p
        v = float(toks[p])
        p += 1
        return v

    n_jobs = int(nxt())
    n_mach = int(nxt())
    flexibility = nxt()
    n_util = int(nxt())
    n_tool = int(nxt())
    n_wip = int(nxt())
    n_arb = int(nxt())
    nxt()  # seed1
    nxt()  # seed2

    mbuf = [int(nxt()) for _ in range(n_mach)]

    raw_ucap: Dict[int, float] = {}
    for _ in range(n_util):
        uid = int(nxt())
        raw_ucap[uid] = nxt()

    tcap: Dict[int, int] = {}
    for _ in range(n_tool):
        tid = int(nxt())
        tcap[tid] = int(nxt())

    raw_wcap: Dict[int, float] = {}
    for _ in range(n_wip):
        wid = int(nxt())
        raw_wcap[wid] = nxt()

    raw_arb: Dict[int, Tuple[int, float, float]] = {}
    for _ in range(n_arb):
        rid = int(nxt())
        bid = int(nxt())
        init = nxt()
        max_cap = nxt()
        raw_arb[rid] = (bid, init, max_cap)

    raw_jobs = []
    util_vals: List[float] = list(raw_ucap.values())
    res_vals: List[float] = list(raw_wcap.values())
    for _, init, max_cap in raw_arb.values():
        res_vals.append(init)
        res_vals.append(max_cap)

    for _ in range(n_jobs):
        req: Dict[int, float] = {}
        for _ in range(int(nxt())):
            r = int(nxt())
            val = nxt()
            req[r] = val
            res_vals.append(val)
        prod: Dict[int, float] = {}
        for _ in range(int(nxt())):
            r = int(nxt())
            val = nxt()
            prod[r] = val
            res_vals.append(val)
        raw_ops = []
        for _ in range(int(nxt())):
            t = int(nxt())
            nm = int(nxt())
            modes: Dict[int, Tuple[int, Dict[int, float]]] = {}
            for _ in range(nm):
                mid = int(nxt())
                pt = int(nxt())
                us: Dict[int, float] = {}
                for _ in range(n_util):
                    uid = int(nxt())
                    uv = nxt()
                    us[uid] = uv
                    util_vals.append(uv)
                modes[mid] = (pt, us)
            raw_ops.append((None if t <= 0 else t, modes))
        raw_jobs.append((req, prod, raw_ops))

    u_scale = _detect_scale(util_vals)
    r_scale = _detect_scale(res_vals)

    ucap = {uid: _to_scaled_int(v, u_scale) for uid, v in raw_ucap.items()}
    wcap = {wid: _to_scaled_int(v, r_scale) for wid, v in raw_wcap.items()}
    arb = {
        rid: (bid, _to_scaled_int(init, r_scale), _to_scaled_int(max_cap, r_scale))
        for rid, (bid, init, max_cap) in raw_arb.items()
    }

    jobs: List[JobData] = []
    ops: List[OpData] = []
    edges: List[Tuple[int, int]] = []
    machines = list(range(1, n_mach + 1))
    mach_ops: Dict[int, List[int]] = {k: [] for k in machines}

    for jx, (raw_req, raw_prod, raw_ops) in enumerate(raw_jobs):
        req = {r: _to_scaled_int(v, r_scale) for r, v in raw_req.items()}
        prod = {r: _to_scaled_int(v, r_scale) for r, v in raw_prod.items()}
        job_op_ids: List[int] = []
        for ox, (tool, raw_modes) in enumerate(raw_ops):
            op_id = len(ops)
            modes: Dict[int, Tuple[int, Dict[int, int]]] = {}
            for k, (pt, raw_us) in raw_modes.items():
                us = {uid: _to_scaled_int(uv, u_scale) for uid, uv in raw_us.items()}
                modes[k] = (pt, us)
                mach_ops[k].append(op_id)
            p_min = min(pt for pt, _ in modes.values())
            ops.append(OpData(op_id=op_id, job_id=jx, pos=ox, tool=tool, modes=modes, p_min=p_min))
            job_op_ids.append(op_id)
        for a in range(len(job_op_ids) - 1):
            u, v = job_op_ids[a], job_op_ids[a + 1]
            ops[u].succ = v
            ops[v].pred = u
            edges.append((u, v))
        jobs.append(JobData(job_id=jx, req=req, prod=prod, ops=job_op_ids))

    return Instance(
        n_jobs=n_jobs,
        n_mach=n_mach,
        flexibility=flexibility,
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
# 2. MỤC 2: TIỀN XỬ LÝ (FILTERING, GCD, TIME-WINDOW & STOCK PREPROCESSING)
# ==============================================================================

def active_tools(inst: Instance, rules: Dict[str, bool]) -> List[int]:
    """Mục 2.1: bỏ qua tool r nếu min(|{i | T_i = r}|, m) <= T_bar_r."""
    if not rules.get('tools', True) or not inst.n_tool:
        return []
    keep = []
    for r, cap in inst.tcap.items():
        cnt = sum(1 for o in inst.ops if o.tool == r)
        if min(cnt, inst.n_mach) > cap:
            keep.append(r)
    return keep


def active_utilities(inst: Instance, rules: Dict[str, bool]) -> List[int]:
    """Mục 2.1: bỏ qua tiện ích r nếu sum_k max_{i in O_k} u_{i,k,r} <= U_bar_r."""
    if not rules.get('utilities', True) or not inst.n_util:
        return []
    keep = []
    for r, cap in inst.ucap.items():
        worst = 0
        for k in inst.machines:
            mx = 0
            for i in inst.mach_ops[k]:
                v = inst.ops[i].modes[k][1].get(r, 0)
                if v > mx:
                    mx = v
            worst += mx
        if worst > cap:
            keep.append(r)
    return keep


def gcd_normalize_pb(terms: List[Tuple[int, int]], bound: int) -> Tuple[List[Tuple[int, int]], int]:
    """
    Mục 2.1: Chuẩn hoá ràng buộc PB sum(w_i * lit_i) <= bound bằng cách chia cho GCD(weights).
    Trả về (terms_mới, bound_mới). Nếu bound < 0 thì ràng buộc vô nghiệm.
    """
    pos_terms = [(w, lit) for w, lit in terms if w > 0]
    if bound < 0 or not pos_terms:
        return pos_terms, bound
    g = 0
    for w, _ in pos_terms:
        g = math.gcd(g, w)
        if g == 1:
            break
    if g > 1:
        pos_terms = [(w // g, lit) for w, lit in pos_terms]
        bound = bound // g
    return pos_terms, bound


@dataclass
class TimeWindow:
    H: int
    ES: List[int]
    LS: List[int]
    EF: List[int]
    LF: List[int]

    def copy(self) -> 'TimeWindow':
        return TimeWindow(self.H, self.ES[:], self.LS[:], self.EF[:], self.LF[:])

    def same_as(self, other: 'TimeWindow') -> bool:
        return (
            self.ES == other.ES
            and self.LS == other.LS
            and self.EF == other.EF
            and self.LF == other.LF
        )

    @property
    def EOA(self) -> List[int]:
        return self.ES

    @property
    def LOA(self) -> List[int]:
        return self.LF


def init_window(inst: Instance, H: int) -> TimeWindow:
    n = len(inst.ops)
    ES = [0] * n
    EF = [0] * n
    LS = [H] * n
    LF = [H] * n
    for j in inst.jobs:
        last = j.last_op
        LF[last] = H
        LS[last] = H - inst.ops[last].p_min
        for i in j.ops:
            EF[i] = ES[i] + inst.ops[i].p_min
    return TimeWindow(H, ES, LS, EF, LF)


def oper_preprocess(inst: Instance, w: TimeWindow) -> Optional[TimeWindow]:
    """Mục 2.2: Lan truyền ES, LS, EF, LF theo thứ tự các operation trong từng job."""
    res = w.copy()
    for j in inst.jobs:
        ops = j.ops
        # Forward pass
        for idx, i in enumerate(ops):
            pmin = inst.ops[i].p_min
            if idx > 0:
                prev = ops[idx - 1]
                if res.EF[prev] > res.ES[i]:
                    res.ES[i] = res.EF[prev]
            if res.ES[i] + pmin > res.EF[i]:
                res.EF[i] = res.ES[i] + pmin
            if res.ES[i] > res.LS[i] or res.EF[i] > res.LF[i]:
                return None

        # Backward pass
        for idx in range(len(ops) - 1, -1, -1):
            i = ops[idx]
            pmin = inst.ops[i].p_min
            if idx < len(ops) - 1:
                nxt = ops[idx + 1]
                if res.LS[nxt] < res.LF[i]:
                    res.LF[i] = res.LS[nxt]
            if res.LF[i] - pmin < res.LS[i]:
                res.LS[i] = res.LF[i] - pmin
            if res.ES[i] > res.LS[i] or res.EF[i] > res.LF[i]:
                return None
    return res


def stock_preprocess(inst: Instance, w: TimeWindow, rules: Dict[str, bool]) -> Optional[TimeWindow]:
    """
    Mục 2.3: Thu hẹp ES của job tiêu thụ và LF của job sinh tài nguyên dựa trên stock.
    """
    if not rules.get('resources', True) or not inst.n_arb:
        return w.copy()

    res = w.copy()
    H = res.H

    for r, (_, init_amt, _) in inst.arb.items():
        producers = [(j.last_op, j.prod[r]) for j in inst.jobs if r in j.prod and j.prod[r] > 0]
        consumers = [(j.first_op, j.req[r]) for j in inst.jobs if r in j.req and j.req[r] > 0]
        if not consumers:
            continue

        # Xây dựng pmax(t) và cmin(t) bằng prefix sum
        pmax_diff = [0] * (H + 2)
        cmin_diff = [0] * (H + 2)
        for last_op, P in producers:
            ef = res.EF[last_op]
            if ef <= H:
                pmax_diff[max(0, ef)] += P
        for first_op, C in consumers:
            ls = res.LS[first_op]
            if ls <= H:
                cmin_diff[max(0, ls)] += C

        pmax = [0] * (H + 1)
        cmin = [0] * (H + 1)
        rp = 0
        rc = 0
        for t in range(H + 1):
            rp += pmax_diff[t]
            rc += cmin_diff[t]
            pmax[t] = rp
            cmin[t] = rc
            # Quy tắc 1: level(t) <= rho + pmax(t) - cmin(t) phải >= 0
            if init_amt + rp - rc < 0:
                return None

        # Tăng ES của các operation first_j tiêu thụ tài nguyên r
        for i, C in consumers:
            s = res.ES[i]
            ls = res.LS[i]
            while s < ls and init_amt + pmax[s] - C - cmin[s] < 0:
                s += 1
            if s > res.ES[i]:
                res.ES[i] = s
            if res.ES[i] > res.LS[i]:
                return None

        # Lùi LF của các operation last_j tạo tài nguyên r
        # Tại thời điểm s >= EF[i], nếu không có job này thì stock tối đa là init + pmax[s] - P - cmin[s].
        # Nếu giá trị đó < 0 thì job BẮT BUỘC phải hoàn thành trước hoặc tại s => LF[i] <= s.
        for i, P in producers:
            s = res.EF[i]
            lf = res.LF[i]
            while s < lf and init_amt + pmax[s] - P - cmin[s] >= 0:
                s += 1
            if s < res.LF[i]:
                res.LF[i] = s
            if res.EF[i] > res.LF[i]:
                return None

    return res


def preprocess_windows(inst: Instance, H: int, rules: Dict[str, bool]) -> Optional[TimeWindow]:
    """Mục 2.4: Lặp oper_preprocess và stock_preprocess đến khi hội tụ hoặc vô nghiệm."""
    w = init_window(inst, H)
    result = oper_preprocess(inst, w)
    if result is None:
        return None
    while True:
        temp = stock_preprocess(inst, result, rules)
        if temp is None:
            return None
        if result.same_as(temp):
            return result
        nxt = oper_preprocess(inst, temp)
        if nxt is None:
            return None
        result = nxt


# ==============================================================================
# 3. MÃ HOÁ PSEUDO-BOOLEAN BẰNG BDD (CÓ MEMOIZATION)
# ==============================================================================

def encode_pb_leq_bdd(
    terms: List[Tuple[int, int]],
    bound: int,
    cnf: CNF,
    vpool: IDPool,
) -> bool:
    """
    Mã hoá ràng buộc Pseudo-Boolean: sum(w_i * lit_i) <= bound bằng BDD (có memoization).
    Trả về False nếu ràng buộc chắc chắn UNSAT (vô nghiệm), True nếu mã hoá thành công.
    Không phụ thuộc gói ngoài `pypblib`.
    """
    terms, bound = gcd_normalize_pb(terms, bound)
    if bound < 0:
        return False
    if not terms:
        return True
    total = sum(w for w, _ in terms)
    if total <= bound:
        return True

    # Sắp xếp giảm dần theo trọng số giúp chia sẻ node tốt hơn
    ordered = sorted(terms, key=lambda x: -x[0])
    n = len(ordered)

    # Suffix sums để cắt tỉa sớm (tautology / conflict)
    suf = [0] * (n + 1)
    for i in range(n - 1, -1, -1):
        suf[i] = suf[i + 1] + ordered[i][0]

    # Memo table: (i, remaining_bound) -> literal biểu diễn (sum_{j>=i} w_j*lit_j <= remaining_bound)
    # Sử dụng None cho True, 0 cho False
    memo: Dict[Tuple[int, int], Optional[int]] = {}

    def build(i: int, rem: int) -> Optional[int]:
        if rem < 0:
            return 0
        if i == n or suf[i] <= rem:
            return None  # True (tautology)
        key = (i, rem)
        if key in memo:
            return memo[key]

        w, lit = ordered[i]
        # Nếu lit = False -> nhánh low: cần suf_rest <= rem
        low = build(i + 1, rem)
        # Nếu lit = True -> nhánh high: cần suf_rest <= rem - w
        high = build(i + 1, rem - w)

        if low == high:
            memo[key] = low
            return low

        # Với ràng buộc đơn điệu (tất cả w_i > 0): high luôn <= low (tức là high kéo theo low).
        # Ta chỉ cần tạo biến node z sao cho:
        #   z -> low
        #   (z & lit) -> high
        # Tương đương:
        #   if low is False (0): ~z
        #   elif low is int: ~z | low
        #   if high is False (0): ~z | ~lit
        #   elif high is int: ~z | ~lit | high
        vpool.top += 1
        z = vpool.top
        if low == 0:
            cnf.append([-z])
        elif low is not None:
            cnf.append([-z, low])
        if high == 0:
            cnf.append([-z, -lit])
        elif high is not None:
            cnf.append([-z, -lit, high])
        memo[key] = z
        return z

    root = build(0, bound)
    if root == 0:
        return False
    if root is not None:
        cnf.append([root])
    return True


# ==============================================================================
# 4. MỤC 3-5: BỘ MÃ HOÁ SAT CHO RCFJSSP
# ==============================================================================

class SATModel:
    def __init__(self, inst: Instance, window: TimeWindow, rules: Dict[str, bool]):
        self.inst = inst
        self.w = window
        self.H = window.H
        self.rules = rules
        self.cnf = CNF()
        self.vpool = IDPool()

        # Lưu map biến để decode
        self.m_vars: Dict[Tuple[int, int], int] = {}
        self.x_vars: Dict[Tuple[int, int], int] = {}
        self.s_vars: Dict[Tuple[int, int], int] = {}
        self.xf_vars: Dict[Tuple[int, int], int] = {}
        self.f_vars: Dict[Tuple[int, int], int] = {}
        self.e_vars: Dict[Tuple[int, int], int] = {}
        self.a_vars: Dict[Tuple[int, int, int], int] = {}
        self.b_vars: Dict[Tuple[int, int, int], int] = {}
        self.busy_vars: Dict[Tuple[int, int], int] = {}

        self.infeasible = False

    # --- Variable getters ---
    def _var(self, cache: dict, key: tuple) -> int:
        v = cache.get(key)
        if v is None:
            v = self.vpool.id(key)
            cache[key] = v
        return v

    def m(self, i: int, k: int) -> int:
        return self._var(self.m_vars, ('m', i, k))

    def s(self, i: int, t: int) -> int:
        return self._var(self.s_vars, ('s', i, t))

    def x(self, i: int, t: int) -> int:
        return self._var(self.x_vars, ('x', i, t))

    def f(self, i: int, t: int) -> int:
        return self._var(self.f_vars, ('f', i, t))

    def xf(self, i: int, t: int) -> int:
        return self._var(self.xf_vars, ('xf', i, t))

    def e(self, i: int, t: int) -> int:
        return self._var(self.e_vars, ('e', i, t))

    def a(self, i: int, k: int, t: int) -> int:
        return self._var(self.a_vars, ('a', i, k, t))

    def b(self, i: int, k: int, t: int) -> int:
        return self._var(self.b_vars, ('b', i, k, t))

    def busy(self, k: int, t: int) -> int:
        return self._var(self.busy_vars, ('busy', k, t))

    # --- Constant-aware literal helpers ---
    def x_lit(self, i: int, t: int):
        """Trả về False nếu t < ES[i], True nếu t >= LS[i], ngược lại literal x_{i,t}."""
        if t < self.w.ES[i]:
            return False
        if t >= self.w.LS[i]:
            return True
        return self.x(i, t)

    def xf_lit(self, i: int, t: int):
        """Trả về False nếu t < EF[i], True nếu t >= LF[i], ngược lại literal xf_{i,t}."""
        if t < self.w.EF[i]:
            return False
        if t >= self.w.LF[i]:
            return True
        return self.xf(i, t)

    def _add_clause(self, lits: List) -> bool:
        """Thêm clause có hỗ trợ hằng bool True/False. Trả về False nếu sinh clause rỗng."""
        out = []
        for lit in lits:
            if lit is True:
                return True
            if lit is False:
                continue
            out.append(lit)
        if not out:
            self.infeasible = True
            return False
        self.cnf.append(out)
        return True

    @staticmethod
    def _neg(lit):
        if lit is True:
            return False
        if lit is False:
            return True
        return -lit

    def build(self) -> bool:
        """Sinh toàn bộ ràng buộc CNF theo Mục 4 và Mục 5. Trả về False nếu UNSAT ngay khi mã hoá."""
        if not self._check_wip_feasibility():
            return False
        self._encode_ordering()
        self._encode_mode_selection()
        self._encode_start_finish_link()
        self._encode_precedence()
        self._encode_transitive_closure()
        self._encode_active_state()
        self._encode_machine_no_overlap()
        if not self._encode_tools():
            return False
        if not self._encode_utilities():
            return False
        self._encode_machine_buffers()
        if not self._encode_non_renewable_and_wip():
            return False
        return not self.infeasible

    def _check_wip_feasibility(self) -> bool:
        """Kiểm tra sớm: nếu W_z - rho0_z + sum_j CW_j < 0 thì infeasible."""
        if not self.rules.get('resources', True) or not self.inst.n_arb:
            return True
        for z, wz in self.inst.wcap.items():
            res_in_z = [r for r, (buf, _, _) in self.inst.arb.items() if buf == z]
            if not res_in_z:
                continue
            rho0_z = sum(self.inst.arb[r][1] for r in res_in_z)
            sum_cw = sum(sum(j.req.get(r, 0) for r in res_in_z) for j in self.inst.jobs)
            if wz - rho0_z + sum_cw < 0:
                self.infeasible = True
                return False
        return True

    def _encode_ordering(self) -> None:
        """Mục 4.2: Ordering cho start (x, s) và finish (xf, f)."""
        for o in self.inst.ops:
            i = o.op_id
            es, ls = self.w.ES[i], self.w.LS[i]
            ef, lf = self.w.EF[i], self.w.LF[i]

            # Start ordering
            self.cnf.append([self.x(i, ls)])
            for t in range(es, ls):
                self.cnf.append([-self.x(i, t), self.x(i, t + 1)])
            # s_{i, ES_i} <-> x_{i, ES_i}
            self.cnf.append([-self.s(i, es), self.x(i, es)])
            self.cnf.append([self.s(i, es), -self.x(i, es)])
            for t in range(es + 1, ls + 1):
                st = self.s(i, t)
                xt = self.x(i, t)
                xp = self.x(i, t - 1)
                self.cnf.append([-st, -xp])
                self.cnf.append([-st, xt])
                self.cnf.append([st, xp, -xt])

            # Finish ordering
            self.cnf.append([self.xf(i, lf)])
            for t in range(ef, lf):
                self.cnf.append([-self.xf(i, t), self.xf(i, t + 1)])
            # f_{i, EF_i} <-> xf_{i, EF_i}
            self.cnf.append([-self.f(i, ef), self.xf(i, ef)])
            self.cnf.append([self.f(i, ef), -self.xf(i, ef)])
            for t in range(ef + 1, lf + 1):
                ft = self.f(i, t)
                xft = self.xf(i, t)
                xfp = self.xf(i, t - 1)
                self.cnf.append([-ft, -xfp])
                self.cnf.append([-ft, xft])
                self.cnf.append([ft, xfp, -xft])

    def _encode_mode_selection(self) -> None:
        """Mục 4.3: EXACTLYONE cho lựa chọn máy m_{i,k}."""
        for o in self.inst.ops:
            i = o.op_id
            lits = [self.m(i, k) for k in o.modes]
            if len(lits) == 1:
                self.cnf.append([lits[0]])
            else:
                enc = CardEnc.equals(
                    lits=lits,
                    bound=1,
                    top_id=self.vpool.top,
                    encoding=CardEncType.ladder,
                )
                self.vpool.top = max(self.vpool.top, enc.nv)
                self.cnf.extend(enc.clauses)

    def _encode_start_finish_link(self) -> None:
        """Mục 4.1 (Cách 2): m_{i,k} -> (xf_{i, t+p_{i,k}} <-> x_{i,t})."""
        for o in self.inst.ops:
            i = o.op_id
            es, ls = self.w.ES[i], self.w.LS[i]
            ef, lf = self.w.EF[i], self.w.LF[i]
            for k, (pt, _) in o.modes.items():
                mk = self.m(i, k)
                if es + pt > lf:
                    self.cnf.append([-mk])
                    continue
                # Duyệt phủ cả miền finish [EF, LF] (t = tf - pt) và miền start [ES, LS]
                # để đảm bảo m_{i,k} cấm luôn mọi xf_{i, tf} với tf < ES + pt.
                for t in range(min(es, ef - pt), max(ls, lf - pt) + 1):
                    xt = self.x_lit(i, t)
                    xft = self.xf_lit(i, t + pt)
                    self._add_clause([-mk, self._neg(xft), xt])
                    self._add_clause([-mk, self._neg(xt), xft])

    def _encode_precedence(self) -> None:
        """Mục 4.4: Với (i, j) thuộc E: x_{j,t} -> xf_{i,t}."""
        for i, j in self.inst.edges:
            lo = max(self.w.ES[j], self.w.EF[i] - 1)
            hi = min(self.w.LS[j], self.w.LF[i])
            for t in range(lo, hi + 1):
                xj = self.x_lit(j, t)
                xfi = self.xf_lit(i, t)
                self._add_clause([self._neg(xj), xfi])

    def _encode_transitive_closure(self) -> None:
        """
        Mục 5: Transitive closure giữa các cặp operation (i_a, i_b) với b > a trong cùng job.
          - s_{i_a, t} -> ~x_{i_b, t + sum_{q=a}^{b-1} p_min[i_q] - 1}
          - f_{i_a, t} -> ~x_{i_b, t + sum_{q=a+1}^{b-1} p_min[i_q] - 1}
        """
        for j in self.inst.jobs:
            ops = j.ops
            L = len(ops)
            if L < 3:
                continue
            pref = [0] * (L + 1)
            for idx, op_id in enumerate(ops):
                pref[idx + 1] = pref[idx] + self.inst.ops[op_id].p_min
            for a_idx in range(L):
                ia = ops[a_idx]
                for b_idx in range(a_idx + 2, L):
                    ib = ops[b_idx]
                    gap_s = pref[b_idx] - pref[a_idx]
                    gap_f = pref[b_idx] - pref[a_idx + 1]
                    for t in range(self.w.ES[ia], self.w.LS[ia] + 1):
                        tb = t + gap_s - 1
                        if self.w.ES[ib] <= tb <= self.w.LS[ib]:
                            self.cnf.append([-self.s(ia, t), -self.x(ib, tb)])
                    for t in range(self.w.EF[ia], self.w.LF[ia] + 1):
                        tb = t + gap_f - 1
                        if self.w.ES[ib] <= tb <= self.w.LS[ib]:
                            self.cnf.append([-self.f(ia, t), -self.x(ib, tb)])

    def _encode_active_state(self) -> None:
        """
        Mục 4.5 (biểu diễn 1 chiều):
          x_{i,t} & ~xf_{i,t} -> e_{i,t}
          m_{i,k} & e_{i,t} -> a_{i,k,t}
        """
        for o in self.inst.ops:
            i = o.op_id
            for t in range(self.w.EOA[i], self.w.LOA[i]):
                xt = self.x_lit(i, t)
                xft = self.xf_lit(i, t)
                eit = self.e(i, t)
                self._add_clause([self._neg(xt), xft, eit])
                for k in o.modes:
                    self.cnf.append([-self.m(i, k), -eit, self.a(i, k, t)])

    def _encode_machine_no_overlap(self) -> None:
        """Mục 4.6 (Cách 2): AMO ladder trên {a_{i,k,t} | i in O_k}."""
        for k in self.inst.machines:
            ok = self.inst.mach_ops[k]
            if len(ok) < 2:
                continue
            ema = min(self.w.EOA[i] for i in ok)
            lma = max(self.w.LOA[i] for i in ok)
            for t in range(ema, lma):
                lits = [
                    self.a(i, k, t)
                    for i in ok
                    if self.w.EOA[i] <= t < self.w.LOA[i]
                ]
                if len(lits) >= 2:
                    enc = CardEnc.atmost(
                        lits=lits,
                        bound=1,
                        top_id=self.vpool.top,
                        encoding=CardEncType.ladder,
                    )
                    self.vpool.top = max(self.vpool.top, enc.nv)
                    self.cnf.extend(enc.clauses)

    def _encode_tools(self) -> bool:
        """Mục 4.7 (Family G): Tools Capacity bằng sequential counter sau bộ lọc."""
        for r in active_tools(self.inst, self.rules):
            cap = self.inst.tcap[r]
            grp = [o.op_id for o in self.inst.ops if o.tool == r]
            t_lo = min(self.w.EOA[i] for i in grp)
            t_hi = max(self.w.LOA[i] for i in grp)
            for t in range(t_lo, t_hi):
                lits = [self.e(i, t) for i in grp if self.w.EOA[i] <= t < self.w.LOA[i]]
                if len(lits) > cap:
                    if cap == 0:
                        for lit in lits:
                            self.cnf.append([-lit])
                    else:
                        enc = CardEnc.atmost(
                            lits=lits,
                            bound=cap,
                            top_id=self.vpool.top,
                            encoding=CardEncType.seqcounter,
                        )
                        self.vpool.top = max(self.vpool.top, enc.nv)
                        self.cnf.extend(enc.clauses)
        return True

    def _encode_utilities(self) -> bool:
        """Mục 4.8 (Family H, Cách 1): Utilities Capacity bằng PB mã hoá BDD sau bộ lọc."""
        for r in active_utilities(self.inst, self.rules):
            cap = self.inst.ucap[r]
            for t in range(self.H):
                terms: List[Tuple[int, int]] = []
                for k in self.inst.machines:
                    for i in self.inst.mach_ops[k]:
                        if self.w.EOA[i] <= t < self.w.LOA[i]:
                            u = self.inst.ops[i].modes[k][1].get(r, 0)
                            if u > 0:
                                terms.append((u, self.a(i, k, t)))
                if terms and sum(w for w, _ in terms) > cap:
                    if not encode_pb_leq_bdd(terms, cap, self.cnf, self.vpool):
                        self.infeasible = True
                        return False
        return True

    def _encode_machine_buffers(self) -> None:
        """Mục 4.9 (Family I, Cách 1): busy_{k,t} + totalizer cho buffer máy."""
        if not self.rules.get('machine_buffers', True):
            return

        # Xác định thời gian chiếm buffer khả thi cho từng (i, k) có successor j
        mach_buf_at: Dict[Tuple[int, int], List[int]] = {}
        for i, j in self.inst.edges:
            for k, (pt, _) in self.inst.ops[i].modes.items():
                eb = self.w.EF[i] + (pt - self.inst.ops[i].p_min)
                lb = self.w.LS[j]
                if eb < lb:
                    mk = self.m(i, k)
                    for t in range(eb, lb):
                        b_var = self.b(i, k, t)
                        xfi = self.xf_lit(i, t)
                        xj = self.x_lit(j, t)
                        # (m_{i,k} & xf_{i,t} & ~x_{j,t}) -> b_{i,k,t}
                        self._add_clause([-mk, self._neg(xfi), xj, b_var])
                        # x_{j,t} -> ~b_{i,k,t}
                        self._add_clause([self._neg(xj), -b_var])
                        mach_buf_at.setdefault((k, t), []).append(b_var)

        for k in self.inst.machines:
            yk = self.inst.mbuf[k - 1]
            ok = self.inst.mach_ops[k]
            if not ok:
                continue
            ema = min(self.w.EOA[i] for i in ok)
            lma = max(self.w.LOA[i] for i in ok)
            for t in range(ema, lma):
                buf_lits = mach_buf_at.get((k, t))
                if not buf_lits or len(buf_lits) <= yk:
                    continue
                act_lits = [
                    self.a(i, k, t)
                    for i in ok
                    if self.w.EOA[i] <= t < self.w.LOA[i]
                ]
                if not act_lits:
                    continue
                busy_kt = self.busy(k, t)
                for ait in act_lits:
                    self.cnf.append([-ait, busy_kt])
                if yk == 0:
                    for bv in buf_lits:
                        self.cnf.append([-busy_kt, -bv])
                else:
                    tot = ITotalizer(lits=buf_lits, ubound=yk + 1, top_id=self.vpool.top)
                    self.vpool.top = max(self.vpool.top, tot.top_id)
                    self.cnf.extend(tot.cnf.clauses)
                    # tot.rhs[yk] biểu diễn sum(buf_lits) >= yk + 1
                    self.cnf.append([-busy_kt, -tot.rhs[yk]])
                    tot.delete()

    def _encode_non_renewable_and_wip(self) -> bool:
        """
        Mục 4.10: Non-renewable resource balance & WIP buffer capacity (PB mã hoá BDD).
          1) sum_j C_{j,r} x_{first_j,t} + sum_j P_{j,r} ~xf_{last_j,t} <= rho0_r + sum_j P_{j,r}
          2) sum_j PW_j xf_{last_j,t} + sum_j CW_j ~x_{first_j,t} <= W_z - rho0_z + sum_j CW_j
        """
        if not self.rules.get('resources', True) or not self.inst.n_arb:
            return True

        # 1) Ràng buộc tồn kho không âm cho từng tài nguyên r
        for r, (_, rho0, _) in self.inst.arb.items():
            cons = [(j.first_op, j.req[r]) for j in self.inst.jobs if r in j.req and j.req[r] > 0]
            prods = [(j.last_op, j.prod[r]) for j in self.inst.jobs if r in j.prod and j.prod[r] > 0]
            if not cons and not prods:
                continue
            sum_p = sum(P for _, P in prods)
            base_rhs = rho0 + sum_p
            for t in range(self.H + 1):
                rhs = base_rhs
                terms: List[Tuple[int, int]] = []
                for first_op, C in cons:
                    lit = self.x_lit(first_op, t)
                    if lit is True:
                        rhs -= C
                    elif lit is not False:
                        terms.append((C, lit))
                for last_op, P in prods:
                    lit = self._neg(self.xf_lit(last_op, t))
                    if lit is True:
                        rhs -= P
                    elif lit is not False:
                        terms.append((P, lit))
                if not encode_pb_leq_bdd(terms, rhs, self.cnf, self.vpool):
                    self.infeasible = True
                    return False

        # 2) Ràng buộc dung lượng WIP buffer z
        for z, wz in self.inst.wcap.items():
            res_in_z = [r for r, (buf, _, _) in self.inst.arb.items() if buf == z]
            if not res_in_z:
                continue
            rho0_z = sum(self.inst.arb[r][1] for r in res_in_z)
            cons = []
            prods = []
            for j in self.inst.jobs:
                cw = sum(j.req.get(r, 0) for r in res_in_z)
                pw = sum(j.prod.get(r, 0) for r in res_in_z)
                if cw > 0:
                    cons.append((j.first_op, cw))
                if pw > 0:
                    prods.append((j.last_op, pw))
            if not cons and not prods:
                continue
            sum_cw = sum(cw for _, cw in cons)
            base_rhs = wz - rho0_z + sum_cw
            for t in range(self.H + 1):
                rhs = base_rhs
                terms = []
                for last_op, pw in prods:
                    lit = self.xf_lit(last_op, t)
                    if lit is True:
                        rhs -= pw
                    elif lit is not False:
                        terms.append((pw, lit))
                for first_op, cw in cons:
                    lit = self._neg(self.x_lit(first_op, t))
                    if lit is True:
                        rhs -= cw
                    elif lit is not False:
                        terms.append((cw, lit))
                if not encode_pb_leq_bdd(terms, rhs, self.cnf, self.vpool):
                    self.infeasible = True
                    return False
        return True

    def makespan_assumptions(self, limit: int) -> Optional[List[int]]:
        """Mục 5.1: Trả về danh sách assumptions xf_{i, limit} cho tất cả các operation cuối job."""
        assumps: List[int] = []
        for j in self.inst.jobs:
            i = j.last_op
            lit = self.xf_lit(i, limit)
            if lit is False:
                return None
            if lit is not True:
                assumps.append(lit)
        return assumps

    def decode(self, model: List[int]) -> Tuple[int, Dict[int, Tuple[int, int, int]]]:
        """Giải mã model SAT thành (makespan, {op_id: (machine, start, end)})."""
        true_vars = {v for v in model if v > 0}
        sched: Dict[int, Tuple[int, int, int]] = {}
        cmax = 0
        for o in self.inst.ops:
            i = o.op_id
            chosen_k = None
            for k in o.modes:
                if self.m_vars[('m', i, k)] in true_vars:
                    chosen_k = k
                    break
            assert chosen_k is not None, f"No machine chosen for op {i}"
            st = self.w.LS[i]
            for t in range(self.w.ES[i], self.w.LS[i] + 1):
                if self.x_vars[('x', i, t)] in true_vars:
                    st = t
                    break
            en = st + o.modes[chosen_k][0]
            sched[i] = (chosen_k, st, en)
            if en > cmax:
                cmax = en
        return cmax, sched


# ==============================================================================
# 5. MỤC 6: TÍNH LB VÀ HEURISTIC TÌM UB (WITH RIGHT-SHIFT REPAIR)
# ==============================================================================

def compute_lb(inst: Instance, rules: Optional[Dict[str, bool]] = None) -> int:
    """
    Mục 6.1:
      chain_j = sum_{i in j} p_min[i]
      LB_base = max(max_j chain_j, ceil(sum_j chain_j / m))
      LB_dep  = min { H >= LB_base | preprocess_windows(inst, H, rules) khả thi }
      LB      = max(LB_base, LB_dep)
    """
    chains = [sum(inst.ops[i].p_min for i in j.ops) for j in inst.jobs]
    base_lb = max(max(chains), math.ceil(sum(chains) / inst.n_mach))

    if rules is None:
        rules = {"resources": True}
    if not rules.get("resources", True) or not inst.n_arb:
        return base_lb

    # Nếu chính base_lb đã khả thi qua tiền xử lý thì trả về ngay
    if preprocess_windows(inst, base_lb, rules) is not None:
        return base_lb

    # Mở rộng theo cấp số nhân (galloping) từ base_lb để tìm cận trên khả thi cho depLB
    sum_pmin = sum(chains)
    lo = base_lb + 1
    hi = max(lo, sum_pmin)
    step = 16
    while preprocess_windows(inst, hi, rules) is None:
        lo = hi + 1
        hi += step
        step *= 2
        if hi > sum_pmin * 4 + 1000:
            # Phòng trường hợp instance bản chất không đủ tài nguyên ngay cả khi chạy tuần tự
            return base_lb

    # Binary search tìm H nhỏ nhất khả thi qua tiền xử lý
    while lo < hi:
        mid = (lo + hi) // 2
        if preprocess_windows(inst, mid, rules) is not None:
            hi = mid
        else:
            lo = mid + 1
    return lo


def check_schedule_feasible(
    inst: Instance,
    sched: Dict[int, Tuple[int, int, int]],
    rules: Dict[str, bool],
) -> bool:
    if len(sched) != len(inst.ops):
        return False
    H = max(v[2] for v in sched.values())
    for i, o in enumerate(inst.ops):
        k, st, en = sched[i]
        if k not in o.modes or en - st != o.modes[k][0] or st < 0:
            return False
    for i, j in inst.edges:
        if sched[j][1] < sched[i][2]:
            return False
    for k in inst.machines:
        iv = sorted((sched[i][1], sched[i][2]) for i in sched if sched[i][0] == k)
        for idx in range(len(iv) - 1):
            if iv[idx][1] > iv[idx + 1][0]:
                return False
    for r in active_tools(inst, rules):
        cap = inst.tcap[r]
        grp = [o.op_id for o in inst.ops if o.tool == r]
        for t in range(H):
            if sum(1 for i in grp if sched[i][1] <= t < sched[i][2]) > cap:
                return False
    for r in active_utilities(inst, rules):
        cap = inst.ucap[r]
        for t in range(H):
            s = 0
            for i, (k, st, en) in sched.items():
                if st <= t < en:
                    s += inst.ops[i].modes[k][1].get(r, 0)
            if s > cap:
                return False
    if rules.get('machine_buffers', True):
        for k in inst.machines:
            yk = inst.mbuf[k - 1]
            res = [i for i in sched if sched[i][0] == k and inst.ops[i].succ is not None]
            for t in range(H):
                busy = any(sched[i][0] == k and sched[i][1] <= t < sched[i][2] for i in sched)
                if busy:
                    lvl = sum(1 for i in res if sched[i][2] <= t < sched[inst.ops[i].succ][1])
                    if lvl > yk:
                        return False
    if rules.get('resources', True) and inst.n_arb:
        Sj = [sched[j.first_op][1] for j in inst.jobs]
        Ej = [sched[j.last_op][2] for j in inst.jobs]
        for t in range(H + 1):
            lvl = {}
            for r, (_, init_amt, _) in inst.arb.items():
                v = init_amt
                for jx, j in enumerate(inst.jobs):
                    if r in j.prod and Ej[jx] <= t:
                        v += j.prod[r]
                    if r in j.req and Sj[jx] <= t:
                        v -= j.req[r]
                if v < 0:
                    return False
                lvl[r] = v
            for z, cap in inst.wcap.items():
                if sum(lvl[r] for r in inst.arb if inst.arb[r][0] == z) > cap:
                    return False
    return True


def _right_shift(
    inst: Instance,
    sched: Dict[int, Tuple[int, int, int]],
    cmax: int,
) -> Dict[int, Tuple[int, int, int]]:
    """Dịch phải các operation muộn nhất có thể không tăng cmax để giảm tải buffer máy."""
    new_sched = dict(sched)
    mach_seq: Dict[int, List[int]] = {k: [] for k in inst.machines}
    for i, (k, st, _) in new_sched.items():
        mach_seq[k].append(i)
    for k in inst.machines:
        mach_seq[k].sort(key=lambda op_id: new_sched[op_id][1])
    next_on_mach: Dict[int, Optional[int]] = {}
    for k in inst.machines:
        seq = mach_seq[k]
        for idx, op_id in enumerate(seq):
            next_on_mach[op_id] = seq[idx + 1] if idx + 1 < len(seq) else None

    # Duyệt ngược theo end time giảm dần
    order = sorted(new_sched.keys(), key=lambda op_id: -new_sched[op_id][2])
    for i in order:
        k, st, en = new_sched[i]
        pt = en - st
        latest_en = cmax
        succ = inst.ops[i].succ
        if succ is not None:
            latest_en = min(latest_en, new_sched[succ][1])
        nm = next_on_mach[i]
        if nm is not None:
            latest_en = min(latest_en, new_sched[nm][1])
        if latest_en > en:
            new_sched[i] = (k, latest_en - pt, latest_en)
    return new_sched


def _build_greedy_schedule(
    inst: Instance,
    rules: Dict[str, bool],
    job_rule: str,
    mach_rule: str,
    rng: random.Random,
) -> Optional[Tuple[int, Dict[int, Tuple[int, int, int]]]]:
    """Xây dựng một lịch trình theo quy tắc job_rule & mach_rule trong Mục 6.2."""
    sched: Dict[int, Tuple[int, int, int]] = {}
    unscheduled = set(range(inst.n_jobs))
    job_chain = [sum(inst.ops[i].p_min for i in j.ops) for j in inst.jobs]

    # Theo dõi sử dụng máy, tool, utility theo slot (mở rộng động)
    mach_busy: Dict[int, Dict[int, int]] = {k: {} for k in inst.machines}
    tool_use: Dict[int, Dict[int, int]] = {r: {} for r in inst.tcap}
    util_use: Dict[int, Dict[int, int]] = {r: {} for r in inst.ucap}
    job_end_time: Dict[int, int] = {}

    use_tools = rules.get('tools', True) and inst.n_tool > 0
    use_utils = rules.get('utilities', True) and inst.n_util > 0
    use_res = rules.get('resources', True) and inst.n_arb > 0
    use_mbuf = rules.get('machine_buffers', True)

    def stock_at(t: int) -> Dict[int, int]:
        lvls = {r: init for r, (_, init, _) in inst.arb.items()}
        for jx, end_t in job_end_time.items():
            j = inst.jobs[jx]
            if end_t <= t:
                for r, val in j.prod.items():
                    lvls[r] += val
            st_t = sched[j.first_op][1]
            if st_t <= t:
                for r, val in j.req.items():
                    lvls[r] -= val
        return lvls

    def job_release_time(jx: int) -> int:
        j = inst.jobs[jx]
        if not use_res or not j.req:
            return 0
        # Tìm thời điểm sớm nhất t có đủ tồn kho cho j.req
        events = sorted({0} | set(job_end_time.values()))
        for t in events:
            lvls = stock_at(t)
            if all(lvls[r] >= need for r, need in j.req.items()):
                return t
        return events[-1]

    def can_run(i: int, k: int, st: int, en: int) -> bool:
        mb = mach_busy[k]
        for t in range(st, en):
            if t in mb:
                return False
        if use_tools and inst.ops[i].tool is not None:
            tr = inst.ops[i].tool
            cap = inst.tcap[tr]
            tu = tool_use[tr]
            for t in range(st, en):
                if tu.get(t, 0) + 1 > cap:
                    return False
        if use_utils:
            us = inst.ops[i].modes[k][1]
            for ur, uval in us.items():
                if uval <= 0:
                    continue
                cap = inst.ucap[ur]
                uu = util_use[ur]
                for t in range(st, en):
                    if uu.get(t, 0) + uval > cap:
                        return False
        return True

    def place_op(i: int, k: int, st: int, en: int) -> None:
        sched[i] = (k, st, en)
        mb = mach_busy[k]
        for t in range(st, en):
            mb[t] = i
        if use_tools and inst.ops[i].tool is not None:
            tu = tool_use[inst.ops[i].tool]
            for t in range(st, en):
                tu[t] = tu.get(t, 0) + 1
        if use_utils:
            for ur, uval in inst.ops[i].modes[k][1].items():
                if uval > 0:
                    uu = util_use[ur]
                    for t in range(st, en):
                        uu[t] = uu.get(t, 0) + uval

    while unscheduled:
        # Tính release time và chọn job
        rels = {jx: job_release_time(jx) for jx in unscheduled}
        if job_rule == 'ready':
            jx = min(unscheduled, key=lambda x: (rels[x], job_chain[x], rng.random()))
        elif job_rule == 'short':
            jx = min(unscheduled, key=lambda x: (job_chain[x], rels[x], rng.random()))
        elif job_rule == 'long':
            jx = max(unscheduled, key=lambda x: (job_chain[x], -rels[x], rng.random()))
        else:
            jx = rng.choice(list(unscheduled))

        unscheduled.remove(jx)
        j = inst.jobs[jx]
        prev_end = rels[jx]
        prev_k: Optional[int] = None

        for ox, i in enumerate(j.ops):
            o = inst.ops[i]
            best_choice = None
            must_start_now = (
                use_mbuf and prev_k is not None and inst.mbuf[prev_k - 1] == 0
            )
            max_search = prev_end + 400
            for k, (pt, _) in o.modes.items():
                st = prev_end
                if mach_rule == 'jit' and must_start_now:
                    if can_run(i, k, st, st + pt):
                        score = (st + pt, st, rng.random())
                        if best_choice is None or score < best_choice[0]:
                            best_choice = (score, k, st, st + pt)
                    continue
                while st <= max_search:
                    if can_run(i, k, st, st + pt):
                        if mach_rule == 'finish':
                            score = (st + pt, st, rng.random())
                        else:
                            score = (st, st + pt, rng.random())
                        if best_choice is None or score < best_choice[0]:
                            best_choice = (score, k, st, st + pt)
                        break
                    st += 1
            if best_choice is None:
                # Fallback không giới hạn jit
                for k, (pt, _) in o.modes.items():
                    st = prev_end
                    while not can_run(i, k, st, st + pt):
                        st += 1
                        if st > prev_end + 2000:
                            return None
                    score = (st + pt, st, rng.random())
                    if best_choice is None or score < best_choice[0]:
                        best_choice = (score, k, st, st + pt)

            _, ck, cst, cen = best_choice
            place_op(i, ck, cst, cen)
            prev_end = cen
            prev_k = ck

        job_end_time[jx] = prev_end

    cmax = max(v[2] for v in sched.values())
    if check_schedule_feasible(inst, sched, rules):
        return cmax, sched
    shifted = _right_shift(inst, sched, cmax)
    if check_schedule_feasible(inst, shifted, rules):
        return max(v[2] for v in shifted.values()), shifted
    return None


def find_initial_ub(
    inst: Instance,
    rules: Dict[str, bool],
    budget: float = 30.0,
    seed: int = 42,
) -> Tuple[Optional[int], Optional[Dict[int, Tuple[int, int, int]]]]:
    """Mục 6.2: Sinh ngẫu nhiên nhiều lịch trong `budget` giây và giữ UB nhỏ nhất hợp lệ."""
    rng = random.Random(seed)
    job_rules = ['ready', 'short', 'long', 'rnd']
    mach_rules = ['finish', 'start', 'jit']
    best_ub: Optional[int] = None
    best_sched: Optional[Dict[int, Tuple[int, int, int]]] = None
    t_end = time.monotonic() + budget
    iters = 0

    while time.monotonic() < t_end:
        jr = job_rules[iters % len(job_rules)]
        mr = mach_rules[(iters // len(job_rules)) % len(mach_rules)]
        iters += 1
        res = _build_greedy_schedule(inst, rules, jr, mr, rng)
        if res is not None:
            cmax, sched = res
            if best_ub is None or cmax < best_ub:
                best_ub = cmax
                best_sched = sched
        if iters >= 50 and best_ub is not None and budget <= 0:
            break

    print(f"[UB] Ran {iters} greedy attempts in {budget:.1f}s -> UB = {best_ub}")
    return best_ub, best_sched


# ==============================================================================
# 6. MỤC 7: CÁC CHIẾN LƯỢC TÌM KIẾM (TIGHTEN, HYBRID, HYBRIDG)
# ==============================================================================

def _build_solver_for_horizon(
    inst: Instance,
    H: int,
    rules: Dict[str, bool],
    solver_name: str,
) -> Tuple[Optional[SATModel], Optional[Solver]]:
    w = preprocess_windows(inst, H, rules)
    if w is None:
        return None, None
    model = SATModel(inst, w, rules)
    if not model.build():
        return None, None
    solver = Solver(name=solver_name, bootstrap_with=model.cnf.clauses)
    return model, solver


def _solve_incremental(
    model: SATModel,
    solver: Solver,
    lo: int,
    hi: int,
    best_sched: Optional[Dict[int, Tuple[int, int, int]]],
    best_cmax: Optional[int],
    deadline: Optional[float],
    linear: bool = False,
    switch_gap: Optional[float] = None,
    on_improve=None,
) -> Tuple[int, int, Optional[int], Optional[Dict[int, Tuple[int, int, int]]]]:
    in_linear = linear
    while lo <= hi:
        if deadline is not None and time.monotonic() >= deadline:
            break
        if not in_linear and switch_gap is not None and best_cmax is not None and lo > 0:
            cur_gap = (best_cmax - lo) / lo
            if cur_gap <= switch_gap:
                in_linear = True
                print(
                    f"[SWITCH] gap={cur_gap * 100:.2f}% <= {switch_gap * 100:.2f}% "
                    f"-> switching to incremental (unit-clause) in [{lo}, {hi}]",
                    flush=True,
                )
        target = hi if in_linear else (lo + hi) // 2
        assumps = model.makespan_assumptions(target)
        if assumps is None:
            print(f"[INC] H={target} -> UNSAT (by bounds), lo={target + 1}", flush=True)
            lo = target + 1
            continue
        t0 = time.monotonic()
        if in_linear:
            # Giảm dần một chiều: thêm trực tiếp unit clause vĩnh viễn cho các last_op
            for lit in assumps:
                solver.add_clause([lit])
            sat = solver.solve()
        else:
            sat = solver.solve(assumptions=assumps)
        dt = time.monotonic() - t0
        if sat:
            cmax, sched = model.decode(solver.get_model())
            best_cmax = cmax
            best_sched = sched
            hi = cmax - 1
            if on_improve is not None:
                on_improve(cmax, sched)
            tag = "INC-LIN" if in_linear else "INC-BIN"
            print(f"[{tag}] H={target} -> SAT (decoded Cmax={cmax}) in {dt:.2f}s | [{lo}, {hi}]", flush=True)
        else:
            lo = target + 1
            tag = "INC-LIN" if in_linear else "INC-BIN"
            print(f"[{tag}] H={target} -> UNSAT in {dt:.2f}s | [{lo}, {hi}]", flush=True)
    return lo, hi, best_cmax, best_sched


def solve_rcfjssp(
    inst: Instance,
    rules: Dict[str, bool],
    strategy: str = 'hybridg',
    alpha: float = 0.95,
    gap_threshold: float = 0.10,
    ub_budget: float = 30.0,
    time_limit: Optional[float] = None,
    solver_name: str = 'cadical195',
    seed: int = 42,
    initial_ub: Optional[int] = None,
    schedule_output: Optional[str] = None,
) -> Tuple[int, int, Optional[int], Optional[Dict[int, Tuple[int, int, int]]]]:
    start_all = time.monotonic()
    deadline = (start_all + time_limit) if time_limit is not None else None

    def _checkpoint(_cmax: int, sched: Dict[int, Tuple[int, int, int]]) -> None:
        if schedule_output:
            export_schedule(inst, sched, rules, schedule_output)

    lo = compute_lb(inst, rules)
    print(f"[LB] Computed lower bound LB = {lo}", flush=True)

    best_cmax: Optional[int] = initial_ub
    best_sched: Optional[Dict[int, Tuple[int, int, int]]] = None
    if best_cmax is None and ub_budget > 0:
        ub_t = ub_budget
        if deadline is not None:
            ub_t = min(ub_t, max(1.0, (deadline - time.monotonic()) * 0.3))
        best_cmax, best_sched = find_initial_ub(inst, rules, budget=ub_t, seed=seed)
        if best_sched is not None:
            _checkpoint(best_cmax, best_sched)

    if best_cmax is None:
        # Dự phòng UB an toàn từ tổng thời gian gia công
        best_cmax = sum(o.p_min for o in inst.ops) * 2
        print(f"[UB] No feasible greedy schedule found; fallback UB = {best_cmax}", flush=True)

    hi = best_cmax - 1

    if strategy in ('tighten', 'incremental', 'tighten_inc'):
        is_linear = strategy == 'incremental'
        sw_gap = gap_threshold if strategy == 'tighten_inc' else None
        extra = f" (switch gap<={sw_gap * 100:.1f}%)" if sw_gap is not None else ""
        print(f"[STRAT] {strategy}: building single solver at H={best_cmax}{extra}", flush=True)
        model, solver = _build_solver_for_horizon(inst, best_cmax, rules, solver_name)
        if model is None or solver is None:
            return lo, best_cmax, best_cmax, best_sched
        try:
            lo, hi, best_cmax, best_sched = _solve_incremental(
                model,
                solver,
                lo,
                hi,
                best_sched,
                best_cmax,
                deadline,
                linear=is_linear,
                switch_gap=sw_gap,
                on_improve=_checkpoint,
            )
        finally:
            solver.delete()
        return lo, best_cmax, best_cmax, best_sched

    # hybrid hoặc hybridg
    print(f"[STRAT] {strategy}: Phase 1 probing in [{lo}, {hi}]", flush=True)
    while lo <= hi:
        if deadline is not None and time.monotonic() >= deadline:
            print("[TIME] Time limit reached during Phase 1.", flush=True)
            return lo, best_cmax, best_cmax, best_sched

        mid_bin = (lo + hi) // 2
        if strategy == 'hybridg':
            H = max(mid_bin, min(hi, int(alpha * (hi + 1))))
        else:
            H = mid_bin

        t0 = time.monotonic()
        model, solver = _build_solver_for_horizon(inst, H, rules, solver_name)
        if model is None or solver is None:
            print(f"[P1] H={H} -> UNSAT (by preprocessing) in {time.monotonic() - t0:.2f}s", flush=True)
            lo = H + 1
            break

        try:
            sat = solver.solve()
            dt = time.monotonic() - t0
            if sat:
                cmax, sched = model.decode(solver.get_model())
                best_cmax = cmax
                best_sched = sched
                hi = cmax - 1
                _checkpoint(cmax, sched)
                print(
                    f"[P1] H={H} (vars={model.vpool.top}, cls={len(model.cnf.clauses)}) "
                    f"-> SAT (Cmax={cmax}) in {dt:.2f}s | [{lo}, {hi}]",
                    flush=True,
                )
            else:
                lo = H + 1
                print(
                    f"[P1] H={H} (vars={model.vpool.top}, cls={len(model.cnf.clauses)}) "
                    f"-> UNSAT in {dt:.2f}s | [{lo}, {hi}]",
                    flush=True,
                )
                break
        finally:
            solver.delete()

    # Phase 2: build lại solver ở hi và giải incremental
    if lo <= hi and (deadline is None or time.monotonic() < deadline):
        print(f"[P2] Rebuilding solver at H={hi} for incremental search [{lo}, {hi}]", flush=True)
        model, solver = _build_solver_for_horizon(inst, hi, rules, solver_name)
        if model is not None and solver is not None:
            try:
                lo, hi, best_cmax, best_sched = _solve_incremental(
                    model, solver, lo, hi, best_sched, best_cmax, deadline, on_improve=_checkpoint
                )
            finally:
                solver.delete()
        else:
            lo = hi + 1

    return lo, best_cmax, best_cmax, best_sched


def export_schedule(
    inst: Instance,
    sched: Dict[int, Tuple[int, int, int]],
    rules: Dict[str, bool],
    out_path: str,
) -> None:
    """Xuất lịch đúng định dạng của `checker.py` (ghi nguyên tử qua file tạm)."""
    named = {}
    for j in inst.jobs:
        for ox, op_id in enumerate(j.ops):
            k, st, en = sched[op_id]
            named[f"J{j.job_id + 1}.O{ox + 1}"] = [k, st, en]
    payload = {"rules": rules, "schedule": named}
    parent = os.path.dirname(os.path.abspath(out_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = out_path + ".tmp"
    with open(tmp_path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2)
    os.replace(tmp_path, out_path)


# ==============================================================================
# 7. CLI
# ==============================================================================

def main() -> None:
    parser = argparse.ArgumentParser(
        description="SAT Encoding Solver cho bài toán RCFJSSP (theo encoding.tex)"
    )
    parser.add_argument("instance", help="Đường dẫn file instance (.fjs)")
    parser.add_argument(
        "--strategy",
        choices=["tighten", "incremental", "tighten_inc", "hybrid", "hybridg"],
        default="hybridg",
        help="Chiến lược tìm kiếm (mặc định: hybridg)",
    )
    parser.add_argument(
        "--gap-threshold",
        type=float,
        default=0.10,
        help="Ngưỡng gap=(UB-LB)/LB để chuyển từ tighten sang incremental (mặc định: 0.10 = 10%%)",
    )
    parser.add_argument(
        "--alpha",
        type=float,
        default=0.95,
        help="Hệ số alpha cho hybridg (mặc định: 0.95)",
    )
    parser.add_argument(
        "--ub-budget",
        type=float,
        default=30.0,
        help="Thời gian (giây) dành cho heuristic tìm UB ban đầu (mặc định: 30)",
    )
    parser.add_argument(
        "--time-limit",
        type=float,
        default=None,
        help="Giới hạn tổng thời gian chạy (giây)",
    )
    parser.add_argument(
        "--initial-ub",
        type=int,
        default=None,
        help="Cận trên ban đầu (nếu đã biết)",
    )
    parser.add_argument(
        "--solver",
        default="cadical195",
        help="Tên SAT solver trong PySAT (mặc định: cadical195)",
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed cho greedy UB")
    parser.add_argument(
        "--schedule-output",
        default=None,
        help="Đường dẫn file JSON xuất lịch (tương thích checker.py)",
    )
    parser.add_argument("--no-tools", action="store_true", help="Bỏ qua ràng buộc tools")
    parser.add_argument("--no-utilities", action="store_true", help="Bỏ qua ràng buộc utilities")
    parser.add_argument(
        "--no-machine-buffers", action="store_true", help="Bỏ qua ràng buộc machine buffers"
    )
    parser.add_argument(
        "--no-resources", action="store_true", help="Bỏ qua ràng buộc non-renewable & WIP"
    )
    parser.add_argument("--_worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    # Nếu có --time-limit và chưa phải tiến trình con: chạy solver trong process riêng
    # để ngắt cứng đúng hạn mà không dùng threading.Timer / solver.interrupt()
    if args.time_limit is not None and not args._worker:
        cmd = [sys.executable, "-u", os.path.abspath(__file__)] + sys.argv[1:] + ["--_worker"]
        proc = subprocess.Popen(cmd)
        try:
            rc = proc.wait(timeout=args.time_limit)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            print(
                f"[TIME] Hard time limit ({args.time_limit:.1f}s) reached; worker process terminated.",
                flush=True,
            )
            if args.schedule_output and os.path.exists(args.schedule_output):
                print(f"[OUT] Best schedule saved at {args.schedule_output}", flush=True)
            sys.exit(0)
        sys.exit(rc)

    rules = {
        "tools": not args.no_tools,
        "utilities": not args.no_utilities,
        "machine_buffers": not args.no_machine_buffers,
        "resources": not args.no_resources,
    }

    inst = parse_fjs(args.instance)
    print(
        f"[INST] {args.instance}: {inst.n_jobs} jobs, {len(inst.ops)} ops, "
        f"{inst.n_mach} machines, {inst.n_tool} tools, {inst.n_util} utils, "
        f"{inst.n_wip} wip, {inst.n_arb} resources",
        flush=True,
    )

    t0 = time.monotonic()
    lo, ub, best_cmax, best_sched = solve_rcfjssp(
        inst=inst,
        rules=rules,
        strategy=args.strategy,
        alpha=args.alpha,
        gap_threshold=args.gap_threshold,
        ub_budget=args.ub_budget,
        time_limit=args.time_limit,
        solver_name=args.solver,
        seed=args.seed,
        initial_ub=args.initial_ub,
        schedule_output=args.schedule_output,
    )
    elapsed = time.monotonic() - t0
    opt = (lo >= best_cmax) if best_cmax is not None else False
    print(
        f"[RESULT] Cmax={best_cmax} | LB={lo} | OPTIMAL={opt} | elapsed={elapsed:.2f}s",
        flush=True,
    )

    if best_sched is not None and args.schedule_output:
        export_schedule(inst, best_sched, rules, args.schedule_output)
        print(f"[OUT] Saved schedule to {args.schedule_output}", flush=True)


if __name__ == "__main__":
    main()
