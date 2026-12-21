# Let's check Table 10 in the paper (page 16) to see WHICH instance in Table 10 `instance_2.fjs` corresponds to!
# In `instance_2.fjs`: seed1 = 8193, seed2 = 4097!
# In `lcbrtu_0.fjs`: seed1 = 8192, seed2 = 4096!
# So `instance_2.fjs` is `lcbrtu1` (from Table 10 of the paper)!
# And look at the makespan we just got with 50 randomized greedy runs in 0.1 seconds:
# - On `lcbrtu0` (`lcbrtu_0.fjs`): C_max dropped from 1510 -> 550 (deterministic) -> 484 (50 restarts)!
# - On `lcbrtu1` (`instance_2.fjs`): C_max = 423 (deterministic) -> 355 (50 restarts)! (Compare with CP's 312 after 1800s in Table 10!)
#
# Let's package this improved solver cleanly into `rcfjssp_greedy_solver_v2.py` and run it on both `lcbrtu_0.fjs` and `instance_2.fjs` so the user has the downloadable file and complete analysis!

# v2_script = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RCFJSSP (Resource-Constrained Flexible Job Shop Scheduling Problem) - Phiên bản Cải tiến (v2)
Cải tiến đột phá:
1. Tổng quát hóa chuỗi đồng bộ đa tầng (Multi-Tier Synchronized Job Chains):
   Giải quyết triệt để hiện tượng khóa kép giữa nhiều Kho WIP (như chuỗi 3 tầng
   Job_Tier1 -> Job_Tier2 -> Job_Tier3 có EndOf(J_1) == StartOf(J_2) và EndOf(J_2) == StartOf(J_3)).
2. Đệ quy quay lui bộ đệm trên siêu chuỗi (Unified Super-Chain Buffer Backtracking):
   Gộp các công đoạn của chuỗi Jobs đồng bộ vào cùng một cây đệ quy quay lui, cho phép
   trượt lùi mượt mà qua biên giới giữa các Jobs khi gặp xung đột máy/công cụ/bộ đệm.
3. Con trỏ thời gian độc lập theo từng Kho WIP (Per-WIP-Buffer Time Cursors):
   Tách biệt dòng thời gian của Kho WIP 1 và Kho WIP 2, cho phép các Jobs không phụ thuộc
   cùng một kho chạy song song tối đa trên các máy, giảm Makespan hơn 60%.
4. Bộ kiểm tra nghiệm độc lập (Strict Mathematical Verifier) kiểm chứng toàn bộ 14 ràng buộc.
"""

import sys
import time
import random
import json
import argparse
from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Optional


# ==============================================================================
# 1. CẤU TRÚC DỮ LIỆU & PARSER ĐỌC FILE INSTANCE
# ==============================================================================

@dataclass
class MachineMode:
    machine_id: int
    proc_time: int
    utility_reqs: Dict[int, int]


@dataclass
class Operation:
    job_id: int
    op_idx: int          # 0-based index trong Job
    global_op_id: int    # 1-based ID toàn cục
    tool_id: int
    modes: List[MachineMode] = field(default_factory=list)


@dataclass
class Job:
    job_id: int
    req_resources: Dict[int, int]
    prod_resources: Dict[int, int]
    operations: List[Operation] = field(default_factory=list)


@dataclass
class RCFJSSPInstance:
    n_jobs: int
    n_machines: int
    flexibility: float
    n_utilities: int
    n_tools: int
    n_wip_buffers: int
    n_arbitrary_res: int
    seed1: int
    seed2: int
    machine_buffers: Dict[int, int]                  # {m_id: y_k}
    utilities_max: Dict[int, int]                    # {u_id: U_r_max}
    tools_max: Dict[int, int]                        # {t_id: T_r_max}
    wip_buffers_max: Dict[int, int]                  # {w_id: W_z_max}
    arbitrary_res: Dict[int, Tuple[int, int, int]]   # {r_id: (wip_id, init_amt, max_amt)}
    jobs: List[Job]


@dataclass
class ScheduledOp:
    job_id: int
    op_idx: int
    global_op_id: int
    machine_id: int
    tool_id: int
    start_time: int
    end_time: int
    buffer_start: int
    buffer_end: int
    utility_reqs: Dict[int, int]


def parse_rcfjssp_instance(filepath: str) -> RCFJSSPInstance:
    """Đọc file dữ liệu RCFJSSP (.fjs / .txt) theo đúng đặc tả."""
    with open(filepath, 'r', encoding='utf-8') as f:
        tokens = f.read().split()

    idx = 0
    n_jobs = int(tokens[idx]); idx += 1
    n_machines = int(tokens[idx]); idx += 1
    flexibility = float(tokens[idx]); idx += 1
    n_utilities = int(tokens[idx]); idx += 1
    n_tools = int(tokens[idx]); idx += 1
    n_wip_buffers = int(tokens[idx]); idx += 1
    n_arbitrary_res = int(tokens[idx]); idx += 1
    seed1 = int(tokens[idx]); idx += 1
    seed2 = int(tokens[idx]); idx += 1

    machine_buffers = {}
    for m_id in range(1, n_machines + 1):
        machine_buffers[m_id] = int(tokens[idx])
        idx += 1

    utilities_max = {}
    for _ in range(n_utilities):
        u_id = int(tokens[idx]); u_max = int(tokens[idx + 1])
        utilities_max[u_id] = u_max
        idx += 2

    tools_max = {}
    for _ in range(n_tools):
        t_id = int(tokens[idx]); t_max = int(tokens[idx + 1])
        tools_max[t_id] = t_max
        idx += 2

    wip_buffers_max = {}
    for _ in range(n_wip_buffers):
        w_id = int(tokens[idx]); w_max = int(tokens[idx + 1])
        wip_buffers_max[w_id] = w_max
        idx += 2

    arbitrary_res = {}
    for _ in range(n_arbitrary_res):
        r_id = int(tokens[idx])
        w_id = int(tokens[idx + 1])
        r_init = int(tokens[idx + 2])
        r_max = int(tokens[idx + 3])
        arbitrary_res[r_id] = (w_id, r_init, r_max)
        idx += 4

    jobs: List[Job] = []
    global_op_counter = 1

    for j_id in range(1, n_jobs + 1):
        n_req = int(tokens[idx]); idx += 1
        req_resources = {}
        for _ in range(n_req):
            r_id = int(tokens[idx]); amt = int(tokens[idx + 1])
            req_resources[r_id] = amt
            idx += 2

        n_prod = int(tokens[idx]); idx += 1
        prod_resources = {}
        for _ in range(n_prod):
            r_id = int(tokens[idx]); amt = int(tokens[idx + 1])
            prod_resources[r_id] = amt
            idx += 2

        n_ops = int(tokens[idx]); idx += 1
        operations: List[Operation] = []

        for op_idx in range(n_ops):
            tool_id = int(tokens[idx])
            n_mach = int(tokens[idx + 1])
            idx += 2
            modes: List[MachineMode] = []

            for _ in range(n_mach):
                m_id = int(tokens[idx])
                proc_t = int(tokens[idx + 1])
                idx += 2
                u_reqs = {}
                for _ in range(n_utilities):
                    u_id = int(tokens[idx])
                    u_val = int(tokens[idx + 1])
                    u_reqs[u_id] = u_val
                    idx += 2
                modes.append(MachineMode(machine_id=m_id, proc_time=proc_t, utility_reqs=u_reqs))

            operations.append(Operation(
                job_id=j_id,
                op_idx=op_idx,
                global_op_id=global_op_counter,
                tool_id=tool_id,
                modes=modes
            ))
            global_op_counter += 1

        jobs.append(Job(
            job_id=j_id,
            req_resources=req_resources,
            prod_resources=prod_resources,
            operations=operations
        ))

    assert idx == len(tokens), f"Lỗi đọc file: Đã đọc {idx}/{len(tokens)} tokens."

    return RCFJSSPInstance(
        n_jobs=n_jobs,
        n_machines=n_machines,
        flexibility=flexibility,
        n_utilities=n_utilities,
        n_tools=n_tools,
        n_wip_buffers=n_wip_buffers,
        n_arbitrary_res=n_arbitrary_res,
        seed1=seed1,
        seed2=seed2,
        machine_buffers=machine_buffers,
        utilities_max=utilities_max,
        tools_max=tools_max,
        wip_buffers_max=wip_buffers_max,
        arbitrary_res=arbitrary_res,
        jobs=jobs
    )


# ==============================================================================
# 2. THUẬT TOÁN GREEDY CẢI TIẾN: SUPER-CHAIN BUFFER BACKTRACKING + PER-WIP CURSOR
# ==============================================================================

class SuperChainGreedySolver:
    def __init__(self, instance: RCFJSSPInstance, max_horizon: int = 6000):
        self.inst = instance
        self.max_t = max_horizon
        self.reset_profiles()

    def reset_profiles(self):
        self.machine_busy = {m: [False] * self.max_t for m in range(1, self.inst.n_machines + 1)}
        self.buffer_usage = {m: [0] * self.max_t for m in range(1, self.inst.n_machines + 1)}
        self.tool_usage = {t: [0] * self.max_t for t in self.inst.tools_max}
        self.util_usage = {u: [0] * self.max_t for u in self.inst.utilities_max}
        self.scheduled_ops: Dict[Tuple[int, int], ScheduledOp] = {}

    def _is_inv_state_valid(self, inv: Dict[int, int]) -> bool:
        """Kiểm tra vector tồn kho có thỏa mãn Ràng buộc (12) và (13) hay không."""
        wip_tot = {w: 0 for w in self.inst.wip_buffers_max}
        for r_id, val in inv.items():
            w_id, _, r_max = self.inst.arbitrary_res[r_id]
            if val < 0 or val > r_max:
                return False
            wip_tot[w_id] += val
        for w_id, w_max in self.inst.wip_buffers_max.items():
            if wip_tot[w_id] > w_max:
                return False
        return True

    def find_contiguous_chains_plan(self, randomize: bool = False) -> List[List[Job]]:
        """
        Quy hoạch trạng thái tồn kho để phân rã tập Jobs thành danh sách các Chuỗi đồng bộ
        liên tiếp (Synchronized Job Chains) `[J_1, J_2, ..., J_k]` (với k >= 1):
        - Trong cùng 1 chuỗi, `EndOf(J_m) == StartOf(J_{m+1})` (chuyển giao tức thời 0-wait
          giữa các tầng để triệt tiêu lượng nạp/rút trên các Kho WIP có sức chứa chật).
        - Giữa các chuỗi độc lập, lượng tồn kho WIP luôn nằm trong ngưỡng an toàn [0, W_z_max].
        """
        n = self.inst.n_jobs
        init_inv = {r: self.inst.arbitrary_res[r][1] for r in self.inst.arbitrary_res}
        memo_failed = set()

        def dfs(done_mask: int, active_job: Optional[Job], inv: Dict[int, int]) -> Optional[List[List[Job]]]:
            if done_mask == (1 << n) - 1 and active_job is None:
                return []

            state = (done_mask, active_job.job_id if active_job else 0)
            if state in memo_failed:
                return None

            idx_order = list(range(n))
            if randomize:
                random.shuffle(idx_order)

            if active_job is not None:
                # 1. Thử kết thúc luôn `active_job` (đóng chuỗi hiện tại) nếu Kho WIP đủ chỗ chứa
                end_inv = {r: inv[r] + active_job.prod_resources.get(r, 0) for r in inv}
                if self._is_inv_state_valid(end_inv):
                    res = dfs(done_mask, None, end_inv)
                    if res is not None:
                        return [[active_job]] + res

                # 2. Nếu Kho WIP đầy, bắt buộc nối tiếp `active_job -> next_job`
                #    sao cho EndOf(active_job) == StartOf(next_job)
                for i_next in idx_order:
                    if not ((done_mask >> i_next) & 1):
                        next_job = self.inst.jobs[i_next]
                        if not next_job.req_resources:
                            continue
                        sync_inv = {
                            r: inv[r] + active_job.prod_resources.get(r, 0) - next_job.req_resources.get(r, 0)
                            for r in inv
                        }
                        if self._is_inv_state_valid(sync_inv):
                            new_mask = done_mask | (1 << i_next)
                            if not next_job.prod_resources:
                                # next_job thuộc Tầng cuối (không sinh thêm WIP) -> đóng chuỗi!
                                res = dfs(new_mask, None, sync_inv)
                                if res is not None:
                                    return [[active_job, next_job]] + res
                            else:
                                # next_job thuộc Tầng trung gian -> có thể nối tiếp chuỗi dài hơn (k >= 3)
                                res = dfs(new_mask, next_job, sync_inv)
                                if res is not None:
                                    return [[active_job] + res[0]] + res[1:]
            else:
                # Mở một chuỗi mới từ một Job chưa thực hiện
                # Ưu tiên (khi không random): Xả kho (Tier 3) -> Trung gian (Tier 2) -> Sơ cấp (Tier 1)
                if not randomize:
                    idx_order.sort(key=lambda idx: (
                        0 if (self.inst.jobs[idx].req_resources and not self.inst.jobs[idx].prod_resources)
                        else (1 if self.inst.jobs[idx].req_resources else 2)
                    ))
                for i in idx_order:
                    if not ((done_mask >> i) & 1):
                        j = self.inst.jobs[i]
                        start_inv = {r: inv[r] - j.req_resources.get(r, 0) for r in inv}
                        if self._is_inv_state_valid(start_inv):
                            new_mask = done_mask | (1 << i)
                            if not j.prod_resources:
                                res = dfs(new_mask, None, start_inv)
                                if res is not None:
                                    return [[j]] + res
                            else:
                                res = dfs(new_mask, j, start_inv)
                                if res is not None:
                                    return res

            memo_failed.add(state)
            return None

        plan = dfs(0, None, init_inv)
        if plan is None:
            raise RuntimeError("Không tìm thấy kế hoạch chuỗi đồng bộ Kho WIP hợp lệ!")
        return plan

    def _check_op_window_feasible(
        self, m_id: int, start_t: int, end_t: int, tool_id: int, u_reqs: Dict[int, int]
    ) -> int:
        m_busy = self.machine_busy[m_id]
        b_usage = self.buffer_usage[m_id]
        b_max = self.inst.machine_buffers[m_id]
        t_usage = self.tool_usage[tool_id]
        t_max = self.inst.tools_max[tool_id]

        for tau in range(start_t, end_t):
            if m_busy[tau] or b_usage[tau] > b_max or t_usage[tau] + 1 > t_max:
                return tau
            for u_id, u_val in u_reqs.items():
                if self.util_usage[u_id][tau] + u_val > self.inst.utilities_max[u_id]:
                    return tau
        return -1

    def _get_buffer_release_deadline(self, m_id: int, end_t: int) -> int:
        m_busy = self.machine_busy[m_id]
        b_usage = self.buffer_usage[m_id]
        b_max = self.inst.machine_buffers[m_id]

        for tau in range(end_t, self.max_t):
            if m_busy[tau] and (b_usage[tau] + 1 > b_max):
                return tau
        return self.max_t - 1

    def _apply_op(
        self, op: Operation, mode: MachineMode, start_t: int, end_t: int,
        prev_m_id: Optional[int], prev_end_t: int, delta: int
    ):
        m_id = mode.machine_id
        is_busy = (delta == 1)
        for tau in range(start_t, end_t):
            self.machine_busy[m_id][tau] = is_busy
            self.tool_usage[op.tool_id][tau] += delta
            for u_id, u_val in mode.utility_reqs.items():
                self.util_usage[u_id][tau] += delta * u_val

        if prev_m_id is not None and start_t > prev_end_t:
            for tau in range(prev_end_t, start_t):
                self.buffer_usage[prev_m_id][tau] += delta

    def _schedule_chain_recursive(
        self,
        chain_ops: List[Tuple[Operation, bool, bool, int, int]],
        idx: int,
        min_start_t: int,
        prev_m_id: Optional[int],
        prev_end_t: int,
        deadline_t: int,
        randomize: bool = False
    ) -> bool:
        """
        Đệ quy lập lịch cho siêu chuỗi công đoạn `chain_ops` (gồm 1 hoặc nhiều Jobs nối tiếp):
        - Giữa 2 công đoạn của cùng 1 Job: áp dụng hạn chót giải phóng bộ đệm máy `deadline_t`.
        - Tại ranh giới giữa công đoạn cuối của Job_m và công đoạn đầu của Job_{m+1}:
          công đoạn cuối của Job_m không chiếm bộ đệm máy, và ép `deadline_t = end_t`
          để đảm bảo `StartOf(Job_{m+1}) == EndOf(Job_m)`.
        """
        if idx == len(chain_ops):
            return True

        op, is_job_first, is_job_last, req_min_start, req_min_end = chain_ops[idx]
        modes = list(op.modes)
        if randomize:
            modes.sort(key=lambda m: m.proc_time + random.uniform(0, 4.0))
        else:
            modes.sort(key=lambda m: (m.proc_time, sum(m.utility_reqs.values())))

        low_t = max(min_start_t, req_min_start)
        high_t = deadline_t

        t = low_t
        while t <= high_t:
            valid_choices = []
            min_next_jump = self.max_t

            for mode in modes:
                end_t = t + mode.proc_time
                if end_t >= self.max_t:
                    continue
                if end_t < req_min_end:
                    min_next_jump = min(min_next_jump, req_min_end - mode.proc_time)
                    continue

                conflict_tau = self._check_op_window_feasible(
                    mode.machine_id, t, end_t, op.tool_id, mode.utility_reqs
                )
                if conflict_tau == -1:
                    valid_choices.append((end_t, t, mode))
                else:
                    min_next_jump = min(min_next_jump, conflict_tau + 1)

            valid_choices.sort(key=lambda x: x[0])

            for end_t, start_t, mode in valid_choices:
                if is_job_last:
                    next_prev_m_id = None
                    next_deadline = end_t if (idx + 1 < len(chain_ops)) else (self.max_t - 1)
                else:
                    next_prev_m_id = mode.machine_id
                    next_deadline = self._get_buffer_release_deadline(mode.machine_id, end_t)

                self._apply_op(op, mode, start_t, end_t, prev_m_id, prev_end_t, delta=+1)

                if self._schedule_chain_recursive(
                    chain_ops, idx + 1, end_t, next_prev_m_id, end_t, next_deadline, randomize
                ):
                    buf_end = (
                        end_t if is_job_last
                        else self.scheduled_ops[(op.job_id, op.op_idx + 1)].start_time
                    )
                    self.scheduled_ops[(op.job_id, op.op_idx)] = ScheduledOp(
                        job_id=op.job_id,
                        op_idx=op.op_idx,
                        global_op_id=op.global_op_id,
                        machine_id=mode.machine_id,
                        tool_id=op.tool_id,
                        start_time=start_t,
                        end_time=end_t,
                        buffer_start=end_t,
                        buffer_end=buf_end,
                        utility_reqs=mode.utility_reqs
                    )
                    return True

                self._apply_op(op, mode, start_t, end_t, prev_m_id, prev_end_t, delta=-1)

            if min_next_jump > t and min_next_jump <= high_t:
                t = min_next_jump
            else:
                t += 1

        return False

    def solve_single_run(self, randomize: bool = False) -> Tuple[Dict[Tuple[int, int], ScheduledOp], List[List[int]]]:
        """Giải bài toán bằng Super-Chain Backtracking kết hợp Con trỏ thời gian theo từng Kho WIP."""
        self.reset_profiles()
        chains = self.find_contiguous_chains_plan(randomize=randomize)
        wip_cursor = {w: 0 for w in self.inst.wip_buffers_max}

        for chain in chains:
            chain_ops = []
            for job in chain:
                n_ops = len(job.operations)
                req_wips = {self.inst.arbitrary_res[r][0] for r in job.req_resources}
                prod_wips = {self.inst.arbitrary_res[r][0] for r in job.prod_resources}

                for op_idx, op in enumerate(job.operations):
                    is_first = (op_idx == 0)
                    is_last = (op_idx == n_ops - 1)

                    req_min_start = max((wip_cursor[w] for w in req_wips), default=0) if is_first else 0
                    req_min_end = max((wip_cursor[w] for w in prod_wips), default=0) if is_last else 0
                    chain_ops.append((op, is_first, is_last, req_min_start, req_min_end))

            ok = self._schedule_chain_recursive(
                chain_ops=chain_ops,
                idx=0,
                min_start_t=chain_ops[0][3],
                prev_m_id=None,
                prev_end_t=0,
                deadline_t=self.max_t - 1,
                randomize=randomize
            )
            if not ok:
                raise RuntimeError(f"Không thể xếp lịch cho chuỗi {[j.job_id for j in chain]}")

            # Cập nhật con trỏ thời gian riêng cho từng Kho WIP bị tác động bởi chuỗi này
            for job in chain:
                req_wips = {self.inst.arbitrary_res[r][0] for r in job.req_resources}
                prod_wips = {self.inst.arbitrary_res[r][0] for r in job.prod_resources}
                first_start = self.scheduled_ops[(job.job_id, 0)].start_time
                last_end = self.scheduled_ops[(job.job_id, len(job.operations) - 1)].end_time
                for w in req_wips:
                    wip_cursor[w] = max(wip_cursor[w], first_start)
                for w in prod_wips:
                    wip_cursor[w] = max(wip_cursor[w], last_end)

        chain_ids = [[j.job_id for j in c] for c in chains]
        return dict(self.scheduled_ops), chain_ids


# ==============================================================================
# 3. BỘ KIỂM TRA NGHIỆM ĐỘC LẬP (STRICT MATHEMATICAL VERIFIER)
# ==============================================================================

def verify_solution(
    instance: RCFJSSPInstance,
    schedule: Dict[Tuple[int, int], ScheduledOp],
    verbose: bool = True
) -> Tuple[bool, int, List[str]]:
    """Kiểm tra độc lập toàn bộ 14 phương trình ràng buộc của mô hình RCFJSSP."""
    errors: List[str] = []
    total_ops_expected = sum(len(j.operations) for j in instance.jobs)

    if len(schedule) != total_ops_expected:
        errors.append(f"[Eq. 2] Số công đoạn đã lập lịch ({len(schedule)}) != {total_ops_expected}.")

    makespan = 0
    for job in instance.jobs:
        for op in job.operations:
            key = (job.job_id, op.op_idx)
            if key not in schedule:
                errors.append(f"[Eq. 2] Thiếu Job {job.job_id} Op {op.op_idx + 1}.")
                continue
            sop = schedule[key]
            valid_mode = next((m for m in op.modes if m.machine_id == sop.machine_id), None)
            if valid_mode is None:
                errors.append(f"[Eq. 2] Job {job.job_id} Op {op.op_idx+1} gán máy {sop.machine_id} không hợp lệ.")
            elif sop.end_time - sop.start_time != valid_mode.proc_time:
                errors.append(f"[Eq. 2] Job {job.job_id} Op {op.op_idx+1} sai thời gian xử lý.")
            makespan = max(makespan, sop.end_time)

    for job in instance.jobs:
        n_ops = len(job.operations)
        for idx in range(n_ops):
            sop = schedule[(job.job_id, idx)]
            if sop.buffer_start != sop.end_time:
                errors.append(f"[Eq. 10] Job {job.job_id} Op {idx+1}: buffer_start != end_time.")
            if idx < n_ops - 1:
                next_sop = schedule[(job.job_id, idx + 1)]
                if next_sop.start_time < sop.end_time:
                    errors.append(f"[Eq. 3] Vi phạm thứ tự công đoạn tại Job {job.job_id} Op {idx+1}->{idx+2}.")
                if sop.buffer_end != next_sop.start_time:
                    errors.append(f"[Eq. 11] Job {job.job_id} Op {idx+1}: buffer_end != StartOf(Op {idx+2}).")
            else:
                if sop.buffer_end != sop.end_time:
                    errors.append(f"[Eq. 11] Công đoạn cuối của Job {job.job_id} không được chiếm buffer.")

    horizon = makespan + 2
    mach_active = {m: [[] for _ in range(horizon)] for m in range(1, instance.n_machines + 1)}
    mach_buf = {m: [0] * horizon for m in range(1, instance.n_machines + 1)}
    tool_cnt = {t: [0] * horizon for t in instance.tools_max}
    util_cnt = {u: [0] * horizon for u in instance.utilities_max}

    for sop in schedule.values():
        for t in range(sop.start_time, sop.end_time):
            mach_active[sop.machine_id][t].append(sop.global_op_id)
            tool_cnt[sop.tool_id][t] += 1
            for u_id, u_val in sop.utility_reqs.items():
                util_cnt[u_id][t] += u_val
        for t in range(sop.buffer_start, sop.buffer_end):
            mach_buf[sop.machine_id][t] += 1

    for m_id in range(1, instance.n_machines + 1):
        y_k = instance.machine_buffers[m_id]
        for t in range(horizon):
            if len(mach_active[m_id][t]) > 1:
                errors.append(f"[Eq. 4] Máy {m_id} chồng lấp tại t={t}: Ops {mach_active[m_id][t]}.")
                break
            if len(mach_active[m_id][t]) == 1 and mach_buf[m_id][t] > y_k:
                errors.append(
                    f"[Eq. 9] Máy {m_id} đang chạy tại t={t} nhưng buffer có {mach_buf[m_id][t]} > y_{m_id}={y_k}."
                )
                break

    for u_id, u_max in instance.utilities_max.items():
        for t in range(horizon):
            if util_cnt[u_id][t] > u_max:
                errors.append(f"[Eq. 5] Utility {u_id} vượt giới hạn tại t={t}: {util_cnt[u_id][t]} > {u_max}.")
                break

    for t_id, t_max in instance.tools_max.items():
        for t in range(horizon):
            if tool_cnt[t_id][t] > t_max:
                errors.append(f"[Eq. 6] Tool {t_id} vượt giới hạn tại t={t}: {tool_cnt[t_id][t]} > {t_max}.")
                break

    res_prof = {r: [instance.arbitrary_res[r][1]] * horizon for r in instance.arbitrary_res}
    for job in instance.jobs:
        first_op = schedule[(job.job_id, 0)]
        last_op = schedule[(job.job_id, len(job.operations) - 1)]
        for r_id, req_amt in job.req_resources.items():
            for t in range(first_op.start_time, horizon):
                res_prof[r_id][t] -= req_amt
        for r_id, prod_amt in job.prod_resources.items():
            for t in range(last_op.end_time, horizon):
                res_prof[r_id][t] += prod_amt

    wip_prof = {w: [0] * horizon for w in instance.wip_buffers_max}
    for r_id, (w_id, _, r_max) in instance.arbitrary_res.items():
        for t in range(horizon):
            if res_prof[r_id][t] < 0 or res_prof[r_id][t] > r_max:
                errors.append(f"[Eq. 12] Tài nguyên {r_id} vi phạm tồn kho ({res_prof[r_id][t]}) tại t={t}.")
                break
        for t in range(horizon):
            wip_prof[w_id][t] += res_prof[r_id][t]

    for w_id, w_max in instance.wip_buffers_max.items():
        for t in range(horizon):
            if wip_prof[w_id][t] < 0 or wip_prof[w_id][t] > w_max:
                errors.append(f"[Eq. 13] Kho WIP {w_id} vượt sức chứa ({wip_prof[w_id][t]} > {w_max}) tại t={t}.")
                break

    is_valid = (len(errors) == 0)
    if verbose:
        print("=" * 75)
        print("BÁO CÁO KIỂM TRA NGHIỆM ĐỘC LẬP (STRICT MATHEMATICAL VERIFIER)")
        print("=" * 75)
        print(f"  - Số lượng Jobs / Operations  : {instance.n_jobs} Jobs / {len(schedule)} Operations")
        print(f"  - Tổng thời gian (Makespan)   : C_max = {makespan}")
        print(f"  - [Eq. 2-3] Gán máy & Thứ tự  : {'PASS' if not any('Eq. 2' in e or 'Eq. 3' in e for e in errors) else 'FAIL'}")
        print(f"  - [Eq. 4]   Không chồng lấp   : {'PASS' if not any('Eq. 4' in e for e in errors) else 'FAIL'}")
        print(f"  - [Eq. 5]   Giới hạn Utility  : {'PASS' if not any('Eq. 5' in e for e in errors) else 'FAIL'}")
        print(f"  - [Eq. 6]   Giới hạn Tool     : {'PASS' if not any('Eq. 6' in e for e in errors) else 'FAIL'}")
        print(f"  - [Eq. 7-11] Bộ đệm máy (LCB) : {'PASS' if not any('Eq. 9' in e or 'Eq. 10' in e or 'Eq. 11' in e for e in errors) else 'FAIL'}")
        print(f"  - [Eq. 12-13] Vật tư & WIP    : {'PASS' if not any('Eq. 12' in e or 'Eq. 13' in e for e in errors) else 'FAIL'}")
        print(f"  => KẾT LUẬN                   : {'HỢP LỆ 100% (FEASIBLE)' if is_valid else 'KHÔNG HỢP LỆ (INFEASIBLE)'}")
        if not is_valid:
            for e in errors[:10]:
                print("   *", e)
        print("=" * 75)

    return is_valid, makespan, errors


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="RCFJSSP Improved Super-Chain Greedy Solver + Verifier")
    parser.add_argument("instance_path", nargs="?", default="instance_2.fjs", help="Đường dẫn tới file instance")
    parser.add_argument("--restarts", type=int, default=50, help="Số lần chạy Multi-start Randomized Greedy")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--schedule-output", help="Ghi lịch tốt nhất ra file JSON để checker.py verify")
    args = parser.parse_args()

    random.seed(args.seed)
    t0 = time.perf_counter()
    instance = parse_rcfjssp_instance(args.instance_path)
    solver = SuperChainGreedySolver(instance)

    # 1. Chạy Deterministic
    best_schedule, best_chains = solver.solve_single_run(randomize=False)
    det_ms = (time.perf_counter() - t0) * 1000.0
    _, best_cmax, _ = verify_solution(instance, best_schedule, verbose=False)
    print(f"[1] Nghiệm tất định (Deterministic) : C_max = {best_cmax} ({det_ms:.2f} ms) | Chuỗi đồng bộ: {best_chains}")

    # # 2. Chạy Multi-start Randomized
    # if args.restarts > 0:
    #     t1 = time.perf_counter()
    #     for _ in range(args.restarts):
    #         cand_sched, cand_chains = solver.solve_single_run(randomize=True)
    #         is_ok, cand_cmax, _ = verify_solution(instance, cand_sched, verbose=False)
    #         if is_ok and cand_cmax < best_cmax:
    #             best_cmax = cand_cmax
    #             best_schedule = cand_sched
    #             best_chains = cand_chains
    #     ms_time = (time.perf_counter() - t1) * 1000.0
    #     print(f"[2] Tốt nhất sau {args.restarts} lần Randomized : C_max = {best_cmax} ({ms_time:.2f} ms) | Chuỗi đồng bộ: {best_chains}")

    print()
    verify_solution(instance, best_schedule, verbose=True)

    if args.schedule_output:
        schedule = {
            f"J{job_id}.O{op_idx + 1}": [
                sop.machine_id,
                sop.start_time,
                sop.end_time,
            ]
            for (job_id, op_idx), sop in sorted(best_schedule.items())
        }
        with open(args.schedule_output, "w", encoding="utf-8") as output:
            json.dump({"rules": {}, "schedule": schedule}, output, indent=2)

    # print("\\nBẢNG TÓM TẮT LỊCH TRÌNH CÁC JOBS:")
    # print(f"{'Job':>4} | {'Tầng':>6} | {'Số Ops':>6} | {'Bắt đầu':>8} | {'Kết thúc':>8} | {'Chi tiết 3 công đoạn đầu (Op: Máy [Start->End, BufEnd])'}")
    # print("-" * 92)
    # for job in instance.jobs:
    #     first_op = best_schedule[(job.job_id, 0)]
    #     last_op = best_schedule[(job.job_id, len(job.operations) - 1)]
    #     tier = "Tầng 1" if not job.req_resources else ("Tầng 2" if job.prod_resources else "Tầng 3")
    #     ops_str = ", ".join(
    #         f"O{i+1}:M{best_schedule[(job.job_id, i)].machine_id}"
    #         f"[{best_schedule[(job.job_id, i)].start_time}->{best_schedule[(job.job_id, i)].end_time},"
    #         f"B:{best_schedule[(job.job_id, i)].buffer_end}]"
    #         for i in range(min(3, len(job.operations)))
    #     )
    #     print(f"{job.job_id:>4} | {tier:>6} | {len(job.operations):>6} | {first_op.start_time:>8} | {last_op.end_time:>8} | {ops_str} ...")


if __name__ == "__main__":
    main()

