# Vì sao SAT-LNS bị kẹt?

Đo trên bốn instance khó, từ các lịch tốt nhất đang có (335 / 372 / 337 / 360 ở `lcbrtu_0, 3, 5, 8`),
bằng đúng mã hoá và Kissat của `multi_process/`. Mã chính không bị sửa. 6 bài chạy song song trên máy 6 nhân.

**Phụ phẩm:** một lịch tốt hơn cho `lcbrtu_3`, **Cmax 371** (trước là 372), `checker.py` chấp nhận:
`logs/lcbrtu_3_371.json`.

## Kết quả

**1. Giải lại 300 bài toán con lúc đã kẹt, cho 100 giây thay vì 10**

| Kết quả | Số bài |
| :--- | ---: |
| Vô nghiệm, xong trong 10 giây | 238 |
| Vô nghiệm, cần 10–100 giây | 33 |
| Có lịch tốt hơn, cần hơn 10 giây | 2 (đều ở `lcbrtu_3`, 25 và 38 giây) |
| 100 giây chưa xong | 27 |

62 bài quá 10 giây chỉ chiếm 21% số bài nhưng 48–81% giờ máy, tuỳ instance.

**2. Vùng ±d quanh lịch tốt nhất đã chứng minh là không có lịch tốt hơn**

| Instance | Cmax | Vùng rỗng tới | Thời gian chứng minh vùng đó |
| :--- | ---: | ---: | ---: |
| `lcbrtu_0` | 335 | ±20 | 72 giây |
| `lcbrtu_3` | 371 | ±20 | 132 giây |
| `lcbrtu_5` | 337 | ±16 | 223 giây |
| `lcbrtu_8` | 360 | ±18 | 341 giây |

Thời gian gia công trung bình khoảng 12. Cứ thêm ±2, thời gian chứng minh tăng khoảng 2–5 lần.

**3. Ràng buộc nào chặn?** Vùng ±12, Cmax − 1: bỏ buffer máy hoặc bỏ nguyên liệu/kho thì có lịch ngay ở cả bốn
instance; bỏ tool hoặc utility thì vẫn vô nghiệm.

**4. Lịch gần như không còn độ chùng.** Trung vị 2–3 đơn vị mỗi operation (tính theo chuỗi job và chuỗi máy, nên là ước
lượng trên). UNSAT core của vùng ±8 chứa 73–97% số operation.

**5. Các lịch tốt cách xa nhau về thời gian.** Trong 3% quanh mức tốt nhất, 23–46% operation lệch quá 14 đơn vị, nhưng
chỉ 2–5% cặp operation cùng máy bị đảo thứ tự.

**6. Cấu trúc ba tầng.** Ở cả mười instance, tổng tạo bằng đúng tổng cần của mỗi nguyên liệu, nên job cuối cùng của một
tầng chỉ bắt đầu được khi mọi job tầng trước đã xong. Bốn instance khó có 5 + 5 job ở hai tầng đầu, sáu instance dễ có 3–4 + 3–4.

**7. Đồ thị phụ thuộc** (`graph.py`, `graph2.py`). Cung cho job, máy, buffer (nhường chỗ), nguyên liệu, kho, tool, utility.
Kiểm trên 93 lịch: xếp lại chỉ theo các cung đều hợp lệ, đường dài nhất bằng đúng Cmax.

| Instance | Cmax | Operation găng | Cung phải phá, từ lịch kém sang lịch tốt hơn (trung vị) | Operation đổi máy (trung vị) |
| :--- | ---: | ---: | ---: | ---: |
| `lcbrtu_0` | 335 | 48/136 | 53 | 30 |
| `lcbrtu_3` | 371 | 100/156 | 84,5 | 45 |
| `lcbrtu_5` | 337 | 60/143 | 29 | 35 |
| `lcbrtu_8` | 360 | 105/146 | 71,5 | 40 |

- Tính đủ mọi loại cung, độ chùng trung vị chỉ 0–1 (mục 4 chỉ tính chuỗi job và máy).
- Tool và utility không găng ở lịch nào trong 3% quanh mức tốt nhất.
- Bỏ riêng một cung găng bất kỳ chỉ giảm Cmax 0–2, nên phải đổi nhiều lựa chọn cùng lúc.
- Số cung phải phá là ước lượng trên, và phụ thuộc cách ghép chỗ/ghép dòng (FIFO).

## Các hướng đã thử

| Hướng | Kết quả | Kết luận |
| :--- | :--- | :--- |
| `all` rộng (±16, ±20) với 60 giây, từ 12 lịch chưa tốt nhất | Có lịch tốt hơn ở 4/12 lịch (3/3 ở `lcbrtu_3`, 1/3 ở `lcbrtu_5`) | Đáng thử |
| Nhiều lượt ngắn: 6 × 180 giây so với 1 × 1800 giây | Tổng Cmax 1409 và 1407 | Ngang nhau với 60% thời gian |
| Cấu hình Kissat `sat` / `unsat` (47 bài SAT × 3 seed, 40 bài UNSAT) | Bài SAT: không nhanh hơn mặc định. Bài UNSAT: `unsat` nhanh hơn khoảng 12% | Bỏ |
| Nới vùng theo UNSAT core (CaDiCaL) | Core chứa gần hết operation, 1/12 lịch cải thiện | Bỏ |
| Trộn hai lịch tốt (144 cặp, 10 giây) | 2 thành công, so với 3 của `jobs`/`span` | Bỏ |
| Cận dưới từ từng cặp tầng (100 giây mỗi câu hỏi) | Chưa chứng minh được gì hơn cận hiện có | Chưa kết luận |
| Chọn job cùng tầng thay vì ngẫu nhiên (204 cặp) | Thành công 31% so với 25%, nhưng tốn gấp đôi thời gian | Bỏ |
| Vùng "đổi tối đa vài cung" của đồ thị | Chưa cài. Cặp lịch gần nhất đã khác khoảng 20–46 cung và máy | Không có cơ sở |
| Nới operation găng nhiều hơn (24 lịch, 45 giây; `crit.py`, `critw.py`) | Găng ±40, còn lại ±11: 2/24. Nới đều khoảng ±14: 2/24. Ngẫu nhiên ±40: 1/24 | Chưa thấy hơn nới đều |

## Giới hạn

- Mẫu nhỏ, đo từng câu hỏi riêng lẻ, chưa đo trong một lượt SAT-LNS hoàn chỉnh.
- Lịch xuất phát ở phép "all rộng" là lịch cuối của lượt 180 giây, không phải lịch đã kẹt lâu.
- UNSAT core không được rút gọn tối thiểu, nên tỉ lệ operation trong core là ước lượng trên.

## Chạy lại (WSL)

```bash
bash build.sh ~/stall
python3 queries.py radius logs     # hoặc rules, merge, core, stage
bash run_probe.sh ~/stall radius
python3 analyze.py
```

`run_time.sh` cần thư mục dump của `experiments/sat_vs_cp` (biến `EXP_DUMP`). `run_core.sh` cần Python có `pysat`.

Đồ thị: `python3 graph.py; python3 graph2.py` (cần `networkx`). Nới operation găng: `python3 crit.py gen`,
`bash run_probe.sh ~/stall crit`, `python3 crit.py show`; tương tự với `critw`.
