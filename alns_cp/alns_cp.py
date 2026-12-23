#!/usr/bin/env python3
"""
Triển khai ĐÚNG THEO PAPER thuật toán ALNS-CP trong:
Kasapidis, Paraskevopoulos, Mourtos, Repoussis (EJOR 2025)
"A unified solution framework for flexible job shop scheduling problems
 with multiple resource constraints".

Khớp toàn bộ Section 4 & Section 5 (Algorithm 1, Algorithm 2, Eqs. 15–38):
  - 4 pha của Algorithm 1:
      1. SelectOperator (roulette-wheel, v_p khởi tạo = 100, +1 nếu vào R_E, -1 nếu không, Eq. 37)
      2. Constraint Extraction (C' = C'_op ∪ C'_T)
      3. Solution Reconstruction: CPSolveSequential (start_search thu tập nghiệm S)
      4. Improvement Phase: CPSolveFull(s, C, θ) khi tìm được nghiệm tốt hơn s_hat
      Dừng khi g == G (50 vòng không cải thiện) hoặc hết time limit (1000s).
  - 7 Constraint Extraction Operators (Section 4.1):
      1. Time window        (Eqs. 15–19)
      2. Block              (Algorithm 2 + Eqs. 17–19)
      3. Machine removal    (Eq. 20 + Eqs. 17–19)
      4. MAO-I              (OM_{i,k} <= ξ → cấm, Eqs. 21–22)
      5. MAO-II             (OM_{i,k} >= 1 - ξ → ép argmax, Eq. 23)
      6. MAO-III            (kết hợp MAO-I & MAO-II, Eqs. 24–26)
      7. ORO                (OR_{i,j,k} >= 1 - ξ → ép EndBeforeStart + khử chu trình, Eqs. 27–30)
  - Bộ nhớ dài hạn (Section 4.2):
      - R_E (Elite Set, N_E = 200): duy trì theo chất lượng & khoảng cách Hamming trung bình d̄_h (Eq. 31).
      - R_T (Trajectory / Tabu list, N_T = 25): sinh no-good constraints C'_T (Eqs. 32–36).
  - Tham số tự thích nghi (Section 5.1):
      - ρ: cập nhật mỗi γ = 20 vòng theo Eq. (38): ρ ← ρ + ((2·γ_opt - γ) / γ) · δ, δ = 0.1.
      - θ: +1s nếu CP giải tới Optimal, -1s nếu không.
      - ξ: chọn ngẫu nhiên theo flexibility f (f < 2, 2 ≤ f < 3, f ≥ 3).
  - Tham số cố định (Section 5.2):
      N_E = 200, N_T = 25, G = 50, δ = 0.1, γ = 20, λ = 0.5, time_limit = 1000s.

Ví dụ chạy:
    /home/ap/Research/venv/bin/python alns_cp/alns_cp.py Experiment/lcbrtu_0.fjs \\
        --workers 4 --time-limit 1000 --schedule-output alns_cp/lcbrtu_0.json
"""

from __future__ import annotations

import argparse
import random
import sys
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "cp") not in sys.path:
    sys.path.insert(0, str(ROOT / "cp"))

import cp as cp_mod  # noqa: E402
from docplex.cp.model import CpoModel  # noqa: E402

Schedule = Dict[int, Tuple[int, int, int]]  # op_id -> (machine, start, end)


# ==============================================================================
# 1. BIỂU DIỄN NGHIỆM, KHOẢNG CÁCH HAMMING & BỘ NHỚ DÀI HẠN (R_E, R_T)
# ==============================================================================

@dataclass
class Solution:
    sched: Schedule
    cmax: int
    # Chữ ký để kiểm tra trùng lặp chính xác (gán máy + thứ tự trên từng máy)
    signature: Tuple[Tuple[int, ...], Tuple[Tuple[int, ...], ...]]
    # Thứ tự các operation trên từng máy k (đã sắp theo start time)
    mach_seqs: Dict[int, List[int]]
    # Tập cạnh kề trên máy (i, j, k) và tập quan hệ trước-sau (i, j, k)
    mach_ranks: Dict[int, int]


def make_solution(inst: cp_mod.Instance, sched: Schedule) -> Solution:
    cmax = max((en for (_, _, en) in sched.values()), default=0)
    mach_seqs: Dict[int, List[int]] = {k: [] for k in inst.machines}
    mach_ranks: Dict[int, int] = {}
    assign = [0] * len(inst.ops)
    for i, (k, _st, _en) in sched.items():
        assign[i] = k
        mach_seqs[k].append(i)
    seq_sig = []
    for k in inst.machines:
        mach_seqs[k].sort(key=lambda op_id: (sched[op_id][1], op_id))
        for rank, op_id in enumerate(mach_seqs[k]):
            mach_ranks[op_id] = rank
        seq_sig.append(tuple(mach_seqs[k]))
    return Solution(
        sched=dict(sched),
        cmax=cmax,
        signature=(tuple(assign), tuple(seq_sig)),
        mach_seqs=mach_seqs,
        mach_ranks=mach_ranks,
    )


def hamming_distance(s1: Solution, s2: Solution) -> int:
    """Khoảng cách Hamming giữa hai nghiệm FJSSP (gán máy + vị trí thứ tự trên máy)."""
    a1, _ = s1.signature
    a2, _ = s2.signature
    dist = 0
    for i in range(len(a1)):
        if a1[i] != a2[i]:
            dist += 2
        elif s1.mach_ranks[i] != s2.mach_ranks[i]:
            dist += 1
    return dist


def avg_hamming_distance(s: Solution, pool: List[Solution]) -> float:
    """Eq. (31): d̄_h(s) = (1 / |R_E|) * sum_{s' in R_E} d_h(s, s')."""
    if not pool:
        return float("inf")
    return sum(hamming_distance(s, other) for other in pool) / len(pool)


class EliteSet:
    """Tập nghiệm tinh hoa R_E (Mục 4.2.1)."""

    def __init__(self, max_size: int):
        self.max_size = max_size
        self.solutions: List[Solution] = []
        self._sigs: Set[tuple] = set()

    def __len__(self) -> int:
        return len(self.solutions)

    def add(self, s: Solution) -> bool:
        if s.signature in self._sigs:
            return False

        if not self.solutions:
            self.solutions.append(s)
            self._sigs.add(s.signature)
            return True

        sb = min(self.solutions, key=lambda x: x.cmax)
        sw = max(self.solutions, key=lambda x: x.cmax)

        # Luôn chèn nếu tốt hơn sb hoặc |R_E| < N_E
        if s.cmax < sb.cmax or len(self.solutions) < self.max_size:
            self.solutions.append(s)
            self._sigs.add(s.signature)
            if len(self.solutions) > self.max_size:
                # Loại phần tử tệ nhất (tie-break: d̄_h nhỏ nhất)
                dh_map = {idx: avg_hamming_distance(x, self.solutions) for idx, x in enumerate(self.solutions)}
                rem_idx = max(range(len(self.solutions)), key=lambda idx: (self.solutions[idx].cmax, -dh_map[idx]))
                removed = self.solutions.pop(rem_idx)
                self._sigs.discard(removed.signature)
            return True

        # Loại nếu d̄_h(s) < min d̄_h trong R_E
        dh_s = avg_hamming_distance(s, self.solutions)
        dh_existing = [avg_hamming_distance(x, self.solutions) for x in self.solutions]
        if dh_s < min(dh_existing):
            return False

        # Tìm s' thỏa (sb < s < sw) và s <= s' và d̄_h(s) >= d̄_h(s')
        if sb.cmax < s.cmax < sw.cmax:
            cands = [
                idx
                for idx, x in enumerate(self.solutions)
                if s.cmax <= x.cmax and dh_s >= dh_existing[idx]
            ]
            if cands:
                rem_idx = max(cands, key=lambda idx: (self.solutions[idx].cmax, -dh_existing[idx]))
                removed = self.solutions.pop(rem_idx)
                self._sigs.discard(removed.signature)
                self.solutions.append(s)
                self._sigs.add(s.signature)
                return True

        # Trường hợp còn lại: thay sw
        rem_idx = max(range(len(self.solutions)), key=lambda idx: (self.solutions[idx].cmax, -dh_existing[idx]))
        removed = self.solutions.pop(rem_idx)
        self._sigs.discard(removed.signature)
        self.solutions.append(s)
        self._sigs.add(s.signature)
        return True

    def sample_subset(self, lam: float, rng: random.Random) -> List[Solution]:
        if not self.solutions:
            return []
        sz = max(1, min(len(self.solutions), int(round(lam * self.max_size))))
        return rng.sample(self.solutions, sz)


class TrajectoryList:
    """Danh sách quỹ đạo R_T kiểu FIFO (Mục 4.2.2)."""

    def __init__(self, max_size: int):
        self.max_size = max_size
        self.items: deque[Solution] = deque()

    def clear(self) -> None:
        self.items.clear()

    def add(self, s: Solution) -> None:
        if len(self.items) >= self.max_size:
            self.items.popleft()
        self.items.append(s)


# ==============================================================================
# 2. CÁC RÀNG BUỘC TRÍCH XUẤT (C' = C'_op ∪ C'_T) — MỤC 4.1 & 4.2.2
# ==============================================================================

# Biểu diễn constraint dạng trung gian để áp lên CpoModel mỗi vòng:
#   ("fix_mach", i, k)        -> presence_of(mode_itv[(i, k)]) == 1
#   ("forbid_mach", i, k)     -> presence_of(mode_itv[(i, k)]) == 0
#   ("prec_op", i, j)         -> end_before_start(op_itv[i], op_itv[j])
#   ("prec_mode", i, j, k)    -> end_before_start(mode_itv[(i, k)], mode_itv[(j, k)])
ConstraintSpec = tuple


def extract_fix_constraints_eq17_19(
    inst: cp_mod.Instance,
    s: Solution,
    destroyed: Set[int],
) -> List[ConstraintSpec]:
    r"""Eqs. (17)–(19): cố định gán máy và thứ tự trên máy cho mọi i, j ∈ Ω \ D."""
    cs: List[ConstraintSpec] = []
    fixed_by_mach: Dict[int, List[int]] = defaultdict(list)

    for o in inst.ops:
        i = o.op_id
        if i in destroyed:
            continue
        k = s.sched[i][0]
        cs.append(("fix_mach", i, k))
        fixed_by_mach[k].append(i)

    # Eq. (18): theo tính bắc cầu của EndBeforeStart, chỉ cần các cặp kề nhau
    # trong thứ tự đã sắp của Ω \ D trên cùng máy k.
    for k, ops_k in fixed_by_mach.items():
        ops_k.sort(key=lambda op_id: (s.sched[op_id][1], op_id))
        for idx in range(len(ops_k) - 1):
            cs.append(("prec_op", ops_k[idx], ops_k[idx + 1]))
    return cs


def compute_om_map(inst: cp_mod.Instance, subset: List[Solution]) -> Dict[Tuple[int, int], float]:
    """Eq. (21): OM_{i,k} = (1 / |S|) * sum_{s in S} PresenceOf(phi^s_{i,k})."""
    if not subset:
        return {}
    cnt: Dict[Tuple[int, int], int] = defaultdict(int)
    for s in subset:
        for i, (k, _st, _en) in s.sched.items():
            cnt[(i, k)] += 1
    inv = 1.0 / len(subset)
    return {key: val * inv for key, val in cnt.items()}


def compute_or_map(
    inst: cp_mod.Instance,
    subset: List[Solution],
) -> Dict[Tuple[int, int, int], float]:
    """Eq. (27): OR_{i,j,k} = tần suất i đứng trước j trên máy k trong S."""
    if not subset:
        return {}
    cnt: Dict[Tuple[int, int, int], int] = defaultdict(int)
    for s in subset:
        for k, seq in s.mach_seqs.items():
            L = len(seq)
            for a in range(L):
                ia = seq[a]
                for b in range(a + 1, L):
                    cnt[(ia, seq[b], k)] += 1
    inv = 1.0 / len(subset)
    return {key: val * inv for key, val in cnt.items()}


def break_cycles_oro(edges_with_freq: List[Tuple[int, int, float]]) -> List[Tuple[int, int]]:
    """Khử chu trình có hướng trên 1 máy bằng cách bỏ cạnh có OR nhỏ nhất."""
    active: Dict[Tuple[int, int], float] = {(i, j): f for i, j, f in edges_with_freq}

    while True:
        adj: Dict[int, List[int]] = defaultdict(list)
        nodes: Set[int] = set()
        for u, v in active:
            adj[u].append(v)
            nodes.add(u)
            nodes.add(v)

        color: Dict[int, int] = {}  # 0=unvisited, 1=visiting, 2=done
        parent: Dict[int, Optional[int]] = {}
        cycle_edges: Optional[List[Tuple[int, int]]] = None

        for start in nodes:
            if color.get(start, 0) != 0:
                continue
            stack: List[Tuple[int, int]] = [(start, 0)]
            color[start] = 1
            parent[start] = None
            while stack and cycle_edges is None:
                u, idx = stack[-1]
                nbrs = adj.get(u, [])
                if idx < len(nbrs):
                    stack[-1] = (u, idx + 1)
                    v = nbrs[idx]
                    cv = color.get(v, 0)
                    if cv == 1:
                        # Tìm được chu trình từ v -> ... -> u -> v
                        cyc = [(u, v)]
                        cur = u
                        while cur != v:
                            p = parent[cur]
                            if p is None:
                                break
                            cyc.append((p, cur))
                            cur = p
                        cycle_edges = cyc
                        break
                    if cv == 0:
                        color[v] = 1
                        parent[v] = u
                        stack.append((v, 0))
                else:
                    color[u] = 2
                    stack.pop()
            if cycle_edges is not None:
                break

        if cycle_edges is None:
            break
        weakest = min(cycle_edges, key=lambda e: active[e])
        del active[weakest]

    return list(active.keys())


# ==============================================================================
# 3. BẢY TOÁN TỬ CONSTRAINT EXTRACTION (MỤC 4.1.1 – 4.1.7)
# ==============================================================================

def op_time_window(
    inst: cp_mod.Instance,
    s: Solution,
    rho: float,
    _xi: float,
    _elite: EliteSet,
    _lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.1: Time window operator (Eqs. 15–19)."""
    cmax = max(1, s.cmax)
    w_len = max(1, int(round(rho * cmax)))
    w_start = rng.randint(0, max(0, cmax - w_len))
    w_end = w_start + w_len
    destroyed = {
        i for i, (_k, st, en) in s.sched.items()
        if st <= w_end and en >= w_start
    }
    return extract_fix_constraints_eq17_19(inst, s, destroyed)


def op_block(
    inst: cp_mod.Instance,
    s: Solution,
    rho: float,
    _xi: float,
    _elite: EliteSet,
    _lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.2: Block operator (Algorithm 2 + Eqs. 17–19)."""
    target = max(1, int(round(rho * len(inst.ops))))
    start_op = rng.choice([o.op_id for o in inst.ops])
    q: deque[int] = deque([start_op])
    destroyed: Set[int] = {start_op}

    while len(destroyed) < target and q:
        j = q.popleft()
        js, je = s.sched[j][1], s.sched[j][2]
        v_list = [
            o.op_id
            for o in inst.ops
            if o.op_id not in destroyed and s.sched[o.op_id][1] <= je and s.sched[o.op_id][2] >= js
        ]
        rng.shuffle(v_list)
        for i in v_list:
            q.append(i)
            destroyed.add(i)
            if len(destroyed) >= target:
                break
    return extract_fix_constraints_eq17_19(inst, s, destroyed)


def op_machine_removal(
    inst: cp_mod.Instance,
    s: Solution,
    rho: float,
    _xi: float,
    _elite: EliteSet,
    _lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.3: Machine removal operator (Eq. 20 + Eqs. 17–19)."""
    n_mach_rem = max(1, min(inst.n_mach, int(round(rho * inst.n_mach))))
    chosen_machs = set(rng.sample(inst.machines, n_mach_rem))
    destroyed = {i for i, (k, _st, _en) in s.sched.items() if k in chosen_machs}
    return extract_fix_constraints_eq17_19(inst, s, destroyed)


def op_mao_1(
    inst: cp_mod.Instance,
    _s: Solution,
    rho: float,
    xi: float,
    elite: EliteSet,
    lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.4: MAO-I (cấm (i, k) hiếm có OM_{i,k} <= xi, Eqs. 21–22)."""
    subset = elite.sample_subset(lam, rng)
    if not subset:
        return []
    om = compute_om_map(inst, subset)
    target = max(1, int(round(rho * len(inst.ops))))
    d_ops = rng.sample([o.op_id for o in inst.ops], min(target, len(inst.ops)))

    cs: List[ConstraintSpec] = []
    for i in d_ops:
        for md in inst.ops[i].modes:
            if om.get((i, md.machine), 0.0) <= xi:
                cs.append(("forbid_mach", i, md.machine))
    return cs


def op_mao_2(
    inst: cp_mod.Instance,
    _s: Solution,
    rho: float,
    xi: float,
    elite: EliteSet,
    lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.5: MAO-II (ép argmax OM_{i,k} >= 1 - xi, Eq. 23)."""
    subset = elite.sample_subset(lam, rng)
    if not subset:
        return []
    om = compute_om_map(inst, subset)
    target = max(1, int(round(rho * len(inst.ops))))
    d_ops = rng.sample([o.op_id for o in inst.ops], min(target, len(inst.ops)))

    cs: List[ConstraintSpec] = []
    for i in d_ops:
        ai = [(om.get((i, md.machine), 0.0), md.machine) for md in inst.ops[i].modes if om.get((i, md.machine), 0.0) >= 1.0 - xi]
        if ai:
            best_k = max(ai, key=lambda x: x[0])[1]
            cs.append(("fix_mach", i, best_k))
    return cs


def op_mao_3(
    inst: cp_mod.Instance,
    _s: Solution,
    rho: float,
    xi: float,
    elite: EliteSet,
    lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.6: MAO-III (kết hợp MAO-I và MAO-II, Eqs. 24–26)."""
    subset = elite.sample_subset(lam, rng)
    if not subset:
        return []
    om = compute_om_map(inst, subset)
    target = max(1, int(round(rho * len(inst.ops))))
    d_ops = rng.sample([o.op_id for o in inst.ops], min(target, len(inst.ops)))

    cs: List[ConstraintSpec] = []
    for i in d_ops:
        ai2 = []
        for md in inst.ops[i].modes:
            freq = om.get((i, md.machine), 0.0)
            if freq <= xi:
                cs.append(("forbid_mach", i, md.machine))
            if freq >= 1.0 - xi:
                ai2.append((freq, md.machine))
        if ai2:
            best_k = max(ai2, key=lambda x: x[0])[1]
            cs.append(("fix_mach", i, best_k))
    return cs


def op_oro(
    inst: cp_mod.Instance,
    _s: Solution,
    _rho: float,
    xi: float,
    elite: EliteSet,
    lam: float,
    rng: random.Random,
) -> List[ConstraintSpec]:
    """4.1.7: Operation Relationship Operator (Eqs. 27–30 + khử chu trình)."""
    subset = elite.sample_subset(lam, rng)
    if not subset:
        return []
    or_map = compute_or_map(inst, subset)
    by_mach: Dict[int, List[Tuple[int, int, float]]] = defaultdict(list)
    thresh = 1.0 - xi
    for (i, j, k), freq in or_map.items():
        if freq >= thresh:
            by_mach[k].append((i, j, freq))

    cs: List[ConstraintSpec] = []
    for k, edges in by_mach.items():
        acyclic_edges = break_cycles_oro(edges)
        for i, j in acyclic_edges:
            cs.append(("prec_mode", i, j, k))
    return cs


OperatorFn = Callable[[cp_mod.Instance, Solution, float, float, EliteSet, float, random.Random], List[ConstraintSpec]]

OPERATORS: List[Tuple[str, OperatorFn]] = [
    ("TimeWindow", op_time_window),
    ("Block", op_block),
    ("MachineRemoval", op_machine_removal),
    ("MAO-I", op_mao_1),
    ("MAO-II", op_mao_2),
    ("MAO-III", op_mao_3),
    ("ORO", op_oro),
]


def sample_xi(flexibility: float, rng: random.Random) -> float:
    """Mục 5.1: chọn ngẫu nhiên ξ theo độ linh hoạt f."""
    if flexibility < 2.0:
        return rng.choice([0.01, 0.025, 0.05, 0.075, 0.10])
    if flexibility < 3.0:
        return rng.choice([0.05, 0.075, 0.10, 0.125, 0.15])
    return rng.choice([0.10, 0.125, 0.15, 0.175, 0.20])


def select_operator(scores: List[int], rng: random.Random) -> int:
    """Eq. (37): roulette-wheel theo v_p / sum(v)."""
    total = sum(scores)
    if total <= 0:
        return rng.randrange(len(scores))
    r = rng.random() * total
    acc = 0.0
    for idx, v in enumerate(scores):
        acc += v
        if r <= acc:
            return idx
    return len(scores) - 1


# ==============================================================================
# 4. CÁC HÀM GỌI CP OPTIMIZER (CPSolveFull & CPSolveSequential)
# ==============================================================================

def build_starting_point(
    inst: cp_mod.Instance,
    mdl: CpoModel,
    op_itv: Dict[int, object],
    mode_itv: Dict[Tuple[int, int], object],
    sol_obj: Solution,
):
    stp = mdl.create_empty_solution()
    for o in inst.ops:
        i = o.op_id
        chosen_k, st, en = sol_obj.sched[i]
        stp.add_interval_var_solution(op_itv[i], presence=True, start=st, end=en)
        for md in o.modes:
            if md.machine == chosen_k:
                stp.add_interval_var_solution(mode_itv[(i, md.machine)], presence=True, start=st, end=en)
            else:
                stp.add_interval_var_solution(mode_itv[(i, md.machine)], presence=False)
    return stp


def extract_solution(
    inst: cp_mod.Instance,
    cpo_sol,
    mode_itv: Dict[Tuple[int, int], object],
) -> Solution:
    sched: Schedule = {}
    for o in inst.ops:
        i = o.op_id
        for md in o.modes:
            iv_sol = cpo_sol.get_var_solution(mode_itv[(i, md.machine)])
            if iv_sol is not None and iv_sol.is_present():
                sched[i] = (md.machine, int(iv_sol.get_start()), int(iv_sol.get_end()))
                break
    return make_solution(inst, sched)


def apply_constraints(
    mdl: CpoModel,
    op_itv: Dict[int, object],
    mode_itv: Dict[Tuple[int, int], object],
    cs: List[ConstraintSpec],
    traj: Optional[TrajectoryList] = None,
) -> None:
    for item in cs:
        kind = item[0]
        if kind == "fix_mach":
            _, i, k = item
            mdl.add(mdl.presence_of(mode_itv[(i, k)]) == 1)
        elif kind == "forbid_mach":
            _, i, k = item
            mdl.add(mdl.presence_of(mode_itv[(i, k)]) == 0)
        elif kind == "prec_op":
            _, i, j = item
            mdl.add(mdl.end_before_start(op_itv[i], op_itv[j]))
        elif kind == "prec_mode":
            _, i, j, k = item
            mdl.add(mdl.end_before_start(mode_itv[(i, k)], mode_itv[(j, k)]))

    # C'_T (Eqs. 32–36): cấm lặp lại các nghiệm trong trajectory list R_T
    if traj is not None:
        for past in traj.items:
            parts = []
            for i, (k, _st, _en) in past.sched.items():
                parts.append(mdl.presence_of(mode_itv[(i, k)]) == 1)
            for k, seq in past.mach_seqs.items():
                for idx in range(len(seq) - 1):
                    ia, ib = seq[idx], seq[idx + 1]
                    parts.append(mdl.end_of(mode_itv[(ia, k)]) <= mdl.start_of(mode_itv[(ib, k)]))
            if parts:
                mdl.add(mdl.logical_not(mdl.logical_and(parts)))


def cp_solve_full(
    inst: cp_mod.Instance,
    horizon: int,
    rules: Dict[str, bool],
    start_sol: Optional[Solution],
    time_limit: float,
    workers: int,
    execfile: Optional[str],
) -> Tuple[Optional[Solution], float, str]:
    mdl, op_itv, mode_itv = cp_mod.build_cp_model(inst, horizon, rules)
    if start_sol is not None:
        mdl.set_starting_point(build_starting_point(inst, mdl, op_itv, mode_itv, start_sol))
    kwargs = {
        "TimeLimit": max(1.0, float(time_limit)),
        "Workers": max(1, int(workers)),
        "LogVerbosity": "Quiet",
    }
    if execfile:
        kwargs["execfile"] = execfile
    cpo_sol = mdl.solve(**kwargs)
    if cpo_sol:
        bounds = cpo_sol.get_objective_bounds()
        lb = float(bounds[0]) if bounds else 0.0
        return extract_solution(inst, cpo_sol, mode_itv), lb, cpo_sol.get_solve_status()
    status = cpo_sol.get_solve_status() if cpo_sol is not None else "Unknown"
    return None, 0.0, status


def cp_solve_sequential(
    inst: cp_mod.Instance,
    horizon: int,
    rules: Dict[str, bool],
    cs: List[ConstraintSpec],
    traj: TrajectoryList,
    start_sol: Optional[Solution],
    time_limit: float,
    workers: int,
    execfile: Optional[str],
) -> Tuple[List[Solution], bool]:
    """Algorithm 1 line 6: thu toàn bộ các nghiệm gặp được trong khi giải C ∪ C' ∪ C'_T."""
    mdl, op_itv, mode_itv = cp_mod.build_cp_model(inst, horizon, rules)
    apply_constraints(mdl, op_itv, mode_itv, cs, traj)
    if start_sol is not None:
        mdl.set_starting_point(build_starting_point(inst, mdl, op_itv, mode_itv, start_sol))

    kwargs = {
        "TimeLimit": max(1.0, float(time_limit)),
        "Workers": max(1, int(workers)),
        "LogVerbosity": "Quiet",
    }
    if execfile:
        kwargs["execfile"] = execfile

    found: List[Solution] = []
    solved_optimal = False
    msol = mdl.start_search(**kwargs)
    for cpo_sol in msol:
        if cpo_sol:
            found.append(extract_solution(inst, cpo_sol, mode_itv))
            if cpo_sol.get_solve_status() == "Optimal":
                solved_optimal = True
    last_status = msol.get_last_solution().get_solve_status() if (msol.get_last_solution() is not None) else "Unknown"
    if last_status == "Optimal":
        solved_optimal = True
    return found, solved_optimal


# ==============================================================================
# 5. ALGORITHM 1: ALNS-CP
# ==============================================================================

def run_alns_cp_paper(
    inst: cp_mod.Instance,
    horizon: int,
    rules: Dict[str, bool],
    n_elite: int = 200,
    n_traj: int = 25,
    max_no_imp: int = 50,
    delta: float = 0.1,
    gamma: int = 20,
    lam: float = 0.5,
    init_rho: float = 0.2,
    init_theta: float = 10.0,
    time_limit: float = 1000.0,
    workers: int = 4,
    seed: int = 42,
    execfile: Optional[str] = None,
    schedule_output: Optional[str] = None,
) -> Tuple[Optional[Solution], float, bool]:
    rng = random.Random(seed)
    t_start = time.perf_counter()

    elite = EliteSet(n_elite)
    traj = TrajectoryList(n_traj)
    op_scores = [100] * len(OPERATORS)

    rho = init_rho
    theta = init_theta
    gamma_opt = 0
    gamma_cnt = 0
    g = 0

    # Dòng 2: s = CPSolveFull(∅, C, θ)
    s, best_lb, init_status = cp_solve_full(
        inst, horizon, rules, None, min(theta, time_limit), workers, execfile
    )
    if s is None:
        print(f"[INIT] FAILED (status={init_status})", flush=True)
        return None, best_lb, False

    s_hat = s
    elite.add(s)
    elapsed = time.perf_counter() - t_start
    print(
        f"[INIT] t={elapsed:.2f}s | status={init_status} | Cmax={s_hat.cmax} | LB={best_lb:.2f} | "
        f"rho={rho:.2f} | theta={theta:.0f}s",
        flush=True,
    )
    if schedule_output:
        cp_mod.export_schedule_json(inst, s_hat.sched, rules, schedule_output)
    if init_status == "Optimal":
        return s_hat, best_lb, True

    it = 0
    while g < max_no_imp:
        elapsed = time.perf_counter() - t_start
        remaining = time_limit - elapsed
        if remaining <= 1.0:
            break
        it += 1

        # Pha 1: SelectOperator (Eq. 37)
        op_idx = select_operator(op_scores, rng)
        op_name, op_fn = OPERATORS[op_idx]

        # Pha 2: Constraint Extraction (C' ∪ C'_T)
        xi = sample_xi(inst.flexibility, rng)
        cs = op_fn(inst, s, rho, xi, elite, lam, rng)

        # Pha 3: CPSolveSequential(s, C ∪ C' ∪ C'_T, θ)
        iter_limit = min(theta, remaining)
        sol_set, is_opt = cp_solve_sequential(
            inst, horizon, rules, cs, traj, s, iter_limit, workers, execfile
        )
        if is_opt:
            gamma_opt += 1
        gamma_cnt += 1

        added_to_elite = False
        for s_prime in sol_set:
            if elite.add(s_prime):
                added_to_elite = True

        improved_global = False
        if sol_set:
            s = min(sol_set, key=lambda x: x.cmax)
            # Pha 4: Improvement Phase (Alg. 1 dòng 11–14)
            if s.cmax < s_hat.cmax:
                improved_global = True
                rem2 = time_limit - (time.perf_counter() - t_start)
                if rem2 > 1.0:
                    s_imp, lb_imp, _ = cp_solve_full(
                        inst, horizon, rules, s, min(theta, rem2), workers, execfile
                    )
                    if lb_imp > best_lb:
                        best_lb = lb_imp
                    if s_imp is not None and s_imp.cmax <= s.cmax:
                        s = s_imp
                g = 0
                traj.clear()
                s_hat = s
                if schedule_output:
                    cp_mod.export_schedule_json(inst, s_hat.sched, rules, schedule_output)
            else:
                g += 1
            traj.add(s)
            if elite.add(s):
                added_to_elite = True
        else:
            g += 1

        # Cập nhật điểm roulette-wheel (Mục 4.3, Eq. 37)
        if added_to_elite:
            op_scores[op_idx] += 1
        else:
            op_scores[op_idx] = max(1, op_scores[op_idx] - 1)

        # Cập nhật tham số tự thích nghi ρ, θ (Mục 5.1, Eq. 38)
        theta = max(1.0, theta + (1.0 if is_opt else -1.0))
        if gamma_cnt >= gamma:
            rho = rho + ((2.0 * gamma_opt - gamma) / gamma) * delta
            rho = max(0.05, min(0.95, rho))
            gamma_opt = 0
            gamma_cnt = 0

        elapsed = time.perf_counter() - t_start
        tag = "NEW BEST" if improved_global else ("ELITE" if added_to_elite else "-")
        print(
            f"[IT {it:4d}] t={elapsed:6.2f}s | {op_name:<14s} | |C'|={len(cs):4d} | "
            f"|S|={len(sol_set):2d} | s={s.cmax:4d} | best={s_hat.cmax:4d} | "
            f"g={g:2d}/{max_no_imp} | rho={rho:.2f} | th={theta:4.0f}s | "
            f"|RE|={len(elite):3d} | |RT|={len(traj.items):2d} | opt={int(is_opt)} | {tag}",
            flush=True,
        )

        if best_lb > 0 and s_hat.cmax <= best_lb:
            return s_hat, best_lb, True

    return s_hat, best_lb, (best_lb > 0 and s_hat.cmax <= best_lb)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ALNS-CP (đúng nguyên bản Kasapidis et al., EJOR 2025)"
    )
    parser.add_argument("instance", help="Đường dẫn file instance (.fjs)")
    parser.add_argument("--horizon", "--ub", dest="horizon", type=int, default=None,
                        help="Cận trên horizon H cho bước khởi tạo (mặc định: 2 * sum(p_max))")
    parser.add_argument("--workers", "--threads", dest="workers", type=int, default=4,
                        help="Số worker threads cho CP Optimizer (mặc định: 4)")
    parser.add_argument("--time-limit", type=float, default=1000.0,
                        help="Giới hạn thời gian mỗi run (mặc định: 1000s theo Mục 5.2)")
    parser.add_argument("--runs", type=int, default=1,
                        help="Số lần chạy độc lập lấy best (paper dùng 10)")
    # Các tham số cố định theo Mục 5.2
    parser.add_argument("--NE", type=int, default=200, help="Kích thước tập elite R_E (paper: 200)")
    parser.add_argument("--NT", type=int, default=25, help="Kích thước danh sách R_T (paper: 25)")
    parser.add_argument("--G", type=int, default=50, help="Số vòng không cải thiện tối đa (paper: 50)")
    parser.add_argument("--delta", type=float, default=0.1, help="Hệ số bước cập nhật ρ (paper: 0.1)")
    parser.add_argument("--gamma", type=int, default=20, help="Chu kỳ cập nhật ρ (paper: 20)")
    parser.add_argument("--lam", type=float, default=0.5, help="Tỷ lệ λ lấy mẫu từ R_E (paper: 0.5)")
    parser.add_argument("--init-rho", type=float, default=0.2, help="Giá trị khởi tạo ρ (mặc định: 0.2)")
    parser.add_argument("--init-theta", type=float, default=10.0, help="Giá trị khởi tạo θ giây (mặc định: 10)")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--execfile", type=str, default=None, help="Đường dẫn binary cpoptimizer (nếu cần)")
    parser.add_argument("--schedule-output", type=str, default=None, help="Ghi lịch tốt nhất ra JSON")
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

    inst = cp_mod.parse_fjs(args.instance)
    base_lb, default_ub = cp_mod.compute_base_bounds(inst)
    H = args.horizon if args.horizon is not None else default_ub

    print(
        f"[INST] {args.instance}: {inst.n_jobs} jobs, {len(inst.ops)} ops, "
        f"{inst.n_mach} machines, flex={inst.flexibility}, {inst.n_tool} tools, "
        f"{inst.n_util} utils, {inst.n_wip} wip, {inst.n_arb} resources\n"
        f"Algorithm       : ALNS-CP (Kasapidis et al., EJOR 2025)\n"
        f"Params (5.2)    : NE={args.NE}, NT={args.NT}, G={args.G}, delta={args.delta}, "
        f"gamma={args.gamma}, lam={args.lam}\n"
        f"Initial bounds  : [LB_base={base_lb}, H={H}] | workers={args.workers} | "
        f"runs={args.runs} | limit={args.time_limit}s/run",
        flush=True,
    )

    global_best: Optional[Solution] = None
    global_lb = 0.0
    global_opt = False
    t_all = time.perf_counter()

    for r in range(args.runs):
        run_seed = args.seed + r
        if args.runs > 1:
            print(f"\n--- RUN {r + 1}/{args.runs} (seed={run_seed}) ---", flush=True)
        sol, lb, is_opt = run_alns_cp_paper(
            inst=inst,
            horizon=H,
            rules=rules,
            n_elite=args.NE,
            n_traj=args.NT,
            max_no_imp=args.G,
            delta=args.delta,
            gamma=args.gamma,
            lam=args.lam,
            init_rho=args.init_rho,
            init_theta=args.init_theta,
            time_limit=args.time_limit,
            workers=args.workers,
            seed=run_seed,
            execfile=args.execfile,
            schedule_output=None,
        )
        if lb > global_lb:
            global_lb = lb
        if sol is not None and (global_best is None or sol.cmax < global_best.cmax):
            global_best = sol
            global_opt = is_opt
            if args.schedule_output:
                cp_mod.export_schedule_json(inst, global_best.sched, rules, args.schedule_output)

    elapsed = time.perf_counter() - t_all
    if global_best is not None:
        gap = ((global_best.cmax - global_lb) / global_lb * 100.0) if global_lb > 0 else 0.0
        print(
            f"[RESULT] Cmax={global_best.cmax} | LB={global_lb:.2f} | "
            f"OPTIMAL={'true' if global_opt else 'false'} | gap={gap:.2f}% | elapsed={elapsed:.2f}s"
        )
        if args.schedule_output:
            print(f"[OUT] Saved best schedule to {args.schedule_output}")
    else:
        print(f"[RESULT] NO SOLUTION | elapsed={elapsed:.2f}s")
        sys.exit(1)


if __name__ == "__main__":
    main()
