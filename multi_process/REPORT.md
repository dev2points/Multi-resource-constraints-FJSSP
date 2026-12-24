# Báo cáo kỹ thuật triển khai `multi_process` (RCFJSSP SAT đa luồng)

Tài liệu này tổng hợp toàn bộ kiến trúc, tiền xử lý, biến quyết định, kỹ thuật mã hoá SAT cho từng họ ràng buộc, cơ chế song song hoá, tích hợp **Kissat 4.0.5**, và công cụ chạy thực nghiệm đã triển khai trong thư mục `multi_process/`.

---

## 1. Tổng quan cấu trúc mã nguồn

| Tệp | Vai trò |
| :--- | :--- |
| [instance.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/instance.hpp) | Parser `.fjs`, scale số thực → nguyên, lọc `tools`/`utilities`, chuẩn hoá GCD, tiền xử lý cửa sổ thời gian & tồn kho, tính `LB`, xuất JSON lịch nguyên tử. |
| [sat_encoder.hpp](file:///home/ap/Research/Multi-resource-constraints-FJSSP/multi_process/sat_encoder.hpp) | Toàn bộ bộ mã hoá SAT (order encoding, biến phụ gộp theo job, mệnh đề phủ, PBLib cho ràng buộc đếm và PB) và hàm giải mã nghiệm `decode()` (mục 3). |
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

## 3. Biến quyết định & các ràng buộc SAT ([sat_encoder.hpp](sat_encoder.hpp))

### 3.1. Biến

Literal hằng là `kFalse = 0` và `kTrue = INT_MAX`, được rút gọn ngay khi thêm mệnh đề. `x_lit(i, t)` và `xf_lit(i, t)` trả hằng khi t nằm ngoài cửa sổ, nên không có biến thừa.

| Biến | Ý nghĩa |
| :--- | :--- |
| `m(i, k)` | Operation i chạy trên máy k. Mode không xếp vừa cửa sổ bị loại; nếu chỉ còn một mode thì `m` là hằng đúng. |
| `x(i, t)` | Operation i bắt đầu không muộn hơn t. |
| `xf(j, t)` | Job j xong không muộn hơn t (chỉ cho operation cuối của job). |
| `A(j, k, t)` | Biến phụ: job j đang gia công trên máy k tại khe t. |
| `O(j, k, t)` | Biến phụ: job j *chiếm* máy k tại t, tức là đang gia công hoặc đã xong mà operation kế tiếp chưa bắt đầu. |
| `T(j, r, t)` | Biến phụ: job j đang dùng tool r tại t. |

Biến phụ gộp theo job, vì mỗi lúc một job ở nhiều nhất một chỗ. Chúng chỉ được suy ra một chiều (điều kiện → biến), đủ cho các ràng buộc dạng "nhiều nhất", và chỉ được tạo ở những thời điểm mà ràng buộc có thể bị vi phạm.

### 3.2. Ràng buộc

| Họ ràng buộc | Mã hoá |
| :--- | :--- |
| Thứ tự của `x`, `xf` | `x(i, t) → x(i, t+1)`, tương tự cho `xf` |
| Chọn mode | Đúng một `m(i, k)` |
| Hai operation liền kề i → j | `x(j, t + p_min) → x(i, t)`; với mode có `p > p_min` thêm `m(i,k) ∧ x(j, t + p) → x(i, t)` |
| Xong job | `xf(t + p_min) → x(t)` và `m(i,k) → (xf(t + p) ↔ x(t))` với operation cuối |
| Không chồng lấn | `m(i,k) ∧ x(i,t) ∧ ¬x(i, t−p) → A(j,k,t)`, tại mỗi (k, t) nhiều nhất một `A` |
| Buffer của máy | `m(i,k) ∧ x(i,t) ∧ ¬x(succ(i), t) → O(j,k,t)`, `A → O`, và `Σ_j O(j,k,t) ≤ y_k + 1`. Khi `y_k = 0`, riêng `O` đã bao hàm không chồng lấn |
| Tools (qua `active_tools`) | `x(i,t) ∧ ¬x(i, t−p) → T(j,r,t)`, `Σ_j T(j,r,t) ≤ cap` |
| Utilities (qua `active_utilities`) | Một biến cho mỗi (operation, mode, t), tổng có trọng số ≤ cap |
| Tồn kho ≥ 0 và WIP ≤ `W_z` | Tổng có trọng số trên `x(operation đầu)` và `xf(operation cuối)` tại mỗi t |

**Vì sao ràng buộc buffer không cần điều kiện "máy bận".** Luật gốc là: khi máy bận, số operation đang chờ ≤ `y_k`. Khi máy bận, số job chiếm máy là 1 + số đang chờ. Khi máy rảnh, mọi job đang chờ đều đã có mặt ở khe bận gần nhất trước đó, gồm job vừa xong và nhiều nhất `y_k` job chờ. Vậy cận `y_k + 1` đúng tại mọi t.

**Tổng có trọng số.** Sau khi rút gọn hằng và chuẩn hoá GCD, nếu có không quá 20 literal và không quá 400 tập phủ tối thiểu thì mỗi tập (tập tối thiểu có tổng vượt cận) cho một mệnh đề cấm, không cần biến phụ. Ngược lại dùng PBLib (`PB_ENCODER::BEST`). Các ràng buộc đếm dùng mệnh đề trực tiếp khi đủ nhỏ, còn lại dùng PBLib (`AMO_ENCODER::BEST`, `AMK_ENCODER::BEST`).

### 3.3. Giải mã nghiệm (`decode`)

Khi Kissat trả về `10` (`SAT`), với mỗi operation: `start` là t nhỏ nhất có `x(i, t)` đúng, máy là k có `m(i, k)` đúng, và `end = start + p`. Trả về `{Cmax, schedule}`.

### 3.4. So với mã hoá trước đây

Bản trước dùng thêm các biến `s`, `f`, `e`, `a`, `b`, `busy` cho từng operation và bao đóng bắc cầu. Hai bản được đo trên cùng máy (WSL Ubuntu 24.04, 12 luồng CPU), trong cùng điều kiện tải.

- **Kích thước** (6 instance, H = 345): số biến giảm 3,8–6,0 lần, số mệnh đề giảm 2,7–4,1 lần.
- **Một lần giải, 1 luồng** (6 instance đã biết tối ưu, 3 seed, tối đa 75 giây; trung bình nhân trên các cặp mà cả hai bản đều xong): UNSAT tại H\* − 1 nhanh 6,6 lần (15 cặp), SAT tại H\* nhanh 6,8 lần (17 cặp). Bốn cặp còn lại, đều ở `lcbrtu_7`, bản cũ hết giờ còn bản mới giải xong.
- **Bài toán con SAT-LNS** (±12 quanh lịch trong `logs/hybrid_4t_1800s_lns3`, H = Cmax − 1, 2 seed): nhanh 2,5 lần. Với ±18 và 60 giây, bản cũ không xong lần nào trong 8 lần, bản mới xong 4 lần.

**Thời gian chứng minh tối ưu** (giây; 4 luồng, `--mode upper`, một lượt mỗi ô):

| Instance | `1` | `2` | `4` | `6` | `7` | `9` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Trước | 9,5 | 33,6 | 77,1 | 10,6 | 131,9 | 8,2 |
| Hiện tại | 2,1 | 9,8 | 16,1 | 2,4 | 62,4 | 2,1 |

**Cmax của SAT-LNS sau 60 giây** (4 luồng, 3 LNS, từ greedy; seed 1 / seed 2):

| Instance | `lcbrtu_0` | `lcbrtu_3` | `lcbrtu_5` | `lcbrtu_8` |
| :--- | ---: | ---: | ---: | ---: |
| Trước | 345 / 351 | 423 / 425 | 380 / 382 | 408 / 393 |
| Hiện tại | 340 / 337 | 385 / 386 | 347 / 345 | 380 / 389 |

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

### Biên dịch `rcfjssp_mt` (với Kissat 4.0.5 và PBLib, trên Linux hoặc WSL)

```bash
# Thư viện (chỉ cần một lần; hai thư mục này được .gitignore bỏ qua)
git clone --depth 1 --branch rel-4.0.5 https://github.com/arminbiere/kissat.git multi_process/kissat
(cd multi_process/kissat && ./configure && make)
git clone --depth 1 https://github.com/master-keying/pblib.git multi_process/pblib
(cd multi_process/pblib && mkdir -p build && \
  for f in pblib/*.cpp pblib/encoder/*.cpp; do \
    g++ -std=c++11 -O3 -DNDEBUG -w -I. -c "$f" -o "build/$(basename "$f" .cpp).o"; done && \
  ar rcs build/libpb.a build/*.o)

g++ -std=c++17 -O3 -pthread -Wall -Wextra \
  -I multi_process -I multi_process/kissat/src \
  -isystem multi_process/pblib -isystem multi_process/pblib/pblib \
  multi_process/main.cpp multi_process/kissat/build/libkissat.a \
  multi_process/pblib/build/libpb.a -lm \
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

**Bốn instance khó.** 4 luồng (3 LNS + 1 chứng minh), 1800 giây, một lượt mỗi instance, mã hoá ở mục 3, log ở `logs/hybrid_4t_1800s_lns3_newenc`. Mọi lịch được `checker.py` chấp nhận. Cột SAT thuần lấy từ `logs/upper_4t_1800s` (mã hoá trước đây, cùng số luồng và thời gian, khác máy). Cột ALNS-CP trong paper là kết quả tốt nhất của 10 lượt, mỗi lượt tối đa 1000 giây, theo bài báo. Kết quả ALNS-CP tự chạy cùng điều kiện 1800 giây ở bảng kế tiếp.

| Instance | SAT-LNS | SAT thuần | ALNS-CP trong paper | LB | Gap | SAT-LNS đạt mức cuối của SAT thuần sau | Lần cải thiện cuối |
| :--- | ---: | ---: | ---: | ---: | ---: | :--- | ---: |
| `lcbrtu_0` | **335** | 341 | 345 | 321 | 4,4% | 33 giây (SAT thuần: 1255 giây) | 1778 giây |
| `lcbrtu_3` | **372** | 393 | 405 | 336 | 10,7% | 100 giây (SAT thuần: 1695 giây) | 502 giây |
| `lcbrtu_5` | **337** | 350 | 356 | 316 | 6,6% | 16 giây | 197 giây |
| `lcbrtu_8` | **363** | 387 | 390 | 256 | 41,8% | 22 giây (SAT thuần: 1694 giây) | 1079 giây |

**So với ALNS-CP cùng điều kiện.** `alns_cp/alns_cp.py` với CP Optimizer, 4 workers, 1800 giây, một lượt mỗi instance (seed 42), `G = 1000000` để thuật toán không dừng sớm; log ở `alns_cp/logs/paper_4w_1r_1800s`. Cùng máy với SAT-LNS, nhưng SAT-LNS chạy trong WSL còn ALNS-CP chạy trực tiếp trên Windows. Mọi lịch được `checker.py` chấp nhận.

| Instance | SAT-LNS | ALNS-CP | Chênh lệch | LB của SAT-LNS / ALNS-CP | ALNS-CP đạt Cmax cuối sau | SAT-LNS đạt mức đó sau |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `lcbrtu_0` | **335** | 343 | 8 | 321 / 293 | 633 giây | 14 giây |
| `lcbrtu_3` | **372** | 379 | 7 | 336 / 297 | 1782 giây | 151 giây |
| `lcbrtu_5` | **337** | 349 | 12 | 316 / 276 | 135 giây | 16 giây |
| `lcbrtu_8` | **363** | 379 | 16 | 256 / 256 | 670 giây | 34 giây |
| Trung bình | **351,75** | 362,5 | 10,75 | | | |

- SAT-LNS tốt hơn ở cả bốn instance, Cmax trung bình thấp hơn khoảng 3%.
- Mỗi bên mới chạy một lượt, nên chênh lệch 7–8 đơn vị ở `lcbrtu_0` và `lcbrtu_3` có thể một phần do ngẫu nhiên. Ở `lcbrtu_3`, ALNS-CP vẫn còn cải thiện ngay trước khi hết giờ.
- Lượt ALNS-CP này cũng tốt hơn số trong paper ở cả bốn instance (343/379/349/379 so với 345/405/356/390), nhưng khác máy và khác cách chạy.

**So với mã hoá trước đây** (cùng tuỳ chọn, log ở `logs/hybrid_4t_1800s_lns3`; một lượt mỗi bên và khác máy, nên chênh lệch vài đơn vị Cmax có thể do ngẫu nhiên):

| Instance | Cmax trước → nay | LB trước → nay | Thời điểm đạt Cmax cuối của lượt trước (giây), trước → nay |
| :--- | ---: | ---: | ---: |
| `lcbrtu_0` | 335 → 335 | 321 → 321 | 623 → 1778 |
| `lcbrtu_3` | 381 → 372 | 296 → 336 | 287 → 144 |
| `lcbrtu_5` | 351 → 337 | 276 → 316 | 545 → 14 |
| `lcbrtu_8` | 364 → 363 | 256 → 256 | 601 → 1042 |
| Trung bình | 357,75 → 351,75 | | |

- Cận dưới của `lcbrtu_3` và `5` do luồng chứng minh nâng: UNSAT tại H = 335 sau 252 giây và tại H = 315 sau 479 giây. Ở lượt trước, H = 315 của `lcbrtu_5` chạy 1346 giây chưa xong. Hai cận này dựa vào câu trả lời UNSAT của Kissat, không kèm chứng chỉ được kiểm độc lập.
- Ở `lcbrtu_8`, luồng chứng minh dành gần hết 1800 giây cho riêng H = 336 mà không xong, nên cận dưới không đổi.
- Ở `lcbrtu_0` và `8`, giai đoạn đầu nhanh hơn nhưng sau đó vẫn kẹt lâu, và tới mức cuối của lượt trước muộn hơn.

Điểm yếu còn lại là kẹt khi chạy dài. Đã thử hai cách thoát kẹt nhưng không có lợi, xem mục 1 của [IMPROVEMENTS.md](IMPROVEMENTS.md).

**Sáu instance đã biết tối ưu.** Thời gian tới khi chứng minh xong, cùng máy, 4 luồng, một lượt mỗi ô, đo **với mã hoá trước đây**:

| Instance | `1` | `2` | `4` | `6` | `7` | `9` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| SAT thuần (giây) | 8,2 | 26,9 | 60,8 | 9,1 | 114,6 | 7,0 |
| SAT-LNS (giây) | 6,1 | 20,4 | 38,1 | 9,3 | 153,4 | 5,6 |

`lcbrtu_7` chậm hơn vì chỉ còn một luồng làm phần chứng minh.
