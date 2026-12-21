# Kết quả thực nghiệm trong bài báo (Kasapidis et al., EJOR 2025)

Nguồn: [2025 (Q1) -A unified solution framework for flexible job shop scheduling problems with.pdf](file:///d:/Resource-constraint/2025%20(Q1)%20-A%20unified%20solution%20framework%20for%20flexible%20job%20shop%20scheduling%20problems%20with.pdf) (Bảng 7, 8, 9 và 10, trang 14–15 của bài báo).

> **Ghi chú ký hiệu:**
> - **LB:** Cận dưới (*lower bound*) do **IBM ILOG CP Optimizer 20.1.0** suy ra trong quá trình giải (Mục 1 & Mục 5.4).
> - **UB ($C_{\max}$):** Cận trên (*upper bound*) — nghiệm khả thi tốt nhất tìm được bởi CP (giới hạn `1800s`) hoặc ALNS-CP (giới hạn `1000s`, 10 lần chạy lấy tốt nhất).
> - **Optimal:** Đánh dấu **Yes** nếu `UB == LB` (`Gap = 0.00%`), tức đã chứng minh tối ưu; **No** nếu vẫn còn `Gap > 0` (bài báo không biết chắc nghiệm tối ưu thật sự).

---

## 1. Bảng 10: Kết hợp đầy đủ tài nguyên (`lcbrtu0`–`lcbrtu9`)

*(Tương ứng bộ dữ liệu trong `Experiment/lcbrtu_0.fjs` – `lcbrtu_9.fjs`)*

| Instance | LB (CP) | CP UB ($C_{\max}$) | CP Gap (%) | CP Time (s) | ALNS-CP UB ($C_{\max}$) | ALNS-CP Gap (%) | ALNS-CP Time (s) | Optimal |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `lcbrtu0` | 293 | 352 | 20.14 | 1800 | 345 | 18.43 | 623.45 | No |
| `lcbrtu1` | 299 | 312 | 4.35 | 1800 | 312 | 4.35 | 179.86 | No |
| `lcbrtu2` | 258 | 280 | 8.53 | 1800 | 278 | 7.36 | 476.44 | No |
| `lcbrtu3` | 297 | 411 | 38.38 | 1800 | 405 | 29.97 | 495.88 | No |
| `lcbrtu4` | 288 | 322 | 11.81 | 1800 | 314 | 8.33 | 604.69 | No |
| `lcbrtu5` | 276 | 359 | 30.07 | 1800 | 356 | 27.90 | 643.44 | No |
| `lcbrtu6` | 283 | 299 | 5.65 | 1800 | 297 | 4.59 | 231.97 | No |
| `lcbrtu7` | 264 | 290 | 9.85 | 1800 | 288 | 8.33 | 283.92 | No |
| `lcbrtu8` | 256 | 406 | 58.59 | 1800 | 390 | 47.27 | 800.39 | No |
| `lcbrtu9` | 294 | 305 | 3.74 | 1800 | 305 | 3.74 | 206.70 | No |
| **Avg** | — | **333.6** | **19.11** | **1800** | **329.0** | **17.43** | **454.67** | **0/10** |

> *Lưu ý số liệu gốc:* Ở Bảng 10 của bài báo, một vài dòng `ALNS-CP Gap (%)` in trong bài (như `lcbrtu0`, `lcbrtu3`, `lcbrtu8`) có sai khác nhỏ so với phép tính `(ALNS-CP - LB) / LB * 100`. Giá trị trong bảng trên giữ nguyên đúng như bài báo công bố.

---

## 2. Bảng 7: Bộ đệm máy có giới hạn (`lcb0`–`lcb9`)

Tất cả các instance đều giải tới **tối ưu** (`UB = LB`, `Gap = 0.00%`) bằng CP model.

| Instance | w/ Machine buffers (LB = UB = Opt) | Time (s) | w/o Buffers (LB = UB = Opt) | Time (s) | Unlimited buffers (LB = UB = Opt) | Time (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `lcb0` | 102 | 0.05 | 102 | 0.02 | 102 | 0.01 |
| `lcb1` | 95 | 0.03 | 95 | 0.02 | 88 | 0.01 |
| `lcb2` | 88 | 0.02 | 91 | 0.02 | 88 | 0.01 |
| `lcb3` | 95 | 0.02 | 95 | 0.02 | 95 | 0.01 |
| `lcb4` | 99 | 0.04 | 101 | 0.04 | 93 | 0.02 |
| `lcb5` | 98 | 0.02 | 105 | 0.06 | 95 | 0.01 |
| `lcb6` | 92 | 0.03 | 92 | 0.03 | 88 | 0.01 |
| `lcb7` | 84 | 0.02 | 86 | 0.02 | 84 | 0.01 |
| `lcb8` | 88 | 0.02 | 92 | 0.03 | 86 | 0.01 |
| `lcb9` | 97 | 0.02 | 100 | 1.31 | 94 | 0.01 |
| **Avg** | **93.8** | **0.03** | **95.9** | **0.15** | **91.3** | **0.01** |

---

## 3. Bảng 8: Ràng buộc dụng cụ (`t0`–`t9`)

Tất cả các instance đều giải tới **tối ưu** (`UB = LB`, `Gap = 0.00%`) bằng CP model.

| Instance | $\beta = 10\%$ (LB = UB = Opt) | Time (s) | $\beta = 25\%$ | Time (s) | $\beta = 50\%$ | Time (s) | $\beta = 75\%$ | Time (s) | $\beta = 100\%$ | Time (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `t0` | 107 | 0.39 | 101 | 0.17 | 100 | 0.01 | 100 | 0.01 | 100 | 0.01 |
| `t1` | 103 | 0.61 | 101 | 0.49 | 97 | 0.19 | 97 | 0.18 | 97 | 0.52 |
| `t2` | 107 | 0.32 | 102 | 0.33 | 102 | 0.18 | 101 | 0.26 | 101 | 0.21 |
| `t3` | 114 | 5.08 | 105 | 1.40 | 99 | 2.66 | 99 | 1.76 | 99 | 1.34 |
| `t4` | 116 | 1.20 | 110 | 0.28 | 108 | 0.53 | 107 | 0.33 | 107 | 0.35 |
| `t5` | 108 | 1.84 | 101 | 0.95 | 99 | 0.57 | 99 | 0.23 | 99 | 0.34 |
| `t6` | 105 | 1.57 | 98 | 0.78 | 97 | 0.48 | 97 | 0.56 | 97 | 0.60 |
| `t7` | 118 | 7.22 | 114 | 1.89 | 113 | 2.69 | 112 | 2.11 | 112 | 1.60 |
| `t8` | 118 | 4.16 | 115 | 14.20 | 112 | 21.90 | 112 | 27.25 | 112 | 19.98 |
| `t9` | 119 | 0.24 | 115 | 0.50 | 110 | 0.36 | 110 | 0.45 | 110 | 0.75 |
| **Avg** | **111.5** | **2.26** | **106.2** | **2.10** | **103.7** | **2.96** | **103.4** | **3.31** | **103.4** | **2.57** |

---

## 4. Bảng 9: Tài nguyên không tái tạo & WIP buffers (`r0`–`r9`)

Tất cả các instance đều giải tới **tối ưu** (`UB = LB`, `Gap = 0.00%`) bằng CP model.

| Instance | Small buffers (LB = UB = Opt) | Time (s) | Large buffers (LB = UB = Opt) | Time (s) | No buffers (LB = UB = Opt) | Time (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `r0` | 82 | 5.12 | 71 | 0.81 | 63 | 0.19 |
| `r1` | 69 | 0.22 | 65 | 0.04 | 37 | 0.16 |
| `r2` | 54 | 0.41 | 54 | 0.11 | 33 | 0.08 |
| `r3` | 69 | 3.47 | 65 | 0.92 | 50 | 0.95 |
| `r4` | 64 | 0.19 | 62 | 0.11 | 45 | 0.48 |
| `r5` | 72 | 0.51 | 70 | 0.47 | 53 | 0.40 |
| `r6` | 72 | 0.12 | 69 | 0.12 | 42 | 0.15 |
| `r7` | 99 | 1.01 | 85 | 0.13 | 57 | 0.19 |
| `r8` | 79 | 13.73 | 71 | 3.02 | 65 | 0.05 |
| `r9` | 74 | 0.30 | 63 | 0.04 | 44 | 0.49 |
| **Avg** | **73.4** | **2.51** | **67.5** | **0.58** | **48.9** | **0.31** |
