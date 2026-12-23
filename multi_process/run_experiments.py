#!/usr/bin/env python3
"""
Chạy hàng loạt instance trong Experiment/ bằng multi_process/rcfjssp_mt,
tự động ghi log chi tiết, kiểm chứng nghiệm bằng checker.py và tổng hợp
ra summary.csv + summary.md sau mỗi instance.

Ví dụ chạy mặc định (10 instance, upper, 4 luồng, 1800s, tuần tự, UB từ greedy2.py):
    python3 multi_process/run_experiments.py

Chạy tiếp nếu bị dừng giữa chừng:
    python3 multi_process/run_experiments.py --resume

Tuỳ chỉnh:
    python3 multi_process/run_experiments.py --mode bisect --threads 4 --time-limit 600 --instances lcbrtu_0 lcbrtu_1

SAT-LNS (3 trong 4 luồng cải thiện lịch, 1 luồng chứng minh cận dưới), xuất phát từ lịch của greedy2.py:
    python3 multi_process/run_experiments.py --threads 4 --lns-threads 3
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
BIN = ROOT / "multi_process" / "rcfjssp_mt"
GREEDY = ROOT / "greedy2.py"
CHECKER = ROOT / "checker.py"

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
    r"\[RESULT\]\s*Cmax=(\d+)\s*\|\s*LB=(\d+)\s*\|\s*OPTIMAL=(true|false)\s*\|\s*gap=([\d.]+)%\s*\|\s*elapsed=([\d.]+)s"
)
INIT_BOUNDS_RE = re.compile(r"Initial bounds\s*:\s*\[(\d+),\s*(\d+)\]")


def natural_key(p: Path):
    m = re.search(r"(\d+)$", p.stem)
    return (p.stem[: m.start()] if m else p.stem, int(m.group(1)) if m else -1)


def get_greedy_ub(inst_path: Path, sched_out: Path = None):
    cmd = [sys.executable, str(GREEDY), str(inst_path)]
    if sched_out is not None:
        cmd.extend(["--schedule-output", str(sched_out)])
    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        check=True,
    )
    m_cmax = re.search(r"C_max\s*=\s*(\d+)", r.stdout)
    feasible = "HỢP LỆ 100%" in r.stdout or "FEASIBLE" in r.stdout
    m_ms = re.search(r"\(([\d.]+)\s*ms\)", r.stdout)
    if not m_cmax or not feasible:
        raise RuntimeError(
            f"greedy2.py không tạo được nghiệm hợp lệ cho {inst_path.name}:\n{r.stdout}\n{r.stderr}"
        )
    return int(m_cmax.group(1)), float(m_ms.group(1)) if m_ms else 0.0


def run_checker(inst_path: Path, sched_path: Path, enabled: bool) -> str:
    if not enabled:
        return "SKIPPED"
    if not sched_path.exists():
        return "N/A (no improvement)"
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


def parse_log(full_text: str, name: str, fallback_ub: int, wall: float, exit_code: int, checker_status: str):
    m_init = INIT_BOUNDS_RE.search(full_text)
    init_lb = int(m_init.group(1)) if m_init else -1
    init_ub = int(m_init.group(2)) if m_init else fallback_ub

    m_res = RESULT_RE.search(full_text)
    if m_res:
        final_ub = int(m_res.group(1))
        final_lb = int(m_res.group(2))
        optimal = m_res.group(3)
        gap_pct = float(m_res.group(4))
        elapsed_s = float(m_res.group(5))
    else:
        final_ub = init_ub
        final_lb = init_lb
        optimal = "false"
        gap_pct = ((final_ub - final_lb) / final_lb * 100.0) if final_lb > 0 else 0.0
        elapsed_s = wall

    sat_cnt = len(re.findall(r"\[W\d+\]\s+SAT\s+H=", full_text))
    unsat_cnt = len(re.findall(r"\[W\d+\]\s+UNSAT\s+H=", full_text))
    abort_cnt = len(re.findall(r"\[W\d+\]\s+ABORT\s+H=", full_text))
    lns_cnt = len(re.findall(r"\[W\d+\]\s+LNS-SAT\s+H=", full_text))
    p_lb, p_cp, p_alns = PAPER_REF.get(name, ("-", "-", "-"))

    return {
        "instance": name,
        "init_lb": init_lb,
        "init_ub": init_ub,
        "final_lb": final_lb,
        "final_ub": final_ub,
        "optimal": optimal,
        "gap_pct": f"{gap_pct:.2f}",
        "elapsed_s": f"{elapsed_s:.2f}",
        "sat_events": sat_cnt,
        "unsat_events": unsat_cnt,
        "abort_events": abort_cnt,
        "lns_events": lns_cnt,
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
        "init_lb",
        "init_ub",
        "final_lb",
        "final_ub",
        "optimal",
        "gap_pct",
        "elapsed_s",
        "sat_events",
        "unsat_events",
        "abort_events",
        "lns_events",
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

    ub_src = "greedy2.py (deterministic, hợp lệ 100%)" if args.use_greedy_ub else "mặc định rcfjssp_mt (2 * sum(p_min))"
    if args.lns_threads > 0 and args.use_greedy_ub:
        ub_src = "lịch của greedy2.py (`--init-schedule`)"
    lns_info = f", {args.lns_threads} luồng SAT-LNS" if args.lns_threads > 0 else ""
    lines = [
        f"# Tổng hợp kết quả `rcfjssp_mt` (mode `{args.mode}`, {args.threads} threads{lns_info}, {args.time_limit}s)",
        "",
        f"- Cập nhật lần cuối: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"- Thư mục log: `{log_dir}`",
        f"- Strategy: `{args.mode}` | Threads/instance: `{args.threads}` | Time limit: `{args.time_limit}s` | Song song: `{args.jobs}` instance",
        f"- Cận trên ban đầu (`--ub`): {ub_src}",
        "",
        "| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT/LNS | Checker | Paper LB | CP UB | ALNS-CP UB |",
        "| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |",
    ]
    for r in rows_sorted:
        lines.append(
            f"| `{r['instance']}` | {r['init_lb']} | {r['init_ub']} | {r['final_lb']} | {r['final_ub']} | "
            f"{r['optimal']} | {r['gap_pct']} | {r['elapsed_s']} | "
            f"{r['sat_events']}/{r['unsat_events']}/{r['abort_events']}/{r['lns_events']} | {r['checker']} | "
            f"{r['paper_lb']} | {r['paper_cp_ub']} | {r['paper_alns_ub']} |"
        )
    if rows_sorted:
        n = len(rows_sorted)
        opt_cnt = sum(1 for r in rows_sorted if r["optimal"] == "true")
        avg_ub = sum(int(r["final_ub"]) for r in rows_sorted) / n
        avg_gap = sum(float(r["gap_pct"]) for r in rows_sorted) / n
        avg_t = sum(float(r["elapsed_s"]) for r in rows_sorted) / n
        lines.append(
            f"| **Avg ({n})** | — | — | — | **{avg_ub:.2f}** | **{opt_cnt}/{n}** | **{avg_gap:.2f}** | **{avg_t:.2f}** | — | — | — | — | — |"
        )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(
        description="Chạy benchmark rcfjssp_mt trên các instance trong Experiment/, ghi log và tổng hợp."
    )
    parser.add_argument("--mode", default=None, choices=["equidistant", "bisect", "upper", "linear", "hybrid"],
                        help="Cách chọn horizon cho các luồng giải đầy đủ (mặc định: upper; hybrid khi có --lns-threads)")
    parser.add_argument("--threads", type=int, default=12, help="Số luồng SAT cho mỗi instance (mặc định: 4)")
    parser.add_argument("--time-limit", type=int, default=1800, help="Giới hạn thời gian mỗi instance, giây (mặc định: 1800)")
    parser.add_argument("--lns-threads", type=int, default=0, help="Số luồng (trong --threads) chạy SAT-LNS; 0 = SAT thuần (mặc định: 0)")
    parser.add_argument("--lns-time", type=float, default=None, help="Giới hạn thời gian mỗi bài toán con SAT-LNS, giây")
    parser.add_argument("--seed", type=int, default=None, help="Seed cho Kissat và SAT-LNS")
    parser.add_argument("--gap-threshold", type=float, default=None, help="Tuỳ chọn --gap-threshold truyền cho rcfjssp_mt")
    parser.add_argument("--jobs", type=int, default=1, help="Số instance chạy đồng thời (mặc định: 1 = tuần tự)")
    parser.add_argument("--instances", nargs="*", help="Danh sách tên instance (vd: lcbrtu_0 lcbrtu_1). Mặc định: tất cả .fjs")
    parser.add_argument("--output-dir", type=Path, help="Thư mục lưu log và bảng tổng hợp")
    parser.add_argument("--no-greedy-ub", dest="use_greedy_ub", action="store_false", help="Không dùng greedy2.py làm --ub")
    parser.add_argument("--no-checker", dest="use_checker", action="store_false", help="Bỏ qua bước kiểm chứng bằng checker.py")
    parser.add_argument("--resume", action="store_true", help="Bỏ qua instance đã có kết quả [RESULT] trong log")
    parser.set_defaults(use_greedy_ub=True, use_checker=True)
    args = parser.parse_args()
    if args.mode is None:
        args.mode = "hybrid" if args.lns_threads > 0 else "upper"

    if not BIN.exists():
        print(f"Không tìm thấy binary {BIN}. Hãy biên dịch trước!", file=sys.stderr)
        sys.exit(1)

    lns_suffix = f"_lns{args.lns_threads}" if args.lns_threads > 0 else ""
    log_dir = args.output_dir or (
        ROOT / "multi_process" / "logs" / f"{args.mode}_{args.threads}t_{args.time_limit}s{lns_suffix}"
    )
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

    if not instances:
        print(f"Không có file .fjs nào trong {EXP_DIR}", file=sys.stderr)
        sys.exit(1)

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
                row = parse_log(existing, name, -1, 0.0, 0, checker_status)
                with lock:
                    rows.append(row)
                    write_summary(rows, log_dir, args)
                print(f"[{idx+1}/{len(instances)}] SKIP {name} (đã hoàn tất trong {log_path.name})", flush=True)
                return

        if stop_event.is_set():
            return

        cmd = [
            str(BIN),
            str(inst_path),
            "--threads", str(args.threads),
            "--mode", args.mode,
            "--time-limit", str(args.time_limit),
            "--schedule-output", str(sched_path),
        ]
        if args.gap_threshold is not None:
            cmd.extend(["--gap-threshold", str(args.gap_threshold)])
        if args.seed is not None:
            cmd.extend(["--seed", str(args.seed)])
        if args.lns_threads > 0:
            cmd.extend(["--lns-threads", str(args.lns_threads)])
            if args.lns_time is not None:
                cmd.extend(["--lns-time", str(args.lns_time)])

        greedy_info = "N/A (mặc định)"
        fallback_ub = -1
        if args.use_greedy_ub:
            if args.lns_threads > 0:
                greedy_path = log_dir / f"{name}.greedy.json"
                init_ub, greedy_ms = get_greedy_ub(inst_path, greedy_path)
                cmd.extend(["--init-schedule", str(greedy_path)])
            else:
                init_ub, greedy_ms = get_greedy_ub(inst_path)
                cmd.extend(["--ub", str(init_ub)])
            greedy_info = f"{init_ub} ({greedy_ms:.2f} ms)"
            fallback_ub = init_ub

        print(f"\n[{idx+1}/{len(instances)}] START {name} | UB={greedy_info} | log={log_path.name}", flush=True)
        t0 = time.perf_counter()
        log_lines = []
        stream_to_console = args.jobs == 1

        with open(log_path, "w", encoding="utf-8") as lf:
            lf.write(f"# Command: {' '.join(cmd)}\n")
            lf.write(f"# Started: {datetime.datetime.now().isoformat(timespec='seconds')}\n")
            lf.write(f"# Greedy UB: {greedy_info}\n\n")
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
                    if stream_to_console:
                        print(f"  {line}", end="", flush=True)
                exit_code = proc.wait()
            finally:
                with lock:
                    active_procs.discard(proc)

            wall = time.perf_counter() - t0
            lf.write(f"\n# Finished: {datetime.datetime.now().isoformat(timespec='seconds')}\n")
            lf.write(f"# Wall time: {wall:.2f}s | Exit code: {exit_code}\n")

        full_text = "\n".join(log_lines)
        checker_status = run_checker(inst_path, sched_path, args.use_checker)
        row = parse_log(full_text, name, fallback_ub, wall, exit_code, checker_status)
        with lock:
            rows.append(row)
            write_summary(rows, log_dir, args)

        print(
            f"[{idx+1}/{len(instances)}] DONE  {name} | LB={row['final_lb']} UB={row['final_ub']} "
            f"opt={row['optimal']} gap={row['gap_pct']}% t={row['elapsed_s']}s "
            f"events={row['sat_events']}/{row['unsat_events']}/{row['abort_events']}/{row['lns_events']} "
            f"checker={checker_status} rc={exit_code}",
            flush=True,
        )

    print(
        f"Chạy {len(instances)} instance | mode={args.mode} | threads={args.threads} | lns_threads={args.lns_threads} | "
        f"time_limit={args.time_limit}s | jobs={args.jobs} | greedy_ub={args.use_greedy_ub}\n"
        f"Lưu log & tổng hợp tại: {log_dir}",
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

    total_wall = time.perf_counter() - t_all
    print(f"\nHoàn tất trong {total_wall:.2f}s. Xem bảng tổng hợp tại: {log_dir / 'summary.md'}", flush=True)


if __name__ == "__main__":
    main()
