# Tổng hợp kết quả `docplex.cp (CP Optimizer)` (4 workers, 1800s)

- Cập nhật lần cuối: 2026-12-22T17:45:44
- Thư mục log: `/home/ap/Research/Multi-resource-constraints-FJSSP/cp/logs/docplex_4w_1800s`
- Solver: `docplex` | Workers/instance: `4` | Time limit: `1800s` | Song song: `1` instance

| Instance | Status | LB | Cmax (UB) | Optimal | Gap (%) | Time (s) | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | :---: | ---: | ---: | :---: | ---: | ---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | Feasible | 293.00 | 341 | false | 16.38 | 1800.05 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_1` | Optimal | 312.00 | 312 | true | 0.00 | 8.03 | ACCEPTED | 299 | 312 | 312 |
| `lcbrtu_2` | Optimal | 277.00 | 277 | true | 0.00 | 46.81 | ACCEPTED | 258 | 280 | 278 |
| `lcbrtu_3` | UNKNOWN | - | - | false | - | 1271.91 | N/A (no schedule) | 297 | 411 | 405 |
| **Avg (3/4)** | — | — | **310.00** | **2/3** | **5.46** | **618.30** | — | — | — | — |
