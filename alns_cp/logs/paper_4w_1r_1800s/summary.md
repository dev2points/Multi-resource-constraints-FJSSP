# Tổng hợp kết quả `ALNS-CP` (Kasapidis et al., EJOR 2025) — 4 workers, 1 runs, 1800s/run

- Cập nhật lần cuối: 2026-12-24T20:37:57
- Thư mục log: `D:\Multi-resource-constraints-FJSSP\alns_cp\logs\paper_4w_1r_1800s`
- Tham số (Mục 5.2): `NE=200, NT=25, G=1000000, delta=0.1, gamma=20, lam=0.5`
- Workers/instance: `4` | Runs/instance: `1` | Time limit/run: `1800s` | Song song: `1` instance

| Instance | LB | Cmax (UB) | Optimal | Gap (%) | Iters | Time (s) | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | :---: | ---: | ---: | ---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 293.00 | 343 | false | 17.06 | 524 | 1801.00 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_3` | 297.00 | 379 | false | 27.61 | 477 | 1799.55 | ACCEPTED | 297 | 411 | 405 |
| `lcbrtu_5` | 276.00 | 349 | false | 26.45 | 451 | 1802.62 | ACCEPTED | 276 | 359 | 356 |
| `lcbrtu_8` | 256.00 | 379 | false | 48.05 | 529 | 1799.49 | ACCEPTED | 256 | 406 | 390 |
| **Avg (4/4)** | — | **362.50** | **0/4** | **29.79** | — | **1800.66** | — | — | — | — |
