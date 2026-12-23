# Tổng hợp kết quả `rcfjssp_mt` (mode `upper`, 12 threads, 1800s)

- Cập nhật lần cuối: 2026-12-23T21:54:05
- Thư mục log: `/home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/logs/upper_12t_1800s`
- Strategy: `upper` | Threads/instance: `12` | Time limit: `1800s` | Song song: `1` instance
- Cận trên ban đầu (`--ub`): greedy2.py (deterministic, hợp lệ 100%)

| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 288 | 554 | 288 | 554 | false | 92.36 | 10.13 | 0/0/0 | N/A (no improvement) | 293 | 352 | 345 |
| **Avg (1)** | — | — | — | **554.00** | **0/1** | **92.36** | **10.13** | — | — | — | — | — |
