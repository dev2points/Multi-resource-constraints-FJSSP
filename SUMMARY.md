# Tổng kết triển khai SAT Solver cho RCFJSSP

Tài liệu này ghi lại những gì đã thực hiện trong phiên làm việc: tìm hiểu bài toán **Resource-Constrained Flexible Job Shop Scheduling Problem (RCFJSSP)**, xây dựng bộ giải SAT [main.py](file:///d:/Resource-constraint/main.py) theo đặc tả [encoding.tex](file:///d:/Resource-constraint/encoding.tex), và kiểm chứng kết quả bằng [checker.py](file:///d:/Resource-constraint/checker.py).

---

## 1. Tài liệu đã khảo sát
- [2025 (Q1) -A unified solution framework for flexible job shop scheduling problems with.pdf](file:///d:/Resource-constraint/2025%20(Q1)%20-A%20unified%20solution%20framework%20for%20flexible%20job%20shop%20scheduling%20problems%20with.pdf) — bài báo EJOR 2025 của Kasapidis et al. mô hình hoá CP và ALNS-CP cho FJSSP nhiều ràng buộc tài nguyên; Bảng 10 chứa kết quả chuẩn cho bộ `lcbrtu0`–`lcbrtu9`.
- [Resource_Constraint_FJSSP.pdf](file:///d:/Resource-constraint/Resource_Constraint_FJSSP.pdf) — mô tả toán học và định dạng file dữ liệu `.fjs`.
- [encoding.tex](file:///d:/Resource-constraint/encoding.tex) / [encoding.pdf](file:///d:/Resource-constraint/encoding.pdf) — đặc tả tiền xử lý, biến mệnh đề, các họ ràng buộc CNF/PB, transitive closure, heuristic UB/LB và 3 chiến lược tìm kiếm (`tighten`, `hybrid`, `hybridg`).
- [checker.py](file:///d:/Resource-constraint/checker.py) — bộ kiểm tra nghiệm độc lập cho file `.fjs` và lịch `.json`.
- [greedy1.py](file:///d:/Resource-constraint/greedy1.py), [greedy2.py](file:///d:/Resource-constraint/greedy2.py) — các solver greedy có sẵn trong thư mục.
- Dữ liệu thực nghiệm: `Experiment/lcbrtu_0.fjs` đến `lcbrtu_9.fjs` (và bản sao `lcbrtu_0.fjs` ở thư mục gốc).

---

## 2. Triển khai `main.py`

Đã viết [main.py](file:///d:/Resource-constraint/main.py) bằng Python sử dụng `pysat` (`cadical195`, `CardEnc`, `ITotalizer`, `IDPool`) và tự cài đặt bộ mã hoá PB bằng BDD có memoization (`encode_pb_leq_bdd`) để không phụ thuộc gói ngoài `pypblib`.

| Mục trong `encoding.tex` | Triển khai trong `main.py` |
| :--- | :--- |
| Mục 2.1 — Lọc & chuẩn hoá | `active_tools`, `active_utilities`, `gcd_normalize_pb` |
| Mục 2.2–2.4 — Tiền xử lý lặp | `init_window`, `oper_preprocess`, `stock_preprocess`, `preprocess_windows` |
| Mục 3 — Biến mệnh đề | `m`, `s`, `x`, `f`, `xf`, `e`, `a`, `b`, `busy` (kèm helper hằng `True`/`False` cho biên ngoài miền) |
| Mục 4.1 — Liên kết start–finish (Cách 2) | `SATModel._encode_start_finish_link`: `m_{i,k} -> (xf_{i,t+p_{i,k}} <-> x_{i,t})` |
| Mục 4.2 — Ordering | `SATModel._encode_ordering` cho `(x, s)` và `(xf, f)` |
| Mục 4.3 — Mode Selection | `SATModel._encode_mode_selection`: `CardEnc.equals(..., ladder)` |
| Mục 4.4 — Precedence | `SATModel._encode_precedence`: `x_{j,t} -> xf_{i,t}` |
| Mục 4.5 — Active state (1 chiều) | `SATModel._encode_active_state`: `x & ~xf -> e`, `m & e -> a` |
| Mục 4.6 — Machine No-Overlap (Cách 2) | `SATModel._encode_machine_no_overlap`: `CardEnc.atmost(..., bound=1, ladder)` |
| Mục 4.7 — Family G (Tools) | `SATModel._encode_tools`: `CardEnc.atmost(..., seqcounter)` sau bộ lọc |
| Mục 4.8 — Family H (Utilities, Cách 1) | `SATModel._encode_utilities`: `encode_pb_leq_bdd` sau bộ lọc |
| Mục 4.9 — Family I (Machine Buffers, Cách 1) | `SATModel._encode_machine_buffers`: `busy_{k,t}` + `ITotalizer` (clause trực tiếp khi `y_k = 0`) |
| Mục 4.10 — Non-renewable & WIP Buffers | `SATModel._encode_non_renewable_and_wip`: chuẩn hoá GCD + `encode_pb_leq_bdd` |
| Mục 5 — Transitive closure & assumptions | `SATModel._encode_transitive_closure`, `SATModel.makespan_assumptions` |
| Mục 6 — LB & heuristic UB | `compute_lb`, `_build_greedy_schedule` (`ready`/`short`/`long`/`rnd` × `finish`/`start`/`jit`), `_right_shift`, `find_initial_ub` |
| Mục 7 — Chiến lược tìm kiếm | `solve_rcfjssp` hỗ trợ `tighten`, `hybrid`, `hybridg` (`--alpha 0.95`) |
| Xuất lịch JSON | `export_schedule` đúng định dạng của `checker.py` |

---

## 3. Cách hoạt động của 3 chiến lược tìm kiếm (`solve_rcfjssp`)

Trước khi chạy strategy, bộ giải tính cận dưới `lo = LB = max(LB_base, LB_dep)` — trong đó `LB_base = max(max_j chain_j, ceil(sum_j chain_j / m))` và `LB_dep` là giá trị `H >= LB_base` nhỏ nhất sao cho vòng lặp tiền xử lý `preprocess_windows(inst, H, rules)` khả thi (tìm bằng galloping + binary search). Sau đó tìm cận trên `best_cmax = UB` (qua heuristic greedy trong `--ub-budget` giây, hoặc nhận từ `--initial-ub`) và đặt `hi = best_cmax - 1` để tìm kiếm trong khoảng `[lo, hi]`.

Khi chạy **incremental** (`_solve_incremental`) trên một solver đã build:
- Với `mid = (lo + hi) // 2`, truyền các assumption `xf_{last_j, mid}` cho mọi job `j` (nếu có job nào `xf_lit` là `False` do `mid < EF[last_j]` thì coi ngay là `UNSAT` và đặt `lo = mid + 1`).
- **Nếu `SAT`:** decode `Cmax` thực tế từ model, cập nhật `best_cmax = Cmax`, `hi = Cmax - 1`.
- **Nếu `UNSAT`:** giữ nguyên learnt clauses trong solver, đặt `lo = mid + 1`.
- Lặp lại cho đến khi `lo > hi` (khi đó `lo >= best_cmax`, chứng minh tối ưu) hoặc hết `--time-limit`.

### a) `tighten` — Build một lần, tìm kiếm nhị phân incremental
1. Tiền xử lý và build SAT solver **duy nhất một lần** với horizon `H = best_cmax`.
2. Gọi `_solve_incremental` trong `[lo, hi]`.
- **Ưu điểm:** giữ lại toàn bộ learnt clauses giữa các bước; nhanh nhất khi `UB` ban đầu nhỏ và đã gần giá trị tối ưu (như `exp1–3`).
- **Nhược điểm:** nếu `UB` ban đầu quá lớn, số biến/mệnh đề rất nhiều và tốn bộ nhớ/thời gian ngay từ đầu.

### b) `hybrid` — 2 phase: thăm dò chia đôi rồi mới incremental
- **Phase 1 (Probing):** lặp khi `lo <= hi`:
  1. Chọn `H = (lo + hi) // 2`.
  2. Tiền xử lý và **build mới** một SAT solver đúng ở horizon `H` rồi gọi `solver.solve()` (không dùng assumption).
  3. **Nếu `SAT`:** decode `Cmax`, lưu nghiệm tốt nhất, đặt `hi = Cmax - 1`, tiếp tục Phase 1.
  4. **Nếu `UNSAT`** (hoặc infeasible ngay ở tiền xử lý): đặt `lo = H + 1` và **kết thúc Phase 1**.
  5. Huỷ solver tạm sau mỗi probe.
- **Phase 2 (Incremental):** nếu vẫn còn `lo <= hi`, build lại SAT solver tại `H = hi` (nhỏ hơn nhiều so với `UB` ban đầu) và chạy `_solve_incremental` trên `[lo, hi]`.
- **Ưu điểm:** giảm mạnh kích thước công thức SAT trước khi bước vào tìm kiếm incremental.

### c) `hybridg` — 2 phase, Phase 1 giảm dần theo tỉ lệ `alpha` (mặc định)
Giống `hybrid`, chỉ khác công thức chọn `H` ở Phase 1:
$$
H = \max\!\left(\left\lfloor \frac{lo + hi}{2} \right\rfloor,\ \min\!\big(hi,\ \lfloor \alpha \cdot (hi + 1) \rfloor\big)\right)
$$
với `hi + 1` là incumbent (`best_cmax`) hiện tại và `alpha < 1` (mặc định `0.95`).
- Khi `LB` còn xa `UB`, mỗi probe sẽ hỏi ngay dưới incumbent một bậc tỉ lệ ($\approx 95\%$ của incumbent) thay vì nhảy thẳng xuống giữa khoảng `[lo, hi]`.
- **Nếu probe `SAT`:** incumbent giảm xuống theo `Cmax` decode được.
- **Nếu probe `UNSAT`:** đặt `lo = H + 1`, thoát Phase 1 và chuyển sang Phase 2 (build solver tại `hi` và giải incremental).
- **Ưu điểm:** tránh bị kẹt sớm ở một probe quá khó ở giữa `[lo, hi]` khi `LB` xa tối ưu; trong trường hợp hết thời gian ở Phase 1 vẫn liên tục cải thiện được cận trên.

### d) `incremental` — Build một lần, giảm tuần tự `UB - 1`
1. Tiền xử lý và build SAT solver **duy nhất một lần** với horizon `H = best_cmax`.
2. Gọi `_solve_incremental(..., linear=True)` bắt đầu từ `target = hi = UB - 1`:
   - **Nếu `SAT`:** decode `Cmax`, cập nhật `best_cmax = Cmax`, `hi = Cmax - 1`, tiếp tục hỏi `target = hi` (bước lùi tuần tự).
   - **Nếu `UNSAT`:** đặt `lo = target + 1` → chứng minh `best_cmax` là tối ưu và kết thúc.
- **Ưu điểm:** không bao giờ nhảy sâu vào vùng UNSAT khó ở giữa khoảng `[lo, hi]`; luôn giữ learnt clauses và liên tục hạ dần `UB` theo từng bậc nhỏ.

### e) `tighten_inc` — Build một lần, `tighten` đến ngưỡng gap rồi chuyển sang `incremental`
1. Build SAT solver **duy nhất một lần** tại `H = best_cmax`.
2. Giai đoạn đầu chạy **nhị phân (`tighten`, assumptions)** cho tới khi `gap = (best_cmax - lo) / lo <= --gap-threshold` (mặc định `0.10` = 10%, có thể đặt `0.05` = 5%).
3. Ngay khi đạt ngưỡng, **giữ nguyên cùng solver và learnt clauses**, chuyển sang **giảm tuần tự (`incremental`, unit clause vĩnh viễn)** từ `hi = best_cmax - 1` cho tới khi `UNSAT` (chứng minh tối ưu).
- **Ưu điểm:** nhảy nhanh qua đoạn đầu khi `UB` còn xa `LB`, và tránh bị sa lầy vào các probe `UNSAT` khó khi đã vào vùng sát tối ưu.

| Strategy | Số lần build solver | Cách chọn `H` / `target` | Phù hợp khi |
| :--- | :--- | :--- | :--- |
| `tighten` | 1 lần (tại `UB` ban đầu) | Nhị phân `(lo + hi) // 2` | `UB` nhỏ và gần tối ưu |
| `incremental` | 1 lần (tại `UB` ban đầu) | Tuần tự `hi` (`UB - 1`, unit clause) | `UB` đã gần tối ưu |
| `tighten_inc` | 1 lần (tại `UB` ban đầu) | Nhị phân đến `gap <= threshold`, sau đó tuần tự (unit clause) | `UB` còn xa `LB` nhưng vẫn muốn kết thúc an toàn bằng `incremental` |
| `hybrid` | Nhiều lần ở P1 + 1 lần ở P2 | P1: `(lo + hi) // 2`, P2: nhị phân | `UB` lớn, cần thu gọn công thức nhanh |
| `hybridg` | Nhiều lần ở P1 + 1 lần ở P2 | P1: `max(mid_bin, min(hi, int(alpha * (hi + 1))))`, P2: nhị phân | `UB` lớn và `LB` còn xa tối ưu |

---

## 4. Lỗi biên đã phát hiện và sửa khi kiểm thử

1. **Liên kết start–finish bị hở miền finish (`_encode_start_finish_link`):**
   - Ban đầu vòng lặp chỉ duyệt `t` trong `[ES, LS]`. Với operation có `p_{i,k} > p_min`, literal `xf_{i, tf}` với `EF <= tf < ES + p_{i,k}` không bị cấm, dẫn đến khi dùng assumption `xf_{i, 14}` solver có thể trả `SAT` nhưng decode ra `Cmax = 15`.
   - **Sửa:** mở rộng vòng lặp thành `range(min(es, ef - pt), max(ls, lf - pt) + 1)` để phủ cả miền finish `[EF, LF]`, đảm bảo `m_{i,k}` cấm mọi `xf_{i, tf}` sớm hơn `ES + p_{i,k}`.
2. **Chỉ số tổng trong Transitive closure (`_encode_transitive_closure`):**
   - Giữa hai operation `i_a -> ... -> i_b` (`b > a`), `i_b` phải bắt đầu sau `i_a` ít nhất `sum_{q=a}^{b-1} p_min[i_q]` (dùng `pref[b_idx] - pref[a_idx]` thay vì `b_idx + 1`), và sau `f_{i_a}` ít nhất `sum_{q=a+1}^{b-1} p_min[i_q]`.

---

## 5. Môi trường & kết quả kiểm thử

- **Môi trường:** `python` mặc định (`miniconda3`, Python 3.13) không có `pysat`; môi trường `py -3.14` có sẵn `pysat 1.9.dev15` (hỗ trợ `cadical195`, `cadical153`, `CardEnc`, `ITotalizer`, không có `pypblib`).
- **Kiểm thử trên instance tổng hợp** (3 jobs, 6 ops, 3 machines, 2 tools, 2 utilities, 1 WIP buffer, 2 non-renewable resources, gồm cả `y_k = 0` và `y_k = 1`):
  - Với `--ub-budget 0.5`: cả 3 chiến lược (`tighten`, `hybrid`, `hybridg`) đạt `Cmax=14 | LB=14 | OPTIMAL=True` → `checker.py`: **ACCEPTED**.
  - Với `--initial-ub 22` (ép SAT solver tự giải và decode):
    - `tighten`: `Cmax=14 | LB=14 | OPTIMAL=True` (`0.01s`) → `checker.py`: **ACCEPTED**
    - `hybrid`: `Cmax=14 | LB=14 | OPTIMAL=True` (`0.01s`) → `checker.py`: **ACCEPTED**
    - `hybridg`: `Cmax=14 | LB=14 | OPTIMAL=True` (`0.01s`) → `checker.py`: **ACCEPTED**

---

- **Nâng cấp `compute_lb` bằng `LB_dep`:** đo trên toàn bộ 10 instance `Experiment/lcbrtu_0.fjs`–`lcbrtu_9.fjs`, `LB_dep` tiệm cận sát `paperLB` (chạy trong vài mili-giây, hoàn toàn exact):

| Instance | `LB_base` | `LB_dep` (mới) | `paperLB` | `ALNS-CP` | Gap `LB_base` | Gap `LB_dep` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `lcbrtu_0` | 231 | **288** | 293 | 345 | 49.4% | **19.8%** |
| `lcbrtu_1` | 132 | **294** | 299 | 312 | 136.4% | **6.1%** |
| `lcbrtu_2` | 111 | **255** | 258 | 278 | 150.5% | **9.0%** |
| `lcbrtu_3` | 139 | **296** | 297 | 405 | 191.4% | **36.8%** |
| `lcbrtu_4` | 182 | **279** | 288 | 314 | 72.5% | **12.5%** |
| `lcbrtu_5` | 121 | **276** | 276 | 356 | 194.2% | **29.0%** |
| `lcbrtu_6` | 114 | **282** | 283 | 297 | 160.5% | **5.3%** |
| `lcbrtu_7` | 111 | **261** | 264 | 288 | 159.5% | **10.3%** |
| `lcbrtu_8` | 203 | **256** | 256 | 390 | 92.1% | **52.3%** |
| `lcbrtu_9` | 179 | **284** | 294 | 305 | 70.4% | **7.4%** |

## 6. Cách sử dụng

```powershell
# Giải instance với chiến lược hybridg và xuất lịch JSON
py -3.14 main.py Experiment/lcbrtu_0.fjs --strategy hybridg --alpha 0.95 --ub-budget 30 --time-limit 300 --schedule-output out.json

# Kiểm chứng lịch độc lập bằng checker.py
py -3.14 checker.py Experiment/lcbrtu_0.fjs out.json
```

Các tuỳ chọn chính:
- `--strategy {tighten,hybrid,hybridg}` (mặc định: `hybridg`)
- `--alpha` (mặc định: `0.95`, dùng cho `hybridg`)
- `--ub-budget` (giây cho heuristic tìm UB, mặc định: `30.0`)
- `--time-limit` (giới hạn tổng thời gian giải)
- `--initial-ub` (truyền trực tiếp cận trên ban đầu nếu đã có)
- `--solver` (mặc định: `cadical195`)
- `--no-tools`, `--no-utilities`, `--no-machine-buffers`, `--no-resources` (tắt từng họ ràng buộc khi thử nghiệm)
