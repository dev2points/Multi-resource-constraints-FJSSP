"""Standalone schedule checker for the resource-constrained flexible job shop (RCFJSSP).

Input : an instance file (.fjs, the benchmark format) and a schedule file (.json).
Output: ACCEPTED, or REJECTED with the list of violated rules.

It re-derives feasibility from the instance alone: it imports no solver and no encoder, and nothing here
depends on how a schedule was found. Rules checked: operation order inside a job; one operation at a time on a
machine; tool copies in use; utility consumption; machine buffers (a finished operation waits in its machine's
buffer until its successor starts; a busy machine's buffer may not exceed its size); non-renewable resources
never negative and WIP buffers never above their capacity.

Schedule file: {"rules": {...}, "schedule": {"J1.O1": [machine, start, end], ...}}  (J = job, O = operation, from 1;
a schedule runs over integer time slots, end = start + processing time). "rules" is optional; each of
machine_buffers, tools, utilities, resources may be set to false when the experiment ran without that family.

Usage:  python checker.py instance.fjs schedule.json
"""
import json
import os
import subprocess
import sys
import tempfile


def parse(path):
    toks = open(path).read().split()
    p = 0

    def nxt():
        nonlocal p
        v = toks[p]; p += 1
        return float(v)
    n_jobs = int(nxt()); n_mach = int(nxt()); nxt()
    n_util = int(nxt()); n_tool = int(nxt()); n_wip = int(nxt()); n_arb = int(nxt())
    nxt(); nxt()
    mbuf = [int(nxt()) for _ in range(n_mach)]
    ucap = {}
    for _ in range(n_util):
        i = int(nxt()); ucap[i] = nxt()
    tcap = {}
    for _ in range(n_tool):
        i = int(nxt()); tcap[i] = int(nxt())
    wcap = {}
    for _ in range(n_wip):
        i = int(nxt()); wcap[i] = nxt()
    arb = {}
    for _ in range(n_arb):
        i = int(nxt()); b = int(nxt()); s = nxt(); nxt(); arb[i] = dict(buf=b, init=s)
    jobs = []
    for _ in range(n_jobs):
        req = {}
        for _ in range(int(nxt())):
            r = int(nxt()); req[r] = nxt()
        prod = {}
        for _ in range(int(nxt())):
            r = int(nxt()); prod[r] = nxt()
        ops = []
        for _ in range(int(nxt())):
            t = int(nxt()); nm = int(nxt())
            modes = {}
            for _ in range(nm):
                mid = int(nxt()); pt = int(nxt())
                us = {}
                for q in range(n_util):
                    uid = int(nxt()); us[uid] = nxt()
                modes[mid] = (pt, us)
            ops.append(dict(tool=None if t <= 0 else t, modes=modes))
        jobs.append(dict(req=req, prod=prod, ops=ops))
    return dict(n_jobs=n_jobs, n_mach=n_mach, n_util=n_util, n_tool=n_tool, n_arb=n_arb,
                mbuf=mbuf, ucap=ucap, tcap=tcap, wcap=wcap, arb=arb, jobs=jobs)


def check(d, sched, rules):
    """sched: op index -> (machine, start, end). Returns the list of violations (empty = accepted)."""
    ops, job_ops = [], []
    for jx, j in enumerate(d['jobs']):
        idxs = []
        for ox, o in enumerate(j['ops']):
            ops.append(dict(job=jx, pos=ox, tool=o['tool'], modes=o['modes'])); idxs.append(len(ops) - 1)
        job_ops.append(idxs)
    for idxs in job_ops:
        for a, i in enumerate(idxs):
            ops[i]['succ'] = idxs[a + 1] if a + 1 < len(idxs) else None
    machines = list(range(1, d['n_mach'] + 1))
    bad = []
    for i, o in enumerate(ops):
        if i not in sched:
            bad.append('operation %d has no entry' % i); return bad
        k, st, en = sched[i]
        if k not in o['modes']:
            bad.append('operation %d is not allowed on machine %d' % (i, k))
        elif en - st != o['modes'][k][0]:
            bad.append('operation %d on machine %d runs %d slots, needs %d' % (i, k, en - st, o['modes'][k][0]))
        if st < 0:
            bad.append('operation %d starts before 0' % i)
    if bad:
        return bad
    H = max(v[2] for v in sched.values())
    for i, o in enumerate(ops):
        if o['succ'] is not None and sched[o['succ']][1] < sched[i][2]:
            bad.append('precedence %d->%d' % (i, o['succ']))
    for k in machines:
        iv = sorted((sched[i][1], sched[i][2], i) for i in sched if sched[i][0] == k)
        for a in range(len(iv) - 1):
            if iv[a][1] > iv[a + 1][0]:
                bad.append('overlap on M%d: %d %d' % (k, iv[a][2], iv[a + 1][2]))
    if rules.get('tools', True) and d['n_tool']:
        for r, cap in d['tcap'].items():
            grp = [i for i, o in enumerate(ops) if o['tool'] == r]
            for t in range(H):
                c = sum(1 for i in grp if sched[i][1] <= t < sched[i][2])
                if c > cap:
                    bad.append('tool %d at t=%d: %d>%d' % (r, t, c, cap)); break
    if rules.get('utilities', True) and d['n_util']:
        for r, cap in d['ucap'].items():
            for t in range(H):
                s = 0
                for i in sched:
                    k, st, en = sched[i]
                    if st <= t < en:
                        s += ops[i]['modes'][k][1][r]
                if s > cap + 1e-9:
                    bad.append('utility %d at t=%d: %s>%s' % (r, t, s, cap)); break
    if rules.get('machine_buffers', True):
        for k in machines:
            yk = d['mbuf'][k - 1]
            resident = [i for i in sched if sched[i][0] == k and ops[i]['succ'] is not None]
            for t in range(H):
                lvl = sum(1 for i in resident if sched[i][2] <= t < sched[ops[i]['succ']][1])
                busy = any(sched[i][0] == k and sched[i][1] <= t < sched[i][2] for i in sched)
                if busy and lvl > yk:
                    bad.append('buffer M%d t=%d (busy): %d>%d' % (k, t, lvl, yk)); break
    if rules.get('resources', True) and d['n_arb']:
        Sj = [min(sched[i][1] for i in job_ops[jx]) for jx in range(d['n_jobs'])]
        Ej = [max(sched[i][2] for i in job_ops[jx]) for jx in range(d['n_jobs'])]
        for t in range(H + 1):
            lvl = {}
            for r in d['arb']:
                v = d['arb'][r]['init']
                for jx, j in enumerate(d['jobs']):
                    if r in j['prod'] and Ej[jx] <= t:
                        v += j['prod'][r]
                    if r in j['req'] and Sj[jx] <= t:
                        v -= j['req'][r]
                lvl[r] = v
                if v < -1e-9:
                    bad.append('resource %d negative at t=%d: %s' % (r, t, v))
            for z, cap in d['wcap'].items():
                s = sum(lvl[r] for r in d['arb'] if d['arb'][r]['buf'] == z)
                if s > cap + 1e-9:
                    bad.append('WIP %d at t=%d: %s>%s' % (z, t, s, cap))
            if bad:
                break
    return bad


def run(instance_path, schedule_path):
    """Returns the list of violations; empty means accepted."""
    d = parse(instance_path)
    rec = json.load(open(schedule_path))
    rules = rec.get('rules', {})
    names = {}
    for jx, j in enumerate(d['jobs']):
        for ox in range(len(j['ops'])):
            names['J%d.O%d' % (jx + 1, ox + 1)] = sum(len(jj['ops']) for jj in d['jobs'][:jx]) + ox
    sched = {names[k]: tuple(v) for k, v in rec['schedule'].items()}
    return check(d, sched, rules)


def run_main2_and_check(instance_path, restarts=50, seed=42):
    """Run main2.py, load its exported schedule, then verify it independently."""
    checker_dir = os.path.dirname(os.path.abspath(__file__))
    main2_path = os.path.join(checker_dir, "main2.py")
    schedule_file = tempfile.NamedTemporaryFile(
        mode="w", suffix=".json", prefix="rcfjssp_", delete=False
    )
    schedule_path = schedule_file.name
    schedule_file.close()
    try:
        command = [
            sys.executable,
            main2_path,
            instance_path,
            "--restarts",
            str(restarts),
            "--seed",
            str(seed),
            "--schedule-output",
            schedule_path,
        ]
        result = subprocess.run(command, text=True, encoding="utf-8")
        if result.returncode != 0:
            raise RuntimeError(
                f"main2.py failed with exit code {result.returncode}"
            )
        return run(instance_path, schedule_path)
    finally:
        try:
            os.remove(schedule_path)
        except OSError:
            pass


if __name__ == '__main__':
    if len(sys.argv) < 2 or len(sys.argv) > 4:
        sys.exit(
            "Usage: python checker.py INSTANCE [SCHEDULE.json] "
            "[--restarts N --seed N]"
        )
    if len(sys.argv) == 2:
        v = run_main2_and_check(sys.argv[1])
    else:
        v = run(sys.argv[1], sys.argv[2])
    if v:
        print('REJECTED'); [print('  ' + x) for x in v[:10]]; sys.exit(1)
    print('ACCEPTED')
