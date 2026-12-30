"""Đi xuống bằng cách nới đều bán kính: hỏi ±d với nhiều d cùng lúc, có lịch tốt hơn thì chuyển sang lịch đó.
descend.py PROBE INSTANCE_ID LỊCH.json GIÂY "d1 d2 ..." OUT.json"""
import json, random, re, subprocess, sys, tempfile, time
from pool import load, R
probe, i, src, budget, ds, out = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4]), [int(x) for x in sys.argv[5].split()], sys.argv[6]
s, _ = load(src); rnd = random.Random(11); t0 = time.time()
keys = sorted(json.loads(open(src).read())["schedule"], key=lambda x: tuple(map(int, re.match(r"J(\d+)\.O(\d+)", x).groups())))
C = max(e for *_, e in s); print(f"[{0:6.1f}s] lcbrtu_{i} bắt đầu Cmax {C}", flush=True); proven = {}
while time.time() - t0 < budget:
    left = budget - (time.time() - t0)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        for d in ds: f.write(f"d{d} {C - 1} {left:.0f} {rnd.randrange(1 << 30)} 15 " + " ".join(f"{max(0, a - d)} {a + d}" for _, a, _ in s) + "\n")
    p = subprocess.Popen([probe, str(R / f"Experiment/lcbrtu_{i}.fjs"), f.name, str(len(ds))], stdout=subprocess.PIPE, text=True); proven[C] = 0; found = False
    for l in p.stdout:
        v = l.split()
        if v[1] == "20": proven[C] = max(proven[C], int(v[0][1:])); print(f"[{time.time() - t0:6.1f}s] Cmax {C}: ±{v[0][1:]} rỗng ({float(v[2]):.0f}s)", flush=True)
        if v[1] == "10":
            z = list(map(int, v[6:])); s = [tuple(z[3 * q:3 * q + 3]) for q in range(len(z) // 3)]; C = int(v[5]); found = True
            print(f"[{time.time() - t0:6.1f}s] ±{v[0][1:]} -> Cmax {C} ({float(v[2]):.0f}s)", flush=True); p.kill(); break
    p.wait()
    if not found: break
o = json.loads(open(src).read()); o["schedule"] = {k: list(x) for k, x in zip(keys, s)}; open(out, "w").write(json.dumps(o, indent=1))
print(f"lcbrtu_{i} kết thúc Cmax {C}", subprocess.run([sys.executable, str(R / "checker.py"), str(R / f"Experiment/lcbrtu_{i}.fjs"), out], capture_output=True, text=True).stdout.strip().splitlines()[-1], flush=True)
