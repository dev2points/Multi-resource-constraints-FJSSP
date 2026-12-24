# Các cải tiến còn lại cho `multi_process`

SAT-LNS đã có trong mã (`lns.hpp`, tuỳ chọn `--lns-threads`, xem mục 8 của `REPORT.md`). Tài liệu này ghi lại những việc **chưa làm**, đủ chi tiết để làm sau mà không phải phân tích lại.

**Cách đọc số đo.** Các con số lấy từ bản thử viết ngoài repo, chạy trên máy 4 nhân, so với log của bản SAT thuần trong `logs/upper_4t_1800s`. Phần lớn chỉ đo 1–3 seed, và đo **với mã hoá cũ** (trước mục 2), trừ chỗ ghi khác. "Instance khó" là `lcbrtu_0`, `3`, `5`, `8`; sáu instance còn lại đã chứng minh được tối ưu.

| Hạng | Việc | Tác dụng đo được | Công sức (ước lượng) |
| :---: | :--- | :--- | :--- |
| — | [Thoát kẹt khi SAT-LNS chạy dài](#1-thoát-kẹt-khi-sat-lns-chạy-dài) | **Đã thử hai cách, không có lợi**, đã gỡ khỏi mã | — |
| — | [Viết lại mã hoá](#2-viết-lại-mã-hoá) | **Đã làm** | — |
| 3 | [Cận dưới bằng LP năng lượng](#3-cận-dưới-bằng-lp-năng-lượng) | `lcbrtu_8`: 256 → 320. Ở `lcbrtu_3` và `5`, luồng chứng minh nay tự đạt cận tốt hơn LP | ~70 dòng Python |
| 4 | [Cấu hình `unsat` cho luồng chứng minh](#4-cấu-hình-unsat-cho-luồng-chứng-minh) | Nhanh khoảng 1,3 lần | Vài dòng |

Bước "giải thô để lấy lịch xuất phát" từng được xếp hạng 3 nay **không còn cần**: SAT-LNS xuất phát từ greedy đã đạt cùng mức trong cùng thời gian (xem [mục 6](#6-đã-thử-không-đáng-làm)).

Ngoài ra còn [các lỗi nên sửa](#5-lỗi-nên-sửa), [các hướng đã thử và nên bỏ](#6-đã-thử-không-đáng-làm) và [lượt chạy ALNS-CP để so sánh](#7-lượt-chạy-alns-cp-để-so-sánh).

---

## 1. Thoát kẹt khi SAT-LNS chạy dài

**Vì sao.** Mọi luồng LNS luôn bám lịch tốt nhất và chỉ nhận lịch tốt hơn hẳn. Khi mọi vùng giải được trong `--lns-time` quanh lịch đó đều rỗng, tìm kiếm đứng yên. Log `logs/hybrid_4t_1800s_lns3_newenc` (mã hoá mới) cho thấy:

| Instance | Lần cải thiện cuối (giây) | Quãng đứng yên dài nhất (giây) | Cmax của lượt 1800 giây | Cmax lượt trước, mã hoá cũ |
| :--- | ---: | ---: | ---: | ---: |
| `lcbrtu_0` | 1778 | 954 | 335 | 335 |
| `lcbrtu_3` | 502 | 1298 | 372 | 381 |
| `lcbrtu_5` | 197 | 1603 | 337 | 351 |
| `lcbrtu_8` | 1079 | 721 | 363 | 364 |

Mã hoá mới đi xuống nhanh hơn nhưng không hết kẹt. Khoảng 24–28% số lần thử kiểu `jobs` và `span` hết giờ (lượt trước 19–26%), có lẽ vì độ rộng vùng tự nới cho tới khi chạm `--lns-time`.

**Đã thử, không có lợi** (đo với mã hoá mới, 3 luồng LNS, 4 lượt chạy song song trên máy 6 nhân; mã đã gỡ):

- *Đá:* sau 12–60 giây không cải thiện, luồng LNS buộc một operation ngẫu nhiên dời 1–3 lần thời gian gia công trung bình, các operation khác dời tối đa ±1,5 lần, với H = Cmax + 5%, rồi đi xuống lại mà không bám lịch tốt nhất. Mỗi chuyến chỉ mất 5–25 giây nhưng gần như luôn về lại mức cũ, nhiều khi đúng lịch cũ. Hai dạng khác hỏng ngay: chỉ thả tự do 4–6 job với +2,5% thì SAT trả về gần như chính lịch cũ; buộc từ ba operation dời thì gần như luôn vô nghiệm.
- *Kiên nhẫn:* giới hạn mỗi bài toán con tăng dần từ 10 lên 80 giây khi luồng đứng yên.

Tổng Cmax của bốn instance khó, 2 seed mỗi biến thể (thấp hơn là tốt hơn):

| Xuất phát, thời gian mỗi lượt | Như hiện nay | Đá | Giới hạn 40 giây | Giới hạn tăng dần | Giới hạn tăng dần + đá |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Lịch sau 100 giây, 150 giây | 2854 | 2847–2858 | | | |
| Lịch kẹt (340/372/337/363), 240 giây | 2821 | 2823 | 2820 | | |
| Lịch kẹt (340/372/337/363), 480 giây | 2816 | | | 2819 | 2818 |

Chênh lệch giữa các biến thể nhỏ hơn chênh lệch giữa hai seed của cùng một biến thể (`lcbrtu_0`: 335 và 340). Với cỡ mẫu này chỉ loại trừ được tác dụng lớn, không loại trừ được tác dụng nhỏ.

**Rút ra:**

- Từ 372 ở `lcbrtu_3` và 337 ở `lcbrtu_5`, không lượt nào trong 14 lượt (tổng 80 phút × 3 luồng cho mỗi instance) tìm được lịch tốt hơn. Có thể hai mức này đã gần tối ưu, nên phần gap còn lại nên tìm ở cận dưới.
- `lcbrtu_0` và `8` vẫn thoát kẹt được, nhưng tuỳ may rủi: `lcbrtu_8` xuống **360** (tốt nhất tới nay, lịch ở `logs/best/lcbrtu_8_360.json`) ở ba lượt, hai trong đó là bản hiện nay.
- Chưa thử: chạy lại từ đầu với lịch greedy khác. Các lượt độc lập dừng ở mức khác nhau 1–2%, nên cách này có thể có ích khi ngân sách thời gian dài.

**Đã thử với mã hoá cũ và không ăn thua:** đi ngang (nhận lịch khác có cùng Cmax, xếp lại tự do vài job) trong 9 phút, 1 luồng, ở `lcbrtu_5` và `8`.

---

## 2. Viết lại mã hoá

**Đã làm.** Mô tả ở mục 3 của [REPORT.md](REPORT.md), số đo ở mục 3.4.

Khi sửa tiếp mã hoá, kiểm chứng bằng instance ngẫu nhiên nhỏ: so với bản trước tại các H quanh H\*, rồi so trong vùng ±0..2 quanh một lịch *chỉ vi phạm một họ ràng buộc* (lấy bằng cách giải khi bỏ riêng họ đó). Cách thứ hai cần thiết vì trần WIP và utilities ít khi quyết định giá trị tối ưu.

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

**So với lượt 1800 giây dùng mã hoá mới:** luồng chứng minh đạt 336 ở `lcbrtu_3` và 316 ở `lcbrtu_5`, hơn LP; ở `lcbrtu_0` cũng vậy (321). Chỉ `lcbrtu_8` còn cần LP: luồng chứng minh kẹt ở H = 336 suốt lượt chạy và cận vẫn là 256. Nên kèm giới hạn thời gian cho mỗi H của luồng này, hết giờ thì thử H thấp hơn.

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
| `run_experiments.py`, `--threads` | Mặc định 12, phần trợ giúp và tài liệu ghi 4 | Dễ chạy nhầm số luồng |
| `greedy2.py`, `--restarts` | Phần chạy nhiều lần đã bị chú thích, tuỳ chọn không có tác dụng | Gây hiểu nhầm |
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

## 7. Lượt chạy ALNS-CP để so sánh

**Đã chạy** (24/12/2026): Cmax 343/379/349/379 ở `lcbrtu_0`, `3`, `5`, `8`, so với 335/372/337/363 của SAT-LNS. Bảng đầy đủ ở mục 8.4 của [REPORT.md](REPORT.md).

Cách chạy lại, cùng điều kiện với SAT-LNS: bốn instance khó, 4 luồng, một lượt 1800 giây mỗi instance. Dùng Python của venv có `docplex`:

```bash
python3 alns_cp/run_alns_cp.py --instances lcbrtu_0 lcbrtu_3 lcbrtu_5 lcbrtu_8 --workers 4 --runs 1 --time-limit 1800 --G 1000000
```

- `--G 1000000` để thuật toán chạy hết 1800 giây. Với mặc định 50 của paper, nó dừng sau 50 vòng không cải thiện.
- Trên Windows, đặt `PYTHONUTF8=1` và thêm `--execfile <đường dẫn tới cpoptimizer.exe>`.
- Còn thiếu: mỗi bên mới có một seed. Chạy thêm vài seed (`--seed`, kèm `--output-dir` riêng để không ghi đè) thì mới kết luận chắc về chênh lệch nhỏ.
- Kết quả nằm ở `alns_cp/logs/paper_4w_1r_1800s/summary.md`. Đối chiếu với `multi_process/logs/hybrid_4t_1800s_lns3_newenc/summary.md`.
- Log cũ `alns_cp/logs/paper_4w_10r_1000s` **không dùng được**: `lcbrtu_0` bị dừng sau 0,9 giây, các instance khác lỗi thiếu `docplex`.
