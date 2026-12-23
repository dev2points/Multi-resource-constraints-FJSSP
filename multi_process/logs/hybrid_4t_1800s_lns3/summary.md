# Tổng hợp kết quả `rcfjssp_mt` (mode `hybrid`, 4 threads, 3 luồng SAT-LNS, 1800s)

- Cập nhật lần cuối: 2026-12-23T23:19:05
- Thư mục log: `/home/user/Multi-resource-constraints-FJSSP/multi_process/logs/hybrid_4t_1800s_lns3`
- Strategy: `hybrid` | Threads/instance: `4` | Time limit: `1800s` | Song song: `1` instance
- Cận trên ban đầu (`--ub`): lịch của greedy2.py (`--init-schedule`)

| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT/LNS | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 288 | 554 | 321 | 335 | false | 4.36 | 1800.04 | 0/1/9/76 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_3` | 296 | 622 | 296 | 381 | false | 28.72 | 1800.06 | 0/0/2/91 | ACCEPTED | 297 | 411 | 405 |
| **Avg (2)** | — | — | — | **358.00** | **0/2** | **16.54** | **1800.05** | — | — | — | — | — |
