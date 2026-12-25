# SAT hay CP, cửa sổ hẹp hay ALNS?

Thí nghiệm 2×2 trên bốn instance khó (`lcbrtu_0, 3, 5, 8`), tách riêng ảnh hưởng của
**cách chọn vùng** (cửa sổ hẹp của SAT-LNS / 7 toán tử ALNS của Kasapidis et al.) và
**bộ giải bài toán con** (Kissat / CP Optimizer).

Điều kiện chung: 180 giây, 3 luồng LNS, không có luồng chứng minh, 10 giây mỗi bài toán con,
cùng lịch greedy ban đầu, seed 1–3. Cả 48 lịch cuối đều qua `checker.py`.

## Cmax cuối, trung bình 3 seed

| Instance | Cửa sổ hẹp + SAT | ALNS + SAT | ALNS + CP | Cửa sổ hẹp + CP |
| :--- | ---: | ---: | ---: | ---: |
| `lcbrtu_0` | **336,0** | 343,7 | 347,0 | 356,0 |
| `lcbrtu_3` | 387,3 | 393,0 | **386,3** | 426,7 |
| `lcbrtu_5` | **344,3** | 365,3 | 359,0 | 372,3 |
| `lcbrtu_8` | **368,0** | 381,7 | 387,3 | 418,3 |
| Trung bình | **358,9** | 370,9 | 369,9 | 393,3 |
| Tên trong log | `sat` | `asatF` | `acphF` | `cph` |

Trung bình bốn instance theo thời gian:

| Giây | 10 | 30 | 60 | 120 | 181 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Cửa sổ hẹp + SAT | 390,8 | 370,6 | 364,4 | 360,5 | 358,9 |
| ALNS + SAT | 453,6 | 407,4 | 387,4 | 375,3 | 370,9 |
| ALNS + CP | 432,2 | 400,8 | 382,9 | 373,7 | 369,9 |
| Cửa sổ hẹp + CP | 453,9 | 426,2 | 409,2 | 398,9 | 393,3 |

## Cùng một bài toán con, giới hạn 10 giây

| Nguồn vùng | Số bài | SAT xong | CP xong (có gợi ý) | Chỉ SAT | Chỉ CP |
| :--- | ---: | ---: | ---: | ---: | ---: |
| Cửa sổ hẹp | 192 | 182 | 101 | 81 | 0 |
| ALNS | 192 | 111 | 94 | 22 | 5 |

Không có bài nào hai bộ giải cho đáp án mâu thuẫn.

## Toán tử ALNS khi giải bằng SAT (`asatF`)

| Toán tử | Thử | Cải thiện | Chứng minh vùng hết cải thiện | Hết giờ |
| :--- | ---: | ---: | ---: | ---: |
| TimeWindow | 224 | 94 | 128 | 2 |
| Block | 213 | 65 | 148 | 0 |
| MachineRemoval | 223 | 40 | 183 | 0 |
| MAO-I, II, III | 522 | 50 | 0 | 472 |
| ORO | 144 | 2 | 0 | 142 |

## Kết luận

- Lợi thế nằm ở **sự kết hợp** SAT + cửa sổ hẹp. Trên vùng ALNS, SAT và CP coi như hoà
  (SAT tốt hơn ở 7/12 cặp cùng seed).
- Với CP, vùng ALNS tốt hơn cửa sổ hẹp.

## Thêm ba toán tử khoá cứng vào SAT-LNS

`mix` = SAT-LNS hiện tại (`sat`) thêm TimeWindow, Block, MachineRemoval làm ba kiểu vùng mới, dùng chung
luật tự chỉnh độ rộng và giới hạn 10 giây. `all` vẫn chiếm một nửa số lần thử tới khi kẹt; phần còn lại
chia đều cho năm kiểu kia. Hai biến thể chạy song song, 180 giây, 3 luồng mỗi bên. Cả 40 lịch cuối hợp lệ.

| Xuất phát | Cặp | `sat` | `mix` | Chênh lệch | `mix` tốt hơn / hoà / kém |
| :--- | ---: | ---: | ---: | ---: | :---: |
| Greedy, seed 1–3 | 12 | 356,5 | 357,6 | +1,1 (độ lệch chuẩn 7,5) | 5 / 0 / 7 |
| Lịch cuối của lượt 1800 giây, seed 1–2 | 8 | 351,0 | 351,8 | +0,8 | 0 / 6 / 2 |

- Từ greedy: không thấy khác biệt. 12 cặp chỉ loại trừ được tác dụng lớn (cỡ trên 5 đơn vị), không loại trừ được tác dụng nhỏ.
- Từ lịch đã kẹt: ba toán tử thử 1302 lần, **không cải thiện lần nào**. Hai lượt `sat` ở `lcbrtu_8` xuống được 360
  nhờ `jobs`, `span` và `all`; hai lượt `mix` đứng ở 363.
- Kết luận: không đưa ba toán tử vào `multi_process/`.

## Giới hạn

- 3 seed, 180 giây, bốn instance.
- Tham số cửa sổ hẹp đã được chỉnh khi dùng SAT.
- Khung ALNS ở đây khác paper: hỏi "Cmax ≤ H?" thay cho tối thiểu hoá, chỉ nhận lịch tốt hơn hẳn
  (nên không dùng no-good), 3 luồng chia sẻ lịch tốt nhất, bắt đầu từ lịch greedy.
  Để đối chiếu, `alns_cp.py` gốc (4 workers, 1 seed) ở giây 180 cho 347/386/349/382, trung bình 366.

## Chạy lại

Trong WSL, sau khi đã build Kissat và PBLib của `multi_process/`. Đặt `CPO_PYTHON` tới Python Windows
có `docplex`; mã chính trong `multi_process/` không bị sửa (`make_main.py` sinh bản vá vào thư mục build).

```bash
bash build.sh ~/satcp
bash run_all.sh  ~/satcp 180 1 2 3   # cửa sổ hẹp
bash run_alns.sh ~/satcp 180 1 2 3   # ALNS
bash run_mix.sh  ~/satcp 180 1 2 3   # SAT-LNS thêm ba toán tử
python3 analyze.py; python3 analyze_alns.py; python3 analyze_mix.py
```
