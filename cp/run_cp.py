#!/usr/bin/env python3
"""
Chạy benchmark mô hình CP (cp/cp.py - docplex/CP Optimizer hoặc cp/cp-sat.py - OR-Tools)
trên các instance trong Experiment/, ghi log chi tiết, kiểm chứng bằng checker.py
và tổng hợp ra summary.csv + summary.md sau mỗi instance.

Ví dụ mặc định (10 instance, docplex CP Optimizer, 4 workers, 1800s theo bài báo):
    /home/ap/Research/venv/bin/python cp/run_cp.py

Chạy bằng OR-Tools CP-SAT:
    /home/ap/Research/venv/bin/python cp/run_cp.py --solver cpsat

Chạy tiếp nếu bị dừng giữa chừng:
    /home/ap/Research/venv/bin/python cp/run_cp.py --resume
"""

import argparse
import csv
import datetime
import re
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXP_DIR = ROOT / "Experiment"
CHECKER = ROOT / "checker.py"
CP_SCRIPT = ROOT / "cp" / "cp.py"
CPSAT_SCRIPT = ROOT / "cp" / "cp-sat.py"

PAPER_REF = {
    "lcbrtu_0": (293, 352, 345),
    "lcbrtu_1": (299, 312, 312),
    "lcbrtu_2": (258, 280, 278),
    "lcbrtu_3": (297, 411, 405),
    "lcbrtu_4": (288, 322, 314),
    "lcbrtu_5": (276, 359, 356),
    "lcbrtu_6": (283, 299, 297),
    "lcbrtu_7": (264, 290, 288),
    "lcbrtu_8": (256, 406, 390),
    "lcbrtu_9": (294, 305, 305),
}

RESULT_RE = re.compile(
    r"\[RESULT\]\s*STATUS=(\S+)\s*\|\s*Cmax=(\d+)\s*\|\s*LB=([\d.]+)\s*\|\s*OPTIMAL=(true|false)\s*\|\s*gap=([\d.]+)%\s*\|\s*elapsed=([\d.]+)s"
)


def natural_key(p: Path):
    m = re.search(r"(\d+)$", p.stem)
    return (p.stem[: m.start()] if m else p.stem, int(m.group(1)) if m else -1)


def run_checker(inst_path: Path, sched_path: Path, enabled: bool) -> str:
    if not enabled:
        return "SKIPPED"
    if not sched_path.exists():
        return "N/A (no schedule)"
    r = subprocess.run(
        [sys.executable, str(CHECKER), str(inst_path), str(sched_path)],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    out = (r.stdout + "\n" + r.stderr).strip()
    if "ACCEPTED" in out:
        return "ACCEPTED"
    if "REJECTED" in out:
        return "REJECTED"
    return f"EXIT_{r.returncode}"


def parse_log(text: str, name: str, wall: float, exit_code: int, checker_status: str):
    m = RESULT_RE.search(text)
    if m:
        status = m.group(1)
        cmax = m.group(2)
        lb = m.group(3)
        optimal = m.group(4)
        gap_pct = m.group(5)
        elapsed_s = m.group(6)
    else:
        status = "UNKNOWN"
        cmax = "-"
        lb = "-"
        optimal = "false"
        gap_pct = "-"
        elapsed_s = f"{wall:.2f}"
    p_lb, p_cp, p_alns = PAPER_REF.get(name, ("-", "-", "-"))
    return {
        "instance": name,
        "status": status,
        "lb": lb,
        "cmax": cmax,
        "optimal": optimal,
        "gap_pct": gap_pct,
        "elapsed_s": elapsed_s,
        "checker": checker_status,
        "paper_lb": p_lb,
        "paper_cp_ub": p_cp,
        "paper_alns_ub": p_alns,
        "exit_code": exit_code,
    }


def write_summary(rows, log_dir: Path, args):
    rows_sorted = sorted(rows, key=lambda r: natural_key(Path(r["instance"])))
    csv_path = log_dir / "summary.csv"
    md_path = log_dir / "summary.md"

    fields = [
        "instance",
        "status",
        "lb",
        "cmax",
        "optimal",
        "gap_pct",
        "elapsed_s",
        "checker",
        "paper_lb",
        "paper_cp_ub",
        "paper_alns_ub",
        "exit_code",
    ]
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows_sorted)

    solver_name = "docplex.cp (CP Optimizer)" if args.solver == "docplex" else "OR-Tools CP-SAT"
    lines = [
        f"# Tổng hợp kết quả `{solver_name}` ({args.workers} workers, {args.time_limit}s)",
        "",
        f"- Cập nhật lần cuối: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"- Thư mục log: `{log_dir}`",
        f"- Solver: `{args.solver}` | Workers/instance: `{args.workers}` | Time limit: `{args.time_limit}s` | Song song: `{args.jobs}` instance",
        "",
        "| Instance | Status | LB | Cmax (UB) | Optimal | Gap (%) | Time (s) | Checker | Paper LB | CP UB | ALNS-CP UB |",
        "| :--- | :---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: | ---: |",
    ]
    for r in rows_sorted:
        lines.append(
            f"| `{r['instance']}` | {r['status']} | {r['lb']} | {r['cmax']} | {r['optimal']} | "
            f"{r['gap_pct']} | {r['elapsed_s']} | {r['checker']} | "
            f"{r['paper_lb']} | {r['paper_cp_ub']} | {r['paper_alns_ub']} |"
        )
    valid = [r for r in rows_sorted if r["cmax"] != "-" and r["gap_pct"] != "-"]
    if valid:
        n = len(valid)
        opt_cnt = sum(1 for r in valid if r["optimal"] == "true")
        avg_ub = sum(int(r["cmax"]) for r in valid) / n
        avg_gap = sum(float(r["gap_pct"]) for r in valid) / n
        avg_t = sum(float(r["elapsed_s"]) for r in valid) / n
        lines.append(
            f"| **Avg ({n}/{len(rows_sorted)})** | — | — | **{avg_ub:.2f}** | **{opt_cnt}/{n}** | **{avg_gap:.2f}** | **{avg_t:.2f}** | — | — | — | — |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Chạy benchmark CP (docplex / OR-Tools CP-SAT) trên Experiment/.")
    parser.add_argument("--solver", default="docplex", choices=["docplex", "cpsat"], help="Mặc định: docplex")
    parser.add_argument("--workers", "--threads", dest="workers", type=int, default=4, help="Số worker/instance (mặc định: 4)")
    parser.add_argument("--time-limit", type=int, default=1800, help="Giới hạn thời gian/instance, giây (mặc định: 1800)")
    parser.add_argument("--horizon", type=int, default=None, help="Tuỳ chọn --horizon cố định")
    parser.add_argument("--jobs", type=int, default=1, help="Số instance chạy đồng thời (mặc định: 1 = tuần tự)")
    parser.add_argument("--instances", nargs="*", help="Danh sách instance (vd: lcbrtu_0 lcbrtu_1). Mặc định: tất cả .fjs")
    parser.add_argument("--output-dir", type=Path, help="Thư mục lưu log và tổng hợp")
    parser.add_argument("--execfile", type=str, default=None, help="Đường dẫn cpoptimizer (chỉ cho docplex)")
    parser.add_argument("--no-checker", dest="use_checker", action="store_false", help="Bỏ qua kiểm chứng checker.py")
    parser.add_argument("--resume", action="store_true", help="Bỏ qua instance đã có [RESULT] trong log")
    parser.set_defaults(use_checker=True)
    args = parser.parse_args()

    script = CP_SCRIPT if args.solver == "docplex" else CPSAT_SCRIPT
    if not script.exists():
        print(f"Không tìm thấy script: {script}", file=sys.stderr)
        sys.exit(1)

    log_dir = args.output_dir or (ROOT / "cp" / "logs" / f"{args.solver}_{args.workers}w_{args.time_limit}s")
    log_dir.mkdir(parents=True, exist_ok=True)

    if args.instances:
        instances = []
        for raw in args.instances:
            name = raw[:-4] if raw.endswith(".fjs") else raw
            p = EXP_DIR / f"{name}.fjs"
            if not p.exists():
                print(f"Không tìm thấy file instance: {p}", file=sys.stderr)
                sys.exit(1)
            instances.append(p)
    else:
        instances = sorted(EXP_DIR.glob("*.fjs"), key=natural_key)

    lock = threading.Lock()
    active_procs = set()
    stop_event = threading.Event()
    rows = []

    def handle_sigint(signum, frame):
        stop_event.set()
        print("\n[STOP] Đang dừng các tiến trình con...", flush=True)
        with lock:
            for p in list(active_procs):
                try:
                    p.terminate()
                except OSError:
                    pass

    signal.signal(signal.SIGINT, handle_sigint)

    def run_one(idx: int, inst_path: Path):
        name = inst_path.stem
        log_path = log_dir / f"{name}.log"
        sched_path = log_dir / f"{name}.json"

        if args.resume and log_path.exists():
            existing = log_path.read_text(encoding="utf-8", errors="replace")
            if RESULT_RE.search(existing):
                checker_status = run_checker(inst_path, sched_path, args.use_checker)
                row = parse_log(existing, name, 0.0, 0, checker_status)
                with lock:
                    rows.append(row)
                    write_summary(rows, log_dir, args)
                print(f"[{idx+1}/{len(instances)}] SKIP {name} (đã hoàn tất)", flush=True)
                return

        if stop_event.is_set():
            return

        cmd = [
            sys.executable,
            str(script),
            str(inst_path),
            "--workers", str(args.workers),
            "--time-limit", str(args.time_limit),
            "--schedule-output", str(sched_path),
        ]
        if args.horizon is not None:
            cmd.extend(["--horizon", str(args.horizon)])
        if args.solver == "docplex" and args.execfile:
            cmd.extend(["--execfile", args.execfile])

        print(f"\n[{idx+1}/{len(instances)}] START {name} | solver={args.solver} | log={log_path.name}", flush=True)
        t0 = time.perf_counter()
        log_lines = []
        stream = args.jobs == 1

        with open(log_path, "w", encoding="utf-8") as lf:
            lf.write(f"# Command: {' '.join(cmd)}\n")
            lf.write(f"# Started: {datetime.datetime.now().isoformat(timespec='seconds')}\n\n")
            lf.flush()
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=str(ROOT),
            )
            with lock:
                active_procs.add(proc)
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    lf.write(line)
                    lf.flush()
                    log_lines.append(line.rstrip("\n"))
                    if stream:
                        print(f"  {line}", end="", flush=True)
                exit_code = proc.wait()
            finally:
                with lock:
                    active_procs.discard(proc)
            wall = time.perf_counter() - t0
            lf.write(f"\n# Finished: {datetime.datetime.now().isoformat(timespec='seconds')}\n")
            lf.write(f"# Wall time: {wall:.2f}s | Exit code: {exit_code}\n")

        checker_status = run_checker(inst_path, sched_path, args.use_checker)
        row = parse_log("\n".join(log_lines), name, wall, exit_code, checker_status)
        with lock:
            rows.append(row)
            write_summary(rows, log_dir, args)

        print(
            f"[{idx+1}/{len(instances)}] DONE  {name} | status={row['status']} LB={row['lb']} "
            f"Cmax={row['cmax']} gap={row['gap_pct']}% t={row['elapsed_s']}s checker={checker_status}",
            flush=True,
        )

    print(
        f"Chạy {len(instances)} instance | solver={args.solver} | workers={args.workers} | "
        f"time_limit={args.time_limit}s | jobs={args.jobs}\nLưu log & tổng hợp tại: {log_dir}",
        flush=True,
    )
    t_all = time.perf_counter()
    if args.jobs <= 1:
        for i, p in enumerate(instances):
            if stop_event.is_set():
                break
            run_one(i, p)
    else:
        with ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = [ex.submit(run_one, i, p) for i, p in enumerate(instances)]
            for fut in as_completed(futs):
                fut.result()

    print(f"\nHoàn tất trong {time.perf_counter() - t_all:.2f}s. Xem bảng tổng hợp: {log_dir / 'summary.md'}", flush=True)


if __name__ == "__main__":
    main()
