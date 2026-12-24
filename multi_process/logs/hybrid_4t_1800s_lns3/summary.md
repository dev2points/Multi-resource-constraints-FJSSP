# Tổng hợp kết quả `rcfjssp_mt` (mode `hybrid`, 4 threads, 3 luồng SAT-LNS, 1800s)

- Cập nhật lần cuối: 2026-12-24T00:19:05
- Thư mục log: `/home/user/Multi-resource-constraints-FJSSP/multi_process/logs/hybrid_4t_1800s_lns3`
- Strategy: `hybrid` | Threads/instance: `4` | Time limit: `1800s` | Song song: `1` instance
- Cận trên ban đầu (`--ub`): lịch của greedy2.py (`--init-schedule`)

| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT/LNS | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 288 | 554 | 321 | 335 | false | 4.36 | 1800.04 | 0/1/9/76 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_3` | 296 | 622 | 296 | 381 | false | 28.72 | 1800.06 | 0/0/2/91 | ACCEPTED | 297 | 411 | 405 |
| `lcbrtu_5` | 276 | 602 | 276 | 351 | false | 27.17 | 1800.02 | 0/0/3/90 | ACCEPTED | 276 | 359 | 356 |
| `lcbrtu_8` | 256 | 581 | 256 | 364 | false | 42.19 | 1800.06 | 0/0/2/86 | ACCEPTED | 256 | 406 | 390 |
| **Avg (4)** | — | — | — | **357.75** | **0/4** | **25.61** | **1800.05** | — | — | — | — | — |
