# Tổng hợp kết quả `rcfjssp_mt` (mode `upper`, 4 threads, 1800s)

- Cập nhật lần cuối: 2026-12-22T15:49:34
- Thư mục log: `/home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/logs/upper_4t_1800s`
- Strategy: `upper` | Threads/instance: `4` | Time limit: `1800s` | Song song: `1` instance
- Cận trên ban đầu (`--ub`): greedy2.py (deterministic, hợp lệ 100%)

| Instance | Init LB | Init UB | Final LB | Final UB (Cmax) | Optimal | Gap (%) | Time (s) | SAT/UNSAT/ABORT | Checker | Paper LB | CP UB | ALNS-CP UB |
| :--- | ---: | ---: | ---: | ---: | :---: | ---: | ---: | :---: | :---: | ---: | ---: | ---: |
| `lcbrtu_0` | 288 | 554 | 321 | 341 | false | 6.23 | 1800.04 | 13/1/16 | ACCEPTED | 293 | 352 | 345 |
| `lcbrtu_1` | 294 | 423 | 312 | 312 | true | 0.00 | 7.10 | 7/3/10 | ACCEPTED | 299 | 312 | 312 |
| `lcbrtu_2` | 255 | 405 | 277 | 277 | true | 0.00 | 24.62 | 10/2/17 | ACCEPTED | 258 | 280 | 278 |
| `lcbrtu_3` | 296 | 622 | 296 | 393 | false | 32.77 | 1800.10 | 12/0/20 | ACCEPTED | 297 | 411 | 405 |
| `lcbrtu_4` | 279 | 477 | 312 | 312 | true | 0.00 | 59.51 | 18/3/22 | ACCEPTED | 288 | 322 | 314 |
| `lcbrtu_5` | 276 | 602 | 276 | 350 | false | 26.81 | 1800.07 | 14/0/23 | ACCEPTED | 276 | 359 | 356 |
| `lcbrtu_6` | 282 | 338 | 296 | 296 | true | 0.00 | 8.58 | 10/2/12 | ACCEPTED | 283 | 299 | 297 |
| `lcbrtu_7` | 261 | 411 | 286 | 286 | true | 0.00 | 96.05 | 8/5/13 | ACCEPTED | 264 | 290 | 288 |
| `lcbrtu_8` | 256 | 581 | 256 | 387 | false | 51.17 | 1800.11 | 10/0/14 | ACCEPTED | 256 | 406 | 390 |
| `lcbrtu_9` | 284 | 423 | 305 | 305 | true | 0.00 | 6.75 | 7/2/13 | ACCEPTED | 294 | 305 | 305 |
| **Avg (10)** | — | — | — | **325.90** | **6/10** | **11.70** | **740.29** | — | — | — | — | — |
