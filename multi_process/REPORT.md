# Báo cáo kỹ thuật triển khai `multi_process` (RCFJSSP SAT đa luồng)

Tài liệu này tổng hợp toàn bộ kiến trúc, tiền xử lý, biến quyết định, kỹ thuật mã hoá SAT cho từng họ ràng buộc, cơ chế song song hoá, tích hợp **Kissat 4.0.5**, và công cụ chạy thực nghiệm đã triển khai trong thư mục `multi_process/`.

---

## 1. Tổng quan cấu trúc mã nguồn

| Tệp | Vai trò |
| :--- | :--- |
| [instance.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/instance.hpp) | Parser `.fjs`, scale số thực → nguyên, lọc `tools`/`utilities`, chuẩn hoá GCD, tiền xử lý cửa sổ thời gian & tồn kho, tính `LB`, xuất JSON lịch nguyên tử. |
| [sat_encoder.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/sat_encoder.hpp) | Toàn bộ bộ mã hoá SAT (order encoding, ladder AMO/EXACTLYONE, sequential counter, totalizer 1 chiều, memoized BDD cho PB) và hàm giải mã nghiệm `decode()`. |
| [kissat_solver.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/kissat_solver.hpp) | Wrapper RAII tối giản cho C API của Kissat (`libkissat.a`), bật `quiet=1`, hỗ trợ `add`, `solve`, `val`, `terminate`, `reserve`, `version`. |
| [bound_manager.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/bound_manager.hpp) | Bộ quản lý khoảng `[LB, UB - 1]` thread-safe, 5 chiến lược chia bound, theo dõi `in_flight`, ghi log `ASSIGN`/`SAT`/`UNSAT`/`ABORT`. |
| [lns.hpp](lns.hpp) | SAT-LNS: thu hẹp cửa sổ quanh một lịch, chọn vùng lân cận, đọc và kiểm tra lịch JSON ban đầu (mục 8). |
| [main.cpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/main.cpp) | CLI `rcfjssp_mt`, khởi tạo worker threads, registry `active_solvers` để gọi `kissat_terminate()` bất đồng bộ, watchdog thread cho `time_limit`. |
| [run_experiments.py](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/run_experiments.py) | Script tự động chạy hàng loạt instance trong `Experiment/`, lấy `--ub` từ `greedy2.py`, stream log, verify bằng `checker.py`, xuất `summary.csv` & `summary.md`. |
| [kissat/](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/kissat) | Mã nguồn & bản build Release của **Kissat 4.0.5** (`rel-4.0.5`, được ignore trong [.gitignore](file:///home/ap/Research/Multi-resource-constraints-FJSSP/.gitignore)). |
| [cadical/](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/cadical) | Mã nguồn & bản build Release của **CaDiCaL 3.1.1** (`rel-3.1.1`, giữ lại để đối chiếu; binary hiện tại không còn liên kết). |

### Luồng thực thi tổng quát

```mermaid
flowchart LR
  CLI["main.cpp<br/>(rcfjssp_mt)"] --> Parse["parse_fjs &<br/>compute_lb"]
  Parse --> BM["BoundManager<br/>[LB, UB-1], in_flight"]
  BM -->|"claim_next (ASSIGN)"| W["Worker 0..T-1"]
  W --> Pre["preprocess_windows<br/>(oper + stock)"]
  Pre -->|"UNSAT sớm"| BM
  Pre --> Enc["SATEncoder::build<br/>(KissatSolver)"]
  Enc -->|"UNSAT sớm"| BM
  Enc --> Reg["Đăng ký active_solvers<br/>(kiểm tra lỗi thời)"]
  Reg --> Solve["KissatSolver::solve()"]
  Solve -->|"SAT / UNSAT"| BM
  BM -->|"NEW UB / NEW LB"| Kill["terminate_obsolete()<br/>→ kissat_terminate()"]
  WD["Watchdog (50ms)"] -->|"time_limit"| Kill
  Solve -->|"SAT + cải thiện UB"| Out["export_schedule_json<br/>(.tmp → rename)"]
```

---

## 2. Đọc dữ liệu & tiền xử lý ([instance.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/instance.hpp))

1. **Chuyển số thực sang số nguyên (`detect_scale`, `to_scaled_int`):**
   - Tách riêng hai hệ số scale `u_scale` (cho utilities) và `r_scale` (cho non-renewable resources & WIP buffers).
   - Nhân dần `10` (tối đa `1,000,000`) cho đến khi mọi giá trị gần nguyên với sai số ≤ `1e-7`.
2. **Lọc ràng buộc không bao giờ bị vi phạm:**
   - `active_tools`: chỉ giữ tool `r` khi `min(số_op_dùng_r, n_mach) > cap[r]`.
   - `active_utilities`: chỉ giữ utility `r` khi tổng mức tiêu thụ lớn nhất có thể trên tất cả các máy `∑_k max_{i ∈ mach_ops[k]} u_{i,k,r} > cap[r]`.
3. **Chuẩn hoá GCD cho ràng buộc Pseudo-Boolean (`gcd_normalize_pb`):**
   - Loại bỏ các hạng tử có trọng số ≤ `0`.
   - Chia tất cả trọng số và vế phải `bound` (phép chia nguyên `bound /= g`) cho ước chung lớn nhất `g` của các trọng số.
4. **Tiền xử lý cửa sổ thời gian (`preprocess_windows`):**
   - Khởi tạo `[ES, LS]` và `[EF, LF]` cho từng operation từ `p_min` và horizon `H` (`init_window`).
   - Lặp điểm bất động giữa:
     - `oper_preprocess`: lan truyền thứ tự tiến (forward) và lùi (backward) trong từng job.
     - `stock_preprocess`: dùng mảng hiệu tính `pmax[t]` (tổng sản xuất sớm nhất có thể đến `t`) và `cmin[t]` (tổng tiêu thụ muộn nhất bắt buộc đến `t`). Nếu `init + pmax[t] - cmin[t] < 0` thì trả `UNSAT` sớm; ngược lại siết `ES` của consumer và `LF` của producer.
   - Dừng khi cửa sổ không đổi hoặc phát hiện khoảng rỗng (`ES > LS` / `EF > LF`).
5. **Tính cận dưới ban đầu (`compute_lb`):**
   - `LB_base = max(max_chain, ceil(sum_chain / n_mach))`.
   - Nếu có tài nguyên không tái tạo và `preprocess_windows(LB_base)` không khả thi, tìm `LB_dep` nhỏ nhất khả thi bằng **exponential search** (bước tăng gấp đôi từ `16`) kết hợp **binary search** trên `preprocess_windows`.
6. **Xuất lịch nguyên tử (`export_schedule_json`):**
   - Ghi ra `<out_path>.tmp` rồi `std::filesystem::rename` sang `<out_path>` để tránh file JSON dở dang khi dừng đột ngột; định dạng `{"rules": {...}, "schedule": {"J{j}.O{o}": [machine, start, end], ...}}` tương thích trực tiếp với [checker.py](file:///home/ap/Research/Multi-resource-constraints-FJSSP/checker.py).

---

## 3. Biến quyết định & các ràng buộc SAT ([sat_encoder.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/sat_encoder.hpp))

### 3.1. Các nhóm biến quyết định

Tất cả literal hằng được biểu diễn bằng `kFalse = 0` và `kTrue = INT_MAX` để rút gọn mệnh đề ngay khi mã hoá (`add_clause`, `add_clause_vec`).

| Biến | Chỉ số | Ý nghĩa |
| :--- | :--- | :--- |
| `m(i, k)` | `(op_id, machine)` | Operation `i` chọn mode chạy trên máy `k`. |
| `x(i, t)` | `(op_id, t ∈ [ES_i, LS_i])` | Order variable: operation `i` bắt đầu tại thời điểm `≤ t`. |
| `s(i, t)` | `(op_id, t ∈ [ES_i, LS_i])` | Edge variable: operation `i` bắt đầu đúng tại thời điểm `t`. |
| `xf(i, t)` | `(op_id, t ∈ [EF_i, LF_i])` | Order variable: operation `i` kết thúc tại thời điểm `≤ t`. |
| `f(i, t)` | `(op_id, t ∈ [EF_i, LF_i])` | Edge variable: operation `i` kết thúc đúng tại thời điểm `t`. |
| `e(i, t)` | `(op_id, t ∈ [ES_i, LF_i))` | Operation `i` đang thực thi tại khe thời gian `t` (`start ≤ t < end`). |
| `a(i, k, t)` | `(op_id, machine, t ∈ [ES_i, LF_i))` | Operation `i` đang chạy trên máy `k` tại khe thời gian `t`. |
| `b(i, k, t)` | `(op_id, machine, t ∈ [EF_i + (pt - p_min), LS_j))` | Operation `i` đã xong trên máy `k` và đang chờ trong buffer máy `k` tại khe `t` (trước khi operation kế tiếp `j` bắt đầu). |
| `busy(k, t)` | `(machine, t ∈ [ema, lma))` | Có ít nhất một operation đang chạy trên máy `k` tại khe `t`. |

Hàm `x_lit(i, t)` / `xf_lit(i, t)` tự động trả `kFalse` khi `t < ES/EF` và `kTrue` khi `t ≥ LS/LF` để không tạo biến thừa ngoài cửa sổ.

### 3.2. Chi tiết encoding của từng họ ràng buộc

| STT | Họ ràng buộc / Hàm | Kỹ thuật SAT Encoding | Chi tiết triển khai & tối ưu |
| :---: | :--- | :--- | :--- |
| 1 | **Ordering** (`encode_ordering`) | **Order Encoding + Edge definition** | Cố định `x(i, LS) = true`, `xf(i, LF) = true`; tính đơn điệu `x(i, t) → x(i, t+1)` và `xf(i, t) → xf(i, t+1)`; liên kết 2 chiều `s(i, t) ↔ (x(i, t) ∧ ¬x(i, t-1))`, `f(i, t) ↔ (xf(i, t) ∧ ¬xf(i, t-1))`. |
| 2 | **Mode Selection** (`encode_mode_selection`) | **EXACTLYONE (Ladder AMO + ALO)** | `encode_exactly_one_ladder`: 1 mệnh đề ALO (`add_clause_vec`) + **Ladder AMO** (`encode_amo_ladder`, tuyến tính `O(n)` biến phụ và `O(n)` mệnh đề; nếu `n = 2` chỉ sinh 1 mệnh đề nhị phân `¬l₀ ∨ ¬l₁`). |
| 3 | **Start–Finish Link** (`encode_start_finish_link`) | **Direct implication clauses (Cách 2)** | Với từng mode `(i, k, pt)`: nếu `ES_i + pt > LF_i` thì cấm `¬m(i, k)`. Ngược lại phủ toàn bộ miền `[min(ES_i, EF_i - pt), max(LS_i, LF_i - pt)]` với 2 mệnh đề `m(i,k) → (x_lit(i, t) ↔ xf_lit(i, t + pt))` (không bị hở biên miền finish). |
| 4 | **Precedence** (`encode_precedence`) | **Order Encoding (1 chiều)** | Với mỗi cung `(i, j)`: tại `t ∈ [max(ES_j, EF_i - 1), min(LS_j, LF_i)]`, thêm `x_lit(j, t) → xf_lit(i, t)`. |
| 5 | **Transitive Closure** (`encode_transitive_closure`) | **Direct binary conflict clauses** | Với mỗi job có `L ≥ 3` và cặp `(a, b)` với `b ≥ a + 2`: dùng mảng tổng tiền tố `p_min` (`gap_s = pref[b] - pref[a]`, `gap_f = pref[b] - pref[a+1]`) để thêm mệnh đề nhị phân `¬s(ia, t) ∨ ¬x(ib, t + gap_s - 1)` và `¬f(ia, t) ∨ ¬x(ib, t + gap_f - 1)`. |
| 6 | **Active State** (`encode_active_state`) | **1-directional implication clauses** | Với `t ∈ [ES_i, LF_i)`: `x_lit(i, t) ∧ ¬xf_lit(i, t) → e(i, t)` và `m(i, k) ∧ e(i, t) → a(i, k, t)`. Chỉ mã hoá 1 chiều để giảm kích thước CNF mà vẫn đủ cho các ràng buộc `≤`. |
| 7 | **Machine No-Overlap** (`encode_machine_no_overlap`) | **Ladder AMO** (`encode_amo_ladder`) | Với từng máy `k` và khe `t ∈ [ema, lma)`: thu thập `{a(i, k, t)}`, nếu có `≥ 2` literal thì áp `encode_amo_ladder` (tuyến tính). |
| 8 | **Family G — Tools Capacity** (`encode_tools`) | **Sequential Counter AtMostK** (`encode_atmost_seqcounter`) | Chỉ chạy trên các tool qua bộ lọc `active_tools`. Tại mỗi khe `t` có `|lits| > cap`: nếu `cap == 0` thì ép `¬lit`; nếu `cap == 1` thì dùng `encode_amo_ladder`; nếu `cap ≥ 2` thì dùng **Sequential Counter** (`O(n·k)` biến và mệnh đề). |
| 9 | **Family H — Utilities Capacity** (`encode_utilities`) | **Memoized BDD cho PB (`≤`)** (`encode_pb_leq_bdd`) | Chỉ chạy trên các utility qua bộ lọc `active_utilities`. Tại mỗi khe `t ∈ [0, H)` có `sum_w > cap`: gom `{(w, a(i, k, t))}`, **chuẩn hoá GCD**, sắp xếp trọng số giảm dần, xây BDD có memoization theo `(idx, rem)` và cắt tỉa bằng tổng hậu tố `suf[i] ≤ rem`. |
| 10 | **Family I — Machine Buffers & Blocking** (`encode_machine_buffers`) | **1-directional Totalizer** (`build_totalizer`) + **Direct binary clauses** | Biến chờ `b(i, k, t)` được mã hoá 2 luật: `m(i,k) ∧ xf_lit(i,t) ∧ ¬x_lit(j,t) → b(i,k,t)` và `x_lit(j,t) → ¬b(i,k,t)`. Với mỗi `(k, t)` có số biến chờ `> y_k`: gom `a(i,k,t) → busy(k,t)`. Nếu `y_k == 0`, dùng mệnh đề nhị phân trực tiếp `¬busy(k,t) ∨ ¬b`. Nếu `y_k ≥ 1`, xây **Totalizer 1 chiều** (`ubound = y_k + 1`) rồi cấm `¬busy(k,t) ∨ ¬out[y_k]`. |
| 11 | **Non-renewable (`≥ 0`) & WIP Buffers (`≤ W_z`)** (`encode_non_renewable_and_wip`) | **Memoized BDD cho PB (`≤`)** (`encode_pb_leq_bdd`) | Kiểm tra khả thi tĩnh trước bằng `check_wip_feasibility()`. Tại mỗi `t ∈ [0, H]`, chuyển cả hai bất đẳng thức về dạng `∑ w·lit ≤ rhs` (dùng `x_lit(first_op, t)` / `¬xf_lit(last_op, t)` cho stock `≥ 0`, và `xf_lit(last_op, t)` / `¬x_lit(first_op, t)` cho WIP `≤ W_z`), chuẩn hoá GCD rồi mã hoá bằng **Memoized BDD**. |

### 3.3. Giải mã nghiệm (`decode`)

Khi Kissat trả về `10` (`SAT`), `decode()` quét từng operation `i`:
- Chọn máy `k` đầu tiên có `solver_.val(m(i, k)) > 0`.
- Chọn `t ∈ [ES_i, LS_i]` nhỏ nhất có `solver_.val(x(i, t)) > 0` làm `start`, rồi tính `end = start + pt`.
- Trả về `{Cmax, schedule}`.

---

## 4. Đa luồng, chia bound & ngắt sớm Kissat ([bound_manager.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/bound_manager.hpp), [main.cpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/main.cpp))

### 4.1. Chiến lược chia bound (`SplitMode`)

Khoảng tìm kiếm còn mở là `[lo, ub - 1]` (chứng minh tối ưu khi `lo ≥ ub`):

| `--mode` | Cách chọn horizon `H` tiếp theo |
| :--- | :--- |
| `equidistant` | Nếu chưa có worker nào chạy thì chọn trung điểm `[lo, ub - 1]`; sau đó chọn trung điểm của khoảng mở (không chứa `in_flight`) dài nhất. |
| `bisect` | Luôn chọn trung điểm của khoảng mở dài nhất trong `[lo, ub - 1]`. |
| `upper` | Luôn ưu tiên miền trên cùng: chọn trung điểm của đoạn mở sát `ub - 1` nhất; nếu đoạn trên cùng đã bận thì lùi dần xuống các đoạn mở phía dưới. |
| `linear` | Cấp tuần tự `ub - 1, ub - 2, ...` chưa nằm trong `in_flight`. |
| `hybrid` | Dùng `equidistant` khi `(ub - lo) / lo > gap_threshold` (mặc định `10%`), sau đó chuyển sang `linear`. |

### 4.2. Logging sự kiện

`BoundManager` xuất log thread-safe cho cả 4 loại sự kiện:
- **`ASSIGN`**: mỗi khi cấp horizon `H` cho worker, in kèm `mode` đang kích hoạt và tập `in_flight` hiện tại.
- **`SAT`**: in `decoded=<Cmax>` và gắn nhãn `[NEW UB]` nếu cải thiện được `ub`.
- **`UNSAT`**: gắn nhãn `[NEW LB]` nếu nâng được `lo`.
- **`ABORT`**: khi horizon bị dừng sớm do lỗi thời hoặc hết `time_limit`.

### 4.3. Sửa lỗi ngắt sớm bất đồng bộ cho Kissat 4.0.5

- **Vấn đề phát hiện:** Trong mã nguồn **Kissat 4.0.5**, `kissat_set_terminate()` ([internal.c](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/kissat/src/internal.c#L489-L494)) chỉ lưu con trỏ callback vào `solver->termination.terminate`, **nhưng không có bất kỳ nơi nào gọi callback đó**. Macro `TERMINATED(...)` ([terminate.h](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/kissat/src/terminate.h#L12-L40)) chỉ kiểm tra cờ `volatile bool solver->termination.flagged`.
- **Giải pháp đã triển khai:**
  - `KissatSolver::terminate()` gọi trực tiếp `kissat_terminate(solver_)` để bật `solver->termination.flagged`.
  - [main.cpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/main.cpp#L129-L241) duy trì danh sách `active_solvers` (`{horizon, KissatSolver*}`) bảo vệ bằng `std::mutex`:
    - Kiểm tra `should_abort_horizon(H)` trước khi đăng ký và vào `solve()`.
    - Gỡ đăng ký ngay sau khi `solve()` trả về để đảm bảo không bao giờ gọi `terminate()` vào solver đã huỷ (không use-after-free).
    - Gọi `terminate_obsolete()` ngay khi có `[NEW UB]`, `[NEW LB]`, hoặc khi **watchdog thread** (chu kỳ `50ms`, đánh thức tức thì bằng `std::condition_variable` khi worker kết thúc) phát hiện vượt `time_limit`.

---

## 5. Biên dịch & chạy thực nghiệm

### Biên dịch `rcfjssp_mt` (với Kissat 4.0.5)

```bash
g++ -std=c++17 -O3 -pthread -Wall -Wextra \
  -I multi_process -I multi_process/kissat/src \
  multi_process/main.cpp multi_process/kissat/build/libkissat.a -lm \
  -o multi_process/rcfjssp_mt
```

### Script chạy benchmark ([run_experiments.py](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/run_experiments.py))

```bash
# Chạy mặc định: 10 instance, mode=upper, 4 threads, 1800s, tuần tự, UB từ greedy2.py
python3 multi_process/run_experiments.py

# Chạy tiếp nếu bị dừng giữa chừng
python3 multi_process/run_experiments.py --resume

# SAT-LNS: 3 luồng cải thiện lịch, 1 luồng chứng minh cận dưới (mục 8)
python3 multi_process/run_experiments.py --threads 4 --lns-threads 3

# Tuỳ chỉnh chế độ, số luồng, số instance chạy đồng thời
python3 multi_process/run_experiments.py --mode bisect --threads 4 --time-limit 600 --jobs 2 --instances lcbrtu_0 lcbrtu_1
```

Các tính năng tự động của script:
- Lấy `--ub` từ [greedy2.py](file:///home/ap/Research/Multi-resource-constraints-FJSSP/greedy2.py) (có thể tắt bằng `--no-greedy-ub`).
- Lưu log đầy đủ `lcbrtu_i.log` (kèm các dòng `ASSIGN`) và in trực tiếp ra terminal khi `--jobs 1`.
- Xuất lịch JSON tốt nhất `lcbrtu_i.json` và tự động kiểm chứng bằng [checker.py](file:///home/ap/Research/Multi-resource-constraints-FJSSP/checker.py) (tắt bằng `--no-checker`).
- Cập nhật `summary.csv` và `summary.md` sau mỗi instance (đối chiếu với `Paper LB`, `CP UB`, `ALNS-CP UB` trong [result.md](file:///home/ap/Research/Multi-resource-constraints-FJSSP/result.md)).

---

## 6. Kết quả kiểm tra nhanh đã ghi nhận

Trên `Experiment/lcbrtu_9.fjs` (`10 jobs, 98 ops, 5 machines, 3 tools, 2 utils, 2 wip, 8 resources`), `4` luồng, `mode=upper`, `--ub 423`, `Init LB = 284`:

| Cấu hình | Time limit | Thời gian dừng thực tế | Kết quả cuối (`[LB, UB]`) | Gap | Checker |
| :--- | ---: | ---: | :---: | ---: | :---: |
| CaDiCaL `3.1.1` | `3s` | `3.53s` | `[284, 318]` | `11.97%` | — |
| Kissat `4.0.5` (chưa sửa interrupt) | `5s` | `6.96s` | `[301, 309]` | `2.66%` | `ACCEPTED` |
| Kissat `4.0.5` (đã sửa `kissat_terminate`) | `5s` | `5.02s` | `[301, 310]` | `2.99%` | `ACCEPTED` |

*(Tham chiếu [result.md](file:///home/ap/Research/Multi-resource-constraints-FJSSP/result.md): IBM CP Optimizer sau `1800s` đạt `[294, 305]`, Gap `3.74%`.)*

---

## 7. Ghi chú & hướng cải tiến tiếp theo

- **`enc.build()` chưa kiểm tra dừng sớm:** Đối với các horizon rất lớn, nếu một worker khác đã cải thiện `UB` trong lúc `enc.build()` đang xây mệnh đề thì worker hiện tại vẫn hoàn tất `build()` rồi mới kiểm tra `should_abort_horizon(H)` và `ABORT`. Có thể thêm kiểm tra cờ dừng bên trong các vòng lặp `encode_*` lớn nếu chạy không có `--ub` chặt.
- **Lớp `BoundTerminator` trong `bound_manager.hpp`:** hiện vẫn còn giữ lại (không còn được `main.cpp` gọi sau khi chuyển sang `kissat_terminate()`), có thể giữ nếu dự định hỗ trợ lại CaDiCaL bằng cờ biên dịch hoặc xoá để gọn mã.

---

## 8. SAT-LNS ([lns.hpp](lns.hpp))

SAT thuần hỏi "có lịch nào Cmax ≤ H không?" trên toàn bài toán, và mỗi lần đổi H là giải lại từ đầu. SAT-LNS hỏi câu đó **trong một vùng quanh lịch tốt nhất đang có**. Vùng nhỏ làm công thức nhỏ đi nhiều lần, nên mỗi câu hỏi chỉ mất vài giây.

### 8.1. Một bài toán con

1. Lấy lịch hiện tại S (Cmax = UB) và chọn H < UB.
2. Tính cửa sổ `[ES, LS]` của horizon H bằng `preprocess_windows` như SAT thuần.
3. Giao với vùng: operation i chỉ được bắt đầu trong `[S_i − left_i, S_i + right_i]` (`restrict_windows`), rồi lan truyền lại tới điểm bất động.
4. Mã hoá và giải bằng `SATEncoder` + Kissat như cũ. Máy và thứ tự vẫn tự do.

**Ý nghĩa của câu trả lời:**

- `SAT` cho một lịch khả thi, tức là cận trên mới đúng với toàn bài toán.
- `UNSAT` chỉ đúng *trong vùng*. Nó **không** được dùng để nâng cận dưới, trừ khi vùng không cắt bớt gì so với cửa sổ đầy đủ của H.

### 8.2. Chọn vùng (`LnsSearch`)

| Kiểu | Phần được xếp lại tự do | Phần còn lại |
| :--- | :--- | :--- |
| `all` | Không có | Mọi operation dời tối đa ±delta (khoảng một lần thời gian gia công trung bình) |
| `jobs` | Vài job chọn ngẫu nhiên (ban đầu 1–4 job) | Dời tối đa 0,6 lần delta gốc |
| `span` | Các operation trong một đoạn thời gian ngẫu nhiên (ban đầu 8–30% Cmax), chỉ trong đoạn đó | Dời tối đa 0,6 lần delta gốc |

`all` hạ Cmax nhanh nhất. `jobs` và `span` đổi được cấu trúc của lịch, nên thoát được chỗ mà `all` đã kẹt. Một nửa số lần thử dùng `all`; khi `all` đã thất bại với mức giảm 1 thì chỉ dùng hai kiểu kia cho tới khi có lịch mới.

Mỗi luồng tự học hai đại lượng cho từng kiểu:

- **Mức giảm đòi hỏi** (UB − H): thành công thì gấp đôi, thất bại thì chia đôi.
- **Độ rộng vùng:** vùng rỗng thì nới, hết giờ hoặc giải chậm thì thu lại.

Bước lớn hơn 1 chỉ được nửa giới hạn thời gian, vì nếu làm được thì thường ra ngay.

### 8.3. Phối hợp luồng

- `--lns-threads L`: L luồng cuối chạy LNS, các luồng còn lại giải horizon đầy đủ như SAT thuần, nhờ vậy vẫn **chứng minh được tối ưu**. Mặc định `0` = SAT thuần, không đổi so với trước.
- Khi một luồng tìm được lịch tốt hơn, mọi luồng LNS chuyển sang lịch đó.
- `--init-schedule FILE.json`: xuất phát từ một lịch có sẵn (định dạng của `checker.py`). Chương trình kiểm tính khả thi trước khi dùng. Không có tuỳ chọn này thì các luồng LNS giải như SAT thuần cho tới khi có lịch đầu tiên.
- `--lns-time SEC`: giới hạn mỗi bài toán con (mặc định 10 giây). `--seed S`: seed cho Kissat và cho việc chọn vùng.
- Trong log, dòng `LNS-SAT` là lịch mới do LNS tìm được; dòng `[LNS]` cuối log tổng kết số lần thử theo từng kiểu vùng.

`run_experiments.py --lns-threads L` tự lấy lịch của `greedy2.py` làm lịch xuất phát, dùng `--mode hybrid` cho các luồng chứng minh, và ghi vào thư mục log riêng (hậu tố `_lnsL`).

### 8.4. Kết quả

**Bốn instance khó.** 4 luồng (3 LNS + 1 chứng minh), 1800 giây, một lượt mỗi instance, log ở `logs/hybrid_4t_1800s_lns3`. Mọi lịch được `checker.py` chấp nhận. Cột SAT thuần lấy từ `logs/upper_4t_1800s` (cùng số luồng và thời gian, khác máy). Cột ALNS-CP là kết quả tốt nhất của 10 lượt, mỗi lượt tối đa 1000 giây, theo bài báo; lượt chạy ALNS-CP cùng điều kiện 1800 giây còn chờ (mục 7 của [IMPROVEMENTS.md](IMPROVEMENTS.md)).

| Instance | SAT-LNS | SAT thuần | ALNS-CP trong paper | LB | SAT-LNS đạt mức cuối của SAT thuần sau | Lần cải thiện cuối |
| :--- | ---: | ---: | ---: | ---: | :--- | ---: |
| `lcbrtu_0` | **335** | 341 | 345 | 321 | 131 giây (SAT thuần: 1255 giây) | 623 giây |
| `lcbrtu_3` | **381** | 393 | 405 | 296 | 94 giây (SAT thuần: 1695 giây) | 287 giây |
| `lcbrtu_5` | 351 | **350** | 356 | 276 | không đạt | 545 giây |
| `lcbrtu_8` | **364** | 387 | 390 | 256 | 160 giây (SAT thuần: 1694 giây) | 601 giây |

Điểm yếu còn lại là kẹt khi chạy dài, xem mục 1 của [IMPROVEMENTS.md](IMPROVEMENTS.md).

**Sáu instance đã biết tối ưu.** Thời gian tới khi chứng minh xong, cùng máy, 4 luồng, một lượt mỗi ô:

| Instance | `1` | `2` | `4` | `6` | `7` | `9` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| SAT thuần (giây) | 8,2 | 26,9 | 60,8 | 9,1 | 114,6 | 7,0 |
| SAT-LNS (giây) | 6,1 | 20,4 | 38,1 | 9,3 | 153,4 | 5,6 |

`lcbrtu_7` chậm hơn vì chỉ còn một luồng làm phần chứng minh.
