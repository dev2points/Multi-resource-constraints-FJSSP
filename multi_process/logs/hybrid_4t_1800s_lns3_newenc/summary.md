# Tổng hợp kết quả `rcfjssp_mt` (mode `hybrid`, 4 threads, 3 luồng SAT-LNS, 1800s)

- Cập nhật lần cuối: 2026-12-24T13:47:54
- Thư mục log: `multi_process/logs/hybrid_4t_1800s_lns3_newenc`
- Strategy: `hybrid` | Threads/instance: `4` | Time limit: `1800s` | Song song: `1` instance
- Cận trên ban đầu (`--ub`): lịch của greedy2.py (`--init-schedule`)

| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT/LNS | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 288 | 554 | 321 | 335 | false | 4.36 | 1800.01 | 2/1/6/58 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_3` | 296 | 622 | 336 | 372 | false | 10.71 | 1800.06 | 0/1/3/99 | ACCEPTED | 297 | 411 | 405 |
| `lcbrtu_5` | 276 | 602 | 316 | 337 | false | 6.65 | 1800.04 | 1/1/2/78 | ACCEPTED | 276 | 359 | 356 |
| `lcbrtu_8` | 256 | 581 | 256 | 363 | false | 41.80 | 1800.04 | 0/0/2/81 | ACCEPTED | 256 | 406 | 390 |
| **Avg (4)** | — | — | — | **351.75** | **0/4** | **15.88** | **1800.04** | — | — | — | — | — |
