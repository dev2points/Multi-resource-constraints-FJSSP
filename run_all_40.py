#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Script chạy thực nghiệm cả 40 instance (10 `Experiment/lcbrtu_*` + 30 `generated_lcbrtu/*`)
với 4 phương pháp:
  - cp       : cp/cp.py (IBM ILOG CP Optimizer qua docplex.cp)
  - cpsat    : cp/cp-sat.py (Google OR-Tools CP-SAT)
  - alns_cp  : alns_cp/alns_cp.py (ALNS-CP theo bài báo EJOR 2025)
  - lns_sat  : multi_process/rcfjssp_mt(.exe) (SAT đa luồng + SAT-LNS trên Kissat)

Tự động:
  - Lấy lịch khởi tạo hợp lệ từ greedy2.py cho lns_sat (dùng --init-schedule & --ub)
  - Ghi log từng instance vào <out-dir>/<method>/<instance>.log
  - Kiểm chứng độc lập mọi lịch JSON bằng checker.py
  - Cập nhật summary.csv và summary.md sau mỗi lượt chạy (hỗ trợ --skip-done để chạy tiếp)

Ví dụ:
  python run_all_40.py --dry-run
  python run_all_40.py --methods cp,cpsat,alns_cp,lns_sat --workers 4 --time-limit 1800
  python run_all_40.py --methods lns_sat --workers 4 --lns-threads 3 --time-limit 600 --skip-done
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple


ROOT = Path(__file__).resolve().parent


def discover_instances() -> List[Tuple[str, Path]]:
    """Thu thập 40 instance: 10 lcbrtu gốc + 30 generated (easy / med / hard)."""
    items: List[Tuple[str, Path]] = []

    def nat_key(p: Path) -> Tuple[str, int, str]:
        m = re.search(r"(\d+)$", p.stem)
        return (re.sub(r"\d+$", "", p.stem), int(m.group(1)) if m else -1, p.stem)

    exp_dir = ROOT / "Experiment"
    if exp_dir.is_dir():
        for p in sorted(exp_dir.glob("lcbrtu_*.fjs"), key=nat_key):
            items.append((p.stem, p))

    gen_dir = ROOT / "generated_lcbrtu"
    if gen_dir.is_dir():
        for prefix in ("easy", "med", "hard"):
            for p in sorted(gen_dir.glob(f"{prefix}_*.fjs"), key=nat_key):
                items.append((p.stem, p))

    return items


def find_lns_sat_binary(explicit: Optional[str]) -> Path:
    if explicit:
        return Path(explicit)
    candidates = [
        ROOT / "multi_process" / "rcfjssp_mt.exe",
        ROOT / "multi_process" / "rcfjssp_mt",
    ]
    for c in candidates:
        if c.exists():
            return c
    return candidates[0]


def ensure_greedy_init(
    python_exe: str,
    inst_path: Path,
    init_dir: Path,
    inst_name: str,
    restarts: int,
    seed: int,
) -> Tuple[Optional[int], Optional[Path]]:
    init_dir.mkdir(parents=True, exist_ok=True)
    init_json = init_dir / f"{inst_name}.json"
    if not init_json.exists() or init_json.stat().st_size == 0:
        cmd = [
            python_exe, str(ROOT / "greedy2.py"), str(inst_path),
            "--restarts", str(restarts),
            "--seed", str(seed),
            "--schedule-output", str(init_json),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not init_json.exists():
            return None, None
    # Đọc makespan từ file JSON
    import json
    try:
        data = json.load(open(init_json, "r", encoding="utf-8"))
        cmax = max(v[2] for v in data["schedule"].values())
        return int(cmax), init_json
    except Exception:
        return None, None


def run_checker(python_exe: str, inst_path: Path, sched_path: Path) -> str:
    if not sched_path.exists() or sched_path.stat().st_size == 0:
        return "N/A (no schedule)"
    res = subprocess.run(
        [python_exe, str(ROOT / "checker.py"), str(inst_path), str(sched_path)],
        capture_output=True, text=True,
    )
    out = res.stdout.strip()
    if res.returncode == 0 and "ACCEPTED" in out:
        return "ACCEPTED"
    first = out.splitlines()[0] if out else f"ERROR (rc={res.returncode})"
    return f"REJECTED: {first}"


def parse_metrics(method: str, log_text: str) -> Dict[str, str]:
    status = "UNKNOWN"
    lb = "-"
    ub = "-"
    opt = "false"
    gap = "-"

    if method in ("cp", "cpsat"):
        m_res = re.search(r"\[RESULT\].*", log_text)
        line = m_res.group(0) if m_res else log_text
        ms = re.search(r"status=([A-Za-z_]+)", line, re.I)
        if ms:
            status = ms.group(1)
        m_c = re.search(r"(?:Cmax|UB)\s*=\s*(-?\d+)", line, re.I)
        m_l = re.search(r"LB\s*=\s*(-?\d+(?:\.\d+)?)", line, re.I)
        if m_c:
            ub = m_c.group(1)
        if m_l:
            lb = m_l.group(1)
        m_o = re.search(r"OPTIMAL\s*=\s*(true|false|yes|no)", line, re.I)
        if m_o:
            opt = "true" if m_o.group(1).lower() in ("true", "yes") else "false"
        if status.lower() == "optimal":
            opt = "true"
    elif method == "alns_cp":
        m_c = re.findall(r"(?:best|Cmax|UB)[^\d-]{0,6}(-?\d+)", log_text, re.I)
        if m_c:
            ub = m_c[-1]
            status = "Feasible"
        m_l = re.findall(r"LB\s*=\s*(-?\d+(?:\.\d+)?)", log_text, re.I)
        if m_l:
            lb = m_l[-1]
        if ub != "-" and lb != "-":
            try:
                if float(ub) <= float(lb):
                    opt = "true"
                    status = "Optimal"
            except ValueError:
                pass
    elif method == "lns_sat":
        m_res = re.search(
            r"\[RESULT\]\s*Cmax=(\d+)\s*\|\s*LB=(\d+)\s*\|\s*OPTIMAL=(true|false)",
            log_text,
        )
        if m_res:
            ub = m_res.group(1)
            lb = m_res.group(2)
            opt = m_res.group(3)
            status = "Optimal" if opt == "true" else "Feasible"

    if ub != "-" and lb != "-":
        try:
            lb_v = float(lb)
            ub_v = float(ub)
            if lb_v > 0:
                gap = f"{(ub_v - lb_v) / lb_v * 100.0:.2f}"
        except ValueError:
            pass

    return dict(status=status, lb=lb, ub=ub, opt=opt, gap=gap)


def build_command(
    method: str,
    python_exe: str,
    inst_path: Path,
    sched_path: Path,
    args: argparse.Namespace,
    lns_bin: Path,
    init_ub: Optional[int],
    init_json: Optional[Path],
) -> List[str]:
    if method == "cp":
        cmd = [
            python_exe, "-u", str(ROOT / "cp" / "cp.py"), str(inst_path),
            "--workers", str(args.workers),
            "--time-limit", str(args.time_limit),
            "--schedule-output", str(sched_path),
        ]
        if args.execfile:
            cmd += ["--execfile", args.execfile]
        return cmd

    if method == "cpsat":
        return [
            python_exe, "-u", str(ROOT / "cp" / "cp-sat.py"), str(inst_path),
            "--workers", str(args.workers),
            "--time-limit", str(args.time_limit),
            "--schedule-output", str(sched_path),
        ]

    if method == "alns_cp":
        cmd = [
            python_exe, "-u", str(ROOT / "alns_cp" / "alns_cp.py"), str(inst_path),
            "--workers", str(args.workers),
            "--time-limit", str(args.time_limit),
            "--seed", str(args.seed),
            "--schedule-output", str(sched_path),
        ]
        if args.execfile:
            cmd += ["--execfile", args.execfile]
        return cmd

    if method == "lns_sat":
        cmd = [
            str(lns_bin), str(inst_path),
            "--threads", str(args.workers),
            "--mode", args.mode,
            "--gap-threshold", str(args.gap_threshold),
            "--time-limit", str(args.time_limit),
            "--lns-threads", str(args.lns_threads),
            "--lns-time", str(args.lns_time),
            "--seed", str(args.seed),
            "--schedule-output", str(sched_path),
        ]
        if init_ub is not None:
            cmd += ["--ub", str(init_ub)]
        if init_json is not None and init_json.exists():
            cmd += ["--init-schedule", str(init_json)]
        return cmd

    raise ValueError(f"Unknown method: {method}")


def load_existing_rows(out_dir: Path) -> Dict[Tuple[str, str], Dict[str, str]]:
    csv_path = out_dir / "summary.csv"
    existing: Dict[Tuple[str, str], Dict[str, str]] = {}
    if not csv_path.exists():
        return existing
    with open(csv_path, "r", newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            key = (row.get("method", ""), row.get("instance", ""))
            if key[0] and key[1]:
                existing[key] = row
    return existing


def write_summaries(out_dir: Path, rows: List[Dict[str, str]]) -> None:
    csv_path = out_dir / "summary.csv"
    fields = ["method", "instance", "status", "lb", "ub", "opt", "gap", "time_s", "checker", "rc"]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})

    md_path = out_dir / "summary.md"
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("# Tổng hợp thực nghiệm 40 instance (CP, CP-SAT, ALNS-CP, LNS-SAT)\n\n")
        f.write(f"- Cập nhật: `{dt.datetime.now().isoformat(timespec='seconds')}`\n\n")
        f.write("| Method | Instance | Status | LB | Cmax (UB) | Optimal | Gap (%) | Time (s) | Checker |\n")
        f.write("| :--- | :--- | :---: | ---: | ---: | :---: | ---: | ---: | :---: |\n")
        for r in rows:
            f.write(
                f"| `{r['method']}` | `{r['instance']}` | {r['status']} | {r['lb']} | "
                f"{r['ub']} | {r['opt']} | {r['gap']} | {r['time_s']} | {r['checker']} |\n"
            )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Chạy 40 instance RCFJSSP với cp, cpsat, alns_cp, lns_sat"
    )
    parser.add_argument(
        "--methods",
        default="cp,cpsat,alns_cp,lns_sat",
        help="Danh sách method cách nhau dấu phẩy (mặc định: cp,cpsat,alns_cp,lns_sat)",
    )
    parser.add_argument("--python", default=sys.executable, help="Python executable")
    parser.add_argument("--workers", type=int, default=4, help="Số worker/thread cho mỗi solver")
    parser.add_argument("--time-limit", type=float, default=1800.0, help="Giới hạn giây/instance")
    parser.add_argument("--lns-threads", type=int, default=3, help="Số luồng SAT-LNS cho lns_sat")
    parser.add_argument("--lns-time", type=float, default=10.0, help="Thời gian/bài toán con LNS (giây)")
    parser.add_argument("--mode", default="hybrid", help="Bound split mode cho lns_sat")
    parser.add_argument("--gap-threshold", type=float, default=0.10, help="Ngưỡng gap cho lns_sat")
    parser.add_argument("--lns-bin", default=None, help="Đường dẫn binary rcfjssp_mt(.exe)")
    parser.add_argument("--execfile", default=None, help="Đường dẫn binary cpoptimizer (cho cp/alns_cp)")
    parser.add_argument("--greedy-restarts", type=int, default=100, help="Số restart greedy2.py lấy UB")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--out-dir", default="benchmarks/all_40", help="Thư mục lưu log & summary")
    parser.add_argument("--only", default=None, help="Lọc instance theo chuỗi con (ví dụ: easy_0,lcbrtu_1)")
    parser.add_argument("--skip-done", action="store_true", help="Bỏ qua lượt đã có log hoàn tất")
    parser.add_argument("--dry-run", action="store_true", help="Chỉ in danh sách lệnh, không chạy")
    args = parser.parse_args()

    methods = [m.strip().lower() for m in args.methods.split(",") if m.strip()]
    valid_methods = {"cp", "cpsat", "alns_cp", "lns_sat"}
    for m in methods:
        if m not in valid_methods:
            raise SystemExit(f"Method không hợp lệ: {m} (chọn trong {sorted(valid_methods)})")

    instances = discover_instances()
    if args.only:
        keys = [k.strip() for k in args.only.split(",") if k.strip()]
        instances = [(name, p) for name, p in instances if any(k in name for k in keys)]

    lns_bin = find_lns_sat_binary(args.lns_bin)
    out_dir = ROOT / args.out_dir
    init_dir = out_dir / "_greedy_init"
    print(f"[INFO] Found {len(instances)} instances | methods={methods} | out_dir={out_dir}")
    print(f"[INFO] lns_sat binary: {lns_bin} (exists={lns_bin.exists()})")

    rows_map: Dict[Tuple[str, str], Dict[str, str]] = load_existing_rows(out_dir) if args.skip_done else {}
    for method in methods:
        mdir = out_dir / method
        mdir.mkdir(parents=True, exist_ok=True)
        for inst_name, inst_path in instances:
            log_path = mdir / f"{inst_name}.log"
            sched_path = mdir / f"{inst_name}.json"

            if args.skip_done and log_path.exists() and "# Finished:" in log_path.read_text(encoding="utf-8", errors="ignore"):
                print(f"[SKIP] {method} / {inst_name}")
                continue

            init_ub, init_json = None, None
            if method == "lns_sat" and not args.dry_run:
                init_ub, init_json = ensure_greedy_init(
                    args.python, inst_path, init_dir, inst_name, args.greedy_restarts, args.seed
                )

            cmd = build_command(method, args.python, inst_path, sched_path, args, lns_bin, init_ub, init_json)
            if args.dry_run:
                print(f"[DRY] {method} / {inst_name}: {' '.join(cmd)}")
                continue

            print(f"[RUN] {method} / {inst_name} ...", flush=True)
            t0 = time.monotonic()
            lines: List[str] = []
            hard_timeout = args.time_limit + 60.0
            with open(log_path, "w", encoding="utf-8") as lf:
                lf.write(f"# Command: {' '.join(cmd)}\n")
                lf.write(f"# Started: {dt.datetime.now().isoformat(timespec='seconds')}\n\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
                )
                try:
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        lines.append(line)
                        lf.write(line)
                        lf.flush()
                        if time.monotonic() - t0 > hard_timeout:
                            proc.terminate()
                            break
                    rc = proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    rc = proc.wait()
                dt_sec = time.monotonic() - t0
                lf.write(f"\n# Finished: {dt.datetime.now().isoformat(timespec='seconds')}\n")
                lf.write(f"# Wall time: {dt_sec:.2f}s | Exit code: {rc}\n")

            log_text = "".join(lines)
            metrics = parse_metrics(method, log_text)
            checker = run_checker(args.python, inst_path, sched_path)
            row = dict(
                method=method,
                instance=inst_name,
                status=metrics["status"],
                lb=metrics["lb"],
                ub=metrics["ub"],
                opt=metrics["opt"],
                gap=metrics["gap"],
                time_s=f"{dt_sec:.2f}",
                checker=checker,
                rc=str(rc),
            )
            rows_map[(method, inst_name)] = row
            write_summaries(out_dir, list(rows_map.values()))
            print(
                f"[DONE] {method} / {inst_name}: Cmax={row['ub']} LB={row['lb']} "
                f"opt={row['opt']} time={row['time_s']}s checker={checker}",
                flush=True,
            )


if __name__ == "__main__":
    main()
