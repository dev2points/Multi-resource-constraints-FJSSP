# Các cải tiến còn lại cho `multi_process`

SAT-LNS đã có trong mã (`lns.hpp`, tuỳ chọn `--lns-threads`, xem mục 8 của `REPORT.md`). Tài liệu này ghi lại những việc **chưa làm**, đủ chi tiết để làm sau mà không phải phân tích lại.

**Cách đọc số đo.** Các con số lấy từ bản thử viết ngoài repo, chạy trên máy 4 nhân, so với log của bản SAT thuần trong `logs/upper_4t_1800s`. Phần lớn chỉ đo 1–3 seed. "Instance khó" là `lcbrtu_0`, `3`, `5`, `8`; sáu instance còn lại đã chứng minh được tối ưu.

| Hạng | Việc | Tác dụng đo được | Công sức (ước lượng) |
| :---: | :--- | :--- | :--- |
| 1 | [Thoát kẹt khi SAT-LNS chạy dài](#1-thoát-kẹt-khi-sat-lns-chạy-dài) | Chưa đo. Bằng chứng: cả bốn instance khó ngừng cải thiện sau 5–10 phút của lượt 30 phút | ~50 dòng `lns.hpp`, cần thử nghiệm |
| 2 | [Viết lại mã hoá](#2-viết-lại-mã-hoá) | Nhanh 5–6 lần khi chạy 1 luồng; bài toán con của SAT-LNS nhanh 2,5 lần | ~200 dòng `sat_encoder.hpp` |
| 3 | [Cận dưới bằng LP năng lượng](#3-cận-dưới-bằng-lp-năng-lượng) | `lcbrtu_8`: 256 → 320; `lcbrtu_3`: 296 → 311; `lcbrtu_5`: 276 → 290 | ~70 dòng Python |
| 4 | [Cấu hình `unsat` cho luồng chứng minh](#4-cấu-hình-unsat-cho-luồng-chứng-minh) | Nhanh khoảng 1,3 lần | Vài dòng |

Bước "giải thô để lấy lịch xuất phát" từng được xếp hạng 3 nay **không còn cần**: SAT-LNS xuất phát từ greedy đã đạt cùng mức trong cùng thời gian (xem [mục 6](#6-đã-thử-không-đáng-làm)).

Ngoài ra còn [các lỗi nên sửa](#5-lỗi-nên-sửa), [các hướng đã thử và nên bỏ](#6-đã-thử-không-đáng-làm) và [lượt chạy ALNS-CP đang chờ](#7-đang-chờ-chạy-trên-máy-có-cp-optimizer).

---

## 1. Thoát kẹt khi SAT-LNS chạy dài

**Vì sao.** Mọi luồng LNS luôn bám lịch tốt nhất và chỉ nhận lịch tốt hơn hẳn. Khi mọi vùng giải được trong `--lns-time` quanh lịch đó đều rỗng, tìm kiếm đứng yên. Log `logs/hybrid_4t_1800s_lns3` cho thấy:

| Instance | Lần cải thiện cuối (giây) | Cmax của lượt 1800 giây | Cmax tốt nhất từng tìm được khi thử nghiệm |
| :--- | ---: | ---: | ---: |
| `lcbrtu_0` | 623 | 335 | 335 |
| `lcbrtu_3` | 287 | 381 | 378 |
| `lcbrtu_5` | 545 | 351 | 345 |
| `lcbrtu_8` | 601 | 364 | 364 |

Khoảng hai phần ba thời gian không đem lại gì. Ở `lcbrtu_5`, kết quả còn kém SAT thuần 1 đơn vị (351 so với 350). Cột cuối, lấy từ các lượt thử nối tiếp với điểm xuất phát khác, cho thấy vẫn có lịch tốt hơn.

**Hướng nên thử trước.** Khi một luồng không cải thiện sau một khoảng (ví dụ 60–120 giây):

1. *Đá:* tìm một lịch khác trong vùng rất rộng (5–6 job tự do) với H = Cmax + 2–3%, rồi đi xuống lại từ đó. Luồng này tạm không bám lịch tốt nhất.
2. *Chạy lại từ đầu* từ `greedy2.py` với seed khác. Một lượt đi xuống tới mức kẹt mất 5–10 phút với 3 luồng.

Để một luồng theo lịch xấu hơn UB, `should_abort_horizon` phải bỏ qua điều kiện `H ≥ UB` cho bài toán con của luồng đó.

**Đã thử và không ăn thua:** đi ngang (nhận lịch khác có cùng Cmax, xếp lại tự do vài job) trong 9 phút, 1 luồng, ở `lcbrtu_5` và `8`.

---

## 2. Viết lại mã hoá

**Vì sao.** Công thức hiện tại to gấp 3 lần mức cần thiết: ở một instance điển hình, 79,7 nghìn biến và 254 nghìn mệnh đề giảm còn 22,4 nghìn biến và 78 nghìn mệnh đề.

**Đo được.**

- Cùng H, 1 luồng, 36 cặp đo (6 instance dễ × {H\*, H\*−1} × 3 seed): UNSAT nhanh 5,4 lần, SAT nhanh 6,0 lần.
- Thời gian chứng minh tối ưu với 4 luồng: `lcbrtu_1` 7,1 → 1,7 giây; `2` 24,6 → 5,3; `4` 59,5 → 11,8; `6` 8,6 → 2,0; `7` 96,1 → 45,5; `9` 6,8 → 1,8.
- Bài toán con của SAT-LNS (±25): nhanh 2,5 lần.

**Biến cần giữ.** `m(i,k)`; `x(i,t)` = "operation i bắt đầu không muộn hơn t"; và `xf(j,t)` = "job j xong không muộn hơn t", chỉ cho operation cuối của mỗi job. Bỏ `s`, `f`, `e`, `b`, `busy` và bao đóng bắc cầu.

**Bốn bước, theo thứ tự** (tốc độ cộng dồn so với bản hiện tại):

1. **Nối trực tiếp hai operation liền kề i → j (1,9 lần).**
   - `x(j, t + p_min) → x(i, t)` với mọi t.
   - `m(i,k) ∧ x(j, t + p) → x(i, t)` với mỗi mode có `p > p_min`.
   - Operation cuối: `xf(t + p_min) → x(t)` và `m(i,k) → (xf(t + p) ↔ x(t))`.
   - *Bẫy:* chỉ bỏ bao đóng bắc cầu mà không thêm vế `p_min` thì **chậm đi** (0,82 lần).
2. **Đếm job chiếm máy thay cho `busy` + `b` (2,7 lần).** Một operation *chiếm* máy k từ lúc bắt đầu tới lúc operation kế tiếp của job bắt đầu. Khi đó ràng buộc buffer trở thành, tại mọi t và **không cần điều kiện máy bận**:

   `Σ_i chiếm(i,k,t) ≤ y_k + 1`

   Hai dạng tương đương: khi máy bận, vế trái là 1 + số đang chờ. Khi máy rảnh, xét khe bận gần nhất trước đó: operation vừa xong cộng với số chờ lúc ấy (≤ y_k) cho đúng cận y_k + 1.
3. **Gộp literal theo job (5,6 lần).** Mỗi lúc một job chiếm nhiều nhất một chỗ, nên chỉ cần một biến cho mỗi (job, máy, t):
   - `m(i,k) ∧ x(i,t) ∧ ¬x(i, t−p) → A(j,k,t)`, và tối đa một job có `A` trên máy k tại t.
   - `m(i,k) ∧ x(i,t) ∧ ¬x(succ(i), t) → O(j,k,t)` (operation cuối dùng `¬x(i, t−p)`), `A → O`, và `Σ_j O(j,k,t) ≤ y_k + 1`.
   - Khi `y_k = 0` chỉ cần `O`: nó đã bao hàm không chồng lấn.
   - Tools: gộp theo job tương tự, chỉ với các tool qua `active_tools`.
4. **Mệnh đề phủ cho tồn kho và WIP (6,1 lần).** Với mỗi kho WIP, liệt kê các tập job tối thiểu làm tồn kho âm: C đã bắt đầu tiêu thụ, U chưa sản xuất xong. Mỗi tập cho một mệnh đề tại mỗi t, không cần biến phụ:

   `⋁_{c∈C} ¬x(đầu(c), t) ∨ ⋁_{u∈U} xf(u, t)`

   Vượt trần `W_z` làm tương tự với P đã sản xuất xong, N chưa tiêu thụ: `⋁_{p∈P} ¬xf(p, t) ∨ ⋁_{n∈N} x(đầu(n), t)`. Liệt kê tốn 2^N nên khi N (số job liên quan tới kho) lớn hơn khoảng 20 thì giữ PBLib như hiện nay.

**Phải nhớ.**

- Bản thử **chưa mã hoá utilities** vì không instance nào trong `Experiment/` chạm tới. Bản chính thức phải giữ `encode_utilities`, và chỉ sinh `a(i,k,t)` khi `active_utilities` khác rỗng.
- Mọi lời gọi PBLib, kể cả hàm dựng, phải giữ `pblib_mutex()`.
- Kiểm chứng bằng instance ngẫu nhiên nhỏ: so mã hoá cũ và mới tại H\*−1, H\*, H\*+1, rồi so trong vùng ±0..2 quanh một lịch *vi phạm* ràng buộc. Cách thứ hai cần thiết vì trần WIP gần như không bao giờ quyết định giá trị tối ưu của instance ngẫu nhiên.

---

## 3. Cận dưới bằng LP năng lượng

**Vì sao.** `compute_lb` chia tổng thời gian cho *tất cả* các máy (`instance.hpp`, `avg_lb`), kể cả máy không operation nào dùng được. Ở instance khó có tới 4 máy như vậy, nên cận dưới yếu và gap bị phóng đại.

**Cách làm.** Tìm nhị phân H nhỏ nhất mà LP sau khả thi. Lấy `ES`, `LF` từ `preprocess_windows(H)`; biến `z(i,k) ≥ 0`, `Σ_k z(i,k) = 1`, và `z(i,k) = 0` nếu `ES_i + p_ik > LF_i`. Với mỗi máy k và khoảng [t1, t2):

`Σ_i z(i,k) · max(0, min(p_ik, t2 − t1, ES_i + p_ik − t1, t2 − LF_i + p_ik)) ≤ t2 − t1`

Hệ số là phần gia công tối thiểu mà operation i buộc phải nằm trong [t1, t2). Chỉ cần t1 ∈ {0} ∪ ES và t2 ∈ LF ∪ {H}; thêm dần các bất đẳng thức bị vi phạm. LP vô nghiệm thì H là UNSAT.

**Đo được** (`scipy.optimize.linprog`, 0,2–2,6 giây mỗi instance):

| Instance | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `compute_lb` | 288 | 294 | 255 | 296 | 279 | 276 | 282 | 261 | 256 | 284 |
| LP năng lượng | 294 | 295 | 255 | 311 | 281 | 290 | 282 | 261 | 320 | 288 |

Truyền qua `--lb` có sẵn. Không làm Cmax tốt hơn, chỉ siết gap. Đã kiểm: 677.476 bất đẳng thức đều đúng trên 14 lịch được chấp nhận, và cận không vượt giá trị tối ưu đã biết nào.

---

## 4. Cấu hình `unsat` cho luồng chứng minh

Gọi `kissat_set_configuration(solver, "unsat")` ngay sau `kissat_init` cho luồng giải horizon đầy đủ. Nhanh khoảng 1,3 lần khi chứng minh UNSAT (3 instance, 1 seed). Không dùng `"sat"` cho luồng LNS: lúc nhanh lúc chậm.

---

## 5. Lỗi nên sửa

Các lỗi này chưa làm sai kết quả nào đã có.

| Chỗ | Lỗi | Hậu quả |
| :--- | :--- | :--- |
| `run_experiments.py`, `run_alns_cp.py` | Không xoá JSON của lần chạy trước; `run_checker` chỉ xem file có tồn tại | Chạy lại mà không cải thiện thì `ACCEPTED` có thể thuộc về lịch cũ. Nên xoá JSON trước khi chạy và so Cmax trong JSON với `Final UB`. SAT-LNS không bị vì luôn ghi lại JSON khi bắt đầu |
| `sat_encoder.hpp`, `add_clause_vec` | Đã đẩy literal vào Kissat rồi mới gặp `kTrue` và thoát | Để lại mệnh đề dở dang, dính vào mệnh đề sau. Hiện chưa có đường nào kích hoạt. Sửa: dò `kTrue` trước khi đẩy |
| `run_experiments.py`, `--threads` | Mặc định 12, phần trợ giúp và tài liệu ghi 4 | Dễ chạy nhầm số luồng |
| `greedy2.py`, `--restarts` | Phần chạy nhiều lần đã bị chú thích, tuỳ chọn không có tác dụng | Gây hiểu nhầm |
| `REPORT.md`, mục 3 và 5 | Mô tả ladder/sequential counter/totalizer/BDD, trong khi mã dùng PBLib `BEST`; lệnh `g++` thiếu PBLib nên không liên kết được | Tài liệu sai so với mã |
| `bound_manager.hpp`, `BoundTerminator` | Mã chết | Chỉ gây rối |

---

## 6. Đã thử, không đáng làm

- **Giải thô để lấy lịch xuất phát** (chia thời gian gia công cho 3, làm tròn lên, giải, rồi giữ máy và thứ tự, đặt lại thời gian thật bằng đường đi dài nhất): 45 giây với 4 luồng *và mã hoá mới* đạt 346/403/363/403 ở `lcbrtu_0`, `3`, `5`, `8`. SAT-LNS từ greedy, 3 luồng, mã hoá hiện tại, cũng 45 giây đạt 342/403/363/402. Nếu làm lại thì phải làm tròn **lên**; làm tròn gần nhất thất bại ở `lcbrtu_0` và `8`.
- **Giải tăng dần bằng CaDiCaL:** chậm hơn Kissat dựng lại từ đầu 1,3–1,6 lần (1 luồng, 4 instance dễ).
- **Cận dưới bằng cách chia thời gian:** hơn LP năng lượng 2–4 đơn vị ở `lcbrtu_0` và `5`, kém ở `3` và `8`, tốn nhiều phút.
- **Chỉ gợi ý pha cho Kissat từ lịch cũ:** nhanh khoảng 2 lần nhưng thất thường; thu hẹp vùng quanh lịch cũ nhanh hơn 11 lần.
- **Chỉ đổi cách chọn H** cho sát UB hơn: 344/406/368/396 so với 348/406/356/407 sau 120 giây, tức là không rõ lợi.
- **Greedy nhiều lần ngẫu nhiên:** 554 → 455 ở `lcbrtu_0` sau 20 giây; SAT-LNS đi quãng đó trong khoảng 2 giây.
- **Các biến thể của SAT-LNS** (60 giây, 1 luồng, 2 seed mỗi biến thể, khoảng cách trung bình tới lịch tốt nhất ở bốn instance khó; bản đang dùng khoảng 5,5%): chỉ dùng vùng ±delta cho mọi operation rồi mới đổi kiểu khi kẹt thì kẹt sớm ở 346/417/379/408 sau 180 giây; phần còn lại dời 0,4 hoặc 0,9 lần delta thay vì 0,6 thì 8,8% và 9,1%; mỗi luồng giữ lịch riêng tới khi chững thì kém hơn cùng bám lịch tốt nhất (350/419/370/390 so với 342/396/352/398).
- **Dồn trái lịch cuối, khai thác đối xứng, tối ưu thời gian dựng công thức:** không có gì để lấy trên bộ dữ liệu này.

---

## 7. Đang chờ chạy trên máy có CP Optimizer

So sánh công bằng với SAT-LNS: bốn instance khó, 4 luồng, một lượt 1800 giây mỗi instance. Dùng Python của venv có `docplex`:

```bash
python3 alns_cp/run_alns_cp.py --instances lcbrtu_0 lcbrtu_3 lcbrtu_5 lcbrtu_8 --workers 4 --runs 1 --time-limit 1800 --G 1000000
```

- `--G 1000000` để thuật toán chạy hết 1800 giây. Với mặc định 50 của paper, nó dừng sau 50 vòng không cải thiện.
- Kết quả nằm ở `alns_cp/logs/paper_4w_1r_1800s/summary.md`. Đối chiếu với `multi_process/logs/hybrid_4t_1800s_lns3/summary.md`.
- Log cũ `alns_cp/logs/paper_4w_10r_1000s` **không dùng được**: `lcbrtu_0` bị dừng sau 0,9 giây, các instance khác lỗi thiếu `docplex`.
