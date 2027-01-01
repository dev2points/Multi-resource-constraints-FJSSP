#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Trình sinh instance RCFJSSP (.fjs) chuẩn định dạng tương thích với:
  - checker.py
  - main.py
  - greedy2.py
  - multi_process/rcfjssp_mt.exe

Đã sửa 4 lỗi từ bản cũ:
  1. Đúng thứ tự header: n_jobs n_mach flex n_util n_tool n_wip n_arb seed1 seed2
  2. Đúng thứ tự block tài nguyên: Utilities TRƯỚC, Tools SAU
  3. Bỏ token thừa `num_tools_req` ở từng operation (chuẩn: [tool_id] [n_modes] ...)
  4. Sửa vòng lặp range() và bổ sung 3 nhóm độ khó (easy / medium / hard) = 30 instance

Chạy:
  python generate_instance.py --output-dir generated_lcbrtu --verify
"""

import argparse
import os
import random
import subprocess
import sys
import tempfile
from typing import Dict, List, Tuple


DIFFICULTY_PROFILES: Dict[str, dict] = {
    "easy": dict(
        count=10,
        l_range=(8, 10),
        m_range=(5, 7),
        p_range=(5, 18),
        f_range=(2.8, 3.2),
        lt_range=(1, 3),
        lu_range=(1, 2),
        ur_choices=(80, 90, 100),
        u_use_range=(1, 5),
        lw=2,
        lr=8,
        yk_range=(1, 3),
        ops_per_job_range=(6, 9),
        tool_cap_ratio=(0.28, 0.42),
        wip_ratio_range=(0.75, 0.95),
        consume_ratio=0.80,
    ),
    "med": dict(
        count=10,
        l_range=(10, 13),
        m_range=(5, 9),
        p_range=(5, 20),
        f_range=(2.85, 3.15),
        lt_range=(1, 4),
        lu_range=(1, 2),
        ur_choices=(80, 90, 100),
        u_use_range=(1, 5),
        lw=2,
        lr=8,
        yk_range=(0, 3),
        ops_per_job_range=(8, 11),
        tool_cap_ratio=(0.20, 0.34),
        wip_ratio_range=(0.55, 0.80),
        consume_ratio=0.85,
    ),
    "hard": dict(
        count=10,
        l_range=(12, 16),
        m_range=(6, 10),
        p_range=(5, 22),
        f_range=(2.85, 3.15),
        lt_range=(2, 5),
        lu_range=(2, 3),
        ur_choices=(80, 90, 100),
        u_use_range=(1, 5),
        lw=2,
        lr=8,
        yk_range=(0, 2),
        ops_per_job_range=(9, 13),
        tool_cap_ratio=(0.14, 0.26),
        wip_ratio_range=(0.40, 0.65),
        consume_ratio=0.88,
    ),
}


def _round10_up(x: float) -> int:
    return int(((int(x) + 9) // 10) * 10)


def generate_rcfjssp_instance(
    filename: str,
    seed: int,
    l_range: Tuple[int, int] = (10, 15),
    m_range: Tuple[int, int] = (5, 10),
    p_range: Tuple[int, int] = (5, 20),
    f_range: Tuple[float, float] = (2.85, 3.15),
    lt_range: Tuple[int, int] = (1, 5),
    lu_range: Tuple[int, int] = (1, 3),
    ur_choices: Tuple[int, ...] = (80, 90, 100),
    u_use_range: Tuple[int, int] = (1, 5),
    lw: int = 2,
    lr: int = 8,
    yk_range: Tuple[int, int] = (0, 3),
    ops_per_job_range: Tuple[int, int] = (8, 12),
    tool_cap_ratio: Tuple[float, float] = (0.20, 0.34),
    wip_ratio_range: Tuple[float, float] = (0.55, 0.80),
    consume_ratio: float = 0.85,
) -> dict:
    rng = random.Random(seed)

    l = rng.randint(*l_range)
    m = rng.randint(*m_range)
    lt = rng.randint(*lt_range)
    lu = rng.randint(*lu_range)
    target_f = rng.uniform(f_range[0], min(f_range[1], float(m)))

    # 1. Machine buffers (LCB)
    yk = [rng.randint(*yk_range) for _ in range(m)]

    # 2. Utilities capacity (thang 80-100 giống lcbrtu_0..9)
    utils_cap = [rng.choice(ur_choices) for _ in range(lu)]

    # 3. Phân tầng Jobs (3 tầng: sơ cấp -> trung gian -> hoàn thiện)
    n_t1 = max(1, l // 3)
    n_t2 = max(1, (l - n_t1) // 2)
    n_t3 = l - n_t1 - n_t2

    # Ánh xạ tài nguyên -> WIP theo nhóm tầng (giống lcbrtu_0..9: R đầu -> WIP 1, R sau -> WIP 2)
    split_r = rng.randint(1, max(1, min(4, lr - 1))) if lw == 2 else max(1, lr // lw)
    r_group1 = list(range(1, split_r + 1))
    r_group2 = list(range(split_r + 1, lr + 1))
    res_to_wip: List[int] = []
    for r in range(1, lr + 1):
        if lw == 2:
            res_to_wip.append(1 if r <= split_r else 2)
        else:
            res_to_wip.append(((r - 1) % lw) + 1)

    job_r_in: List[List[Tuple[int, int]]] = [[] for _ in range(l)]
    job_r_out: List[List[Tuple[int, int]]] = [[] for _ in range(l)]
    total_produced = {r: 0 for r in range(1, lr + 1)}

    # Tier 1 -> sản xuất r_group1
    for j in range(n_t1):
        for r in r_group1:
            qty = rng.randint(10, 22) * 10
            job_r_out[j].append((r, qty))
            total_produced[r] += qty

    # Tier 2 -> tiêu thụ r_group1, sản xuất r_group2
    for r in r_group1:
        avail = int(total_produced[r] * consume_ratio)
        per_job_max = max(10, avail // n_t2)
        for j in range(n_t1, n_t1 + n_t2):
            hi_step = max(1, per_job_max // 10)
            lo_step = max(1, hi_step // 2)
            qty = rng.randint(lo_step, hi_step) * 10
            job_r_in[j].append((r, qty))

    for j in range(n_t1, n_t1 + n_t2):
        for r in r_group2:
            qty = rng.randint(10, 22) * 10
            job_r_out[j].append((r, qty))
            total_produced[r] += qty

    # Tier 3 -> tiêu thụ r_group2
    if n_t3 > 0 and r_group2:
        for r in r_group2:
            avail = int(total_produced[r] * consume_ratio)
            per_job_max = max(10, avail // n_t3)
            for j in range(n_t1 + n_t2, l):
                hi_step = max(1, per_job_max // 10)
                lo_step = max(1, hi_step // 2)
                qty = rng.randint(lo_step, hi_step) * 10
                job_r_in[j].append((r, qty))

    # Tính dung lượng WIP dựa trên sản lượng nhóm và đảm bảo >= batch lớn nhất của 1 job
    wip_total_prod = [0] * lw
    wip_max_job_prod = [0] * lw
    for j in range(l):
        per_w = [0] * lw
        for r, qty in job_r_out[j]:
            w_idx = res_to_wip[r - 1] - 1
            wip_total_prod[w_idx] += qty
            per_w[w_idx] += qty
        for w_idx in range(lw):
            wip_max_job_prod[w_idx] = max(wip_max_job_prod[w_idx], per_w[w_idx])

    wip_cap: List[int] = []
    for w_idx in range(lw):
        ratio = rng.uniform(*wip_ratio_range)
        raw = max(wip_max_job_prod[w_idx], wip_total_prod[w_idx] * ratio)
        wip_cap.append(max(100, _round10_up(raw)))

    # 4. Sinh Operations cho từng Job & đếm số op dùng từng tool
    jobs_ops_data = []
    total_ops = 0
    total_avail_machines = 0
    tool_op_count = {t: 0 for t in range(1, lt + 1)}

    for _j in range(l):
        num_ops = rng.randint(*ops_per_job_range)
        ops_list = []
        for _ in range(num_ops):
            tool_id = rng.randint(1, lt)
            tool_op_count[tool_id] += 1

            k_min = max(1, int(target_f) - 1)
            k_max = min(m, int(round(target_f)) + 1)
            num_machines = rng.randint(k_min, max(k_min, k_max))
            avail_machines = sorted(rng.sample(range(1, m + 1), num_machines))

            total_ops += 1
            total_avail_machines += num_machines

            machine_modes = []
            for mach in avail_machines:
                proc_time = rng.randint(*p_range)
                util_usages = [
                    (u_idx, rng.randint(*u_use_range))
                    for u_idx in range(1, lu + 1)
                ]
                machine_modes.append((mach, proc_time, util_usages))

            ops_list.append((tool_id, num_machines, machine_modes))
        jobs_ops_data.append(ops_list)

    # 5. Tools capacity theo số op dùng tool (khớp khoảng 6-39 của lcbrtu_0..9)
    tools_cap: List[int] = []
    for t in range(1, lt + 1):
        cnt = tool_op_count[t]
        ratio = rng.uniform(*tool_cap_ratio)
        cap = max(2, int(round(cnt * ratio)))
        tools_cap.append(cap)

    actual_f = round(total_avail_machines / total_ops, 2)
    extra_id = rng.randint(1000, 9999)

    # 6. Ghi file đúng chuẩn .fjs (checker.py / instance.hpp)
    with open(filename, "w", encoding="utf-8") as f:
        # Header: n_jobs n_mach flex n_util n_tool n_wip n_arb seed1 seed2
        f.write(f"{l} {m} {actual_f:.2f} {lu} {lt} {lw} {lr} {seed} {extra_id}\n")

        # Machine buffers
        f.write(" ".join(map(str, yk)) + "\n")

        # Utilities (TRƯỚC Tools)
        for idx, cap in enumerate(utils_cap, start=1):
            f.write(f"{idx} {cap}\n")

        # Tools (SAU Utilities)
        for idx, cap in enumerate(tools_cap, start=1):
            f.write(f"{idx} {cap}\n")

        # WIP Buffers
        for idx, cap in enumerate(wip_cap, start=1):
            f.write(f"{idx} {cap}\n")

        # Non-renewable resources -> WIP
        for r in range(1, lr + 1):
            w_id = res_to_wip[r - 1]
            ref_total = max(total_produced[r], 100)
            f.write(f"{r} {w_id} 0 {ref_total}\n")

        # Jobs
        for j in range(l):
            tokens: List[str] = []
            tokens.append(str(len(job_r_in[j])))
            for r, qty in job_r_in[j]:
                tokens.extend([str(r), str(qty)])
            tokens.append(str(len(job_r_out[j])))
            for r, qty in job_r_out[j]:
                tokens.extend([str(r), str(qty)])

            ops_list = jobs_ops_data[j]
            tokens.append(str(len(ops_list)))
            for tool_id, num_machines, machine_modes in ops_list:
                # Chuẩn .fjs: KHÔNG có token num_tools_req trước tool_id
                tokens.append(str(tool_id))
                tokens.append(str(num_machines))
                for mach, proc_time, util_usages in machine_modes:
                    tokens.extend([str(mach), str(proc_time)])
                    for u_id, usage in util_usages:
                        tokens.extend([str(u_id), str(usage)])

            f.write(" ".join(tokens) + "\n")

    return dict(
        filename=filename,
        jobs=l,
        ops=total_ops,
        machines=m,
        flex=actual_f,
        utils=lu,
        tools=lt,
        wip_cap=wip_cap,
        tools_cap=tools_cap,
        mbuf=yk,
        tiers=(n_t1, n_t2, n_t3),
    )


def verify_with_greedy_and_checker(fjs_path: str, restarts: int = 30, seed: int = 42) -> bool:
    """Kiểm chứng file .fjs parse được, tìm được lịch khả thi và qua checker.py."""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    greedy_path = os.path.join(base_dir, "greedy2.py")
    checker_path = os.path.join(base_dir, "checker.py")
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        sched_path = tf.name
    try:
        rg = subprocess.run(
            [
                sys.executable, greedy_path, fjs_path,
                "--restarts", str(restarts),
                "--seed", str(seed),
                "--schedule-output", sched_path,
            ],
            capture_output=True, text=True,
        )
        if rg.returncode != 0 or not os.path.exists(sched_path) or os.path.getsize(sched_path) == 0:
            return False
        rc = subprocess.run(
            [sys.executable, checker_path, fjs_path, sched_path],
            capture_output=True, text=True,
        )
        return rc.returncode == 0 and "ACCEPTED" in rc.stdout
    finally:
        if os.path.exists(sched_path):
            os.remove(sched_path)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sinh 30 instance RCFJSSP chuẩn định dạng .fjs (easy / med / hard)"
    )
    parser.add_argument("--output-dir", default="generated_lcbrtu", help="Thư mục lưu instance")
    parser.add_argument("--seed", type=int, default=2027, help="Random seed gốc")
    parser.add_argument("--verify", action="store_true", help="Kiểm chứng khả thi bằng greedy2.py + checker.py")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    next_seed = args.seed
    total_ok = 0

    for tier_name, prof in DIFFICULTY_PROFILES.items():
        count = prof["count"]
        params = {k: v for k, v in prof.items() if k != "count"}
        for i in range(count):
            filepath = os.path.join(args.output_dir, f"{tier_name}_{i}.fjs")
            attempts = 0
            while True:
                attempts += 1
                used_seed = next_seed
                next_seed += 1
                info = generate_rcfjssp_instance(filepath, seed=used_seed, **params)
                if not args.verify:
                    break
                if verify_with_greedy_and_checker(filepath, restarts=40, seed=used_seed):
                    break
                if attempts >= 25:
                    # Nới nhẹ WIP nếu quá chặt sau nhiều lần thử
                    params = dict(params)
                    lo_w, hi_w = params["wip_ratio_range"]
                    params["wip_ratio_range"] = (min(1.0, lo_w + 0.15), min(1.2, hi_w + 0.15))
                    attempts = 0
            total_ok += 1
            print(
                f"[{total_ok:02d}/30] {tier_name}_{i}.fjs | seed={used_seed} "
                f"J={info['jobs']} Ops={info['ops']} M={info['machines']} "
                f"f={info['flex']:.2f} U={info['utils']} T={info['tools']} "
                f"tcap={info['tools_cap']} wip={info['wip_cap']} mbuf={info['mbuf']}"
            )


if __name__ == "__main__":
    main()
