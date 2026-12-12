# Tiến độ đề tài

When Does Forecasting Pay Off? Elastic and Predictive Network Slicing under Dynamic Traffic Demand (ns-3.48 + 5G-LENA v5.1). Tên ban đầu (đến 2026-12-03): Elastic and Predictive Network Slicing under Dynamic Traffic Demand.
Hướng dẫn kỹ thuật và quyết định thiết kế: xem `CLAUDE.md`. File này chỉ theo dõi **đã làm gì, đang làm gì, còn lại gì**.

Cập nhật lần cuối: 2026-12-11

Ký hiệu: ✅ xong · 🔄 đang làm · ⬜ chưa làm · ⛔ bị chặn

## Tổng quan theo tuần

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| Tuần 0 | Cài môi trường, viết lại mã từ đầu, scheduler theo slice, kịch bản chính | ✅ |
| Tuần 1 | Đo r_i, chỉnh lưu lượng, baseline static nhiều seed (RQ1) | ✅ static + oracle đạt (2026-11-14) |
| Tuần 2 | Phân tích lưu lượng, dự báo đơn giản (giữ giá trị cũ, trung bình trượt, EMA, ARIMA) | ✅ dự báo + reactive/predictive trên 2 kịch bản (2026-11-18) |
| Tuần 3–4 | Reactive vs predictive (RQ2, RQ3) | ✅ reactive, predictive (ARIMA), predictive-hybrid trên 2 kịch bản (2026-12-01); còn: thêm seed |
| Tuần 5–7 | Tối ưu phân bổ, sai số dự báo, robust (RQ4, RQ5) | 🔄 robust q99 (2026-12-02) và q95 (2026-12-09) xong; phân tích vị trí khối RBG |
| Tuần 8–9 | Thí nghiệm đầy đủ, phân tích, viết luận văn | ⬜ |

## Tóm tắt cho slide (2026-12-02)

5 seed × 600 epoch mỗi ô; tỉ lệ epoch vi phạm SLA trên **mọi epoch** (eMBB / URLLC / mMTC). RBG trống = trung bình mỗi slot.

| Chính sách | Slow (chu kỳ 300 epoch) | Fast (chu kỳ 60 epoch) | RBG trống (slow) |
|---|---|---|---|
| Static 50/30/20 | 38,3 / 10,2 / 4,9 % | 38,3 / 10,1 / 5,1 % | 17,6 |
| Reactive (giá trị epoch trước) | 5,2 / 7,2 / 6,4 % | 18,0 / 7,3 / 6,1 % | 16,0 |
| Predictive (ARIMA) | 5,6 / 8,5 / 4,6 % | 8,9 / 9,5 / 5,0 % | 16,0 |
| Predictive-hybrid (ARIMA + naive URLLC) | 6,4 / 7,3 / 5,8 % | 9,8 / 7,4 / 5,7 % | 16,0 |
| **Robust q99** (hybrid + biên từ RBG trống) | **3,3 / 4,1** / 18,4 % | **4,8 / 4,9** / 17,1 % | 15,7 |
| **Robust q95** (hybrid + biên q95) | **3,1** / 5,3 / **4,4** % | **4,7** / 6,0 / **3,7** % | 15,9 |
| Oracle (biết trước λ(t)) | 4,7 / 5,1 / 4,5 % | 6,0 / 5,6 / 4,2 % | 15,9 |

Thông điệp chính:
1. **RQ1** — Static vừa lãng phí (URLLC chỉ dùng 6,7/15 RBG) vừa thiếu cho eMBB ở đỉnh tải (vi phạm 38 %).
2. **RQ2** — Reactive gần như đóng hết khoảng cách static → oracle khi lưu lượng thay đổi chậm; điểm yếu duy nhất là **epoch đầu burst URLLC** (vi phạm 100 %).
3. **RQ3** — Dự báo chỉ có ích khi lưu lượng thay đổi nhanh hơn nhiễu đo: ở fast, ARIMA giảm vi phạm eMBB một nửa (18,0 → 8,9 %); ở slow thì không. Với URLLC (burst dạng bậc thang), giữ giá trị cũ tốt hơn ARIMA → dự báo **theo từng slice** (hybrid).
4. **RQ4 / robust** — Không bộ dự báo nhân quả nào đoán được burst onset (sai số ~14 Mbit/s). Biên an toàn = phân vị 99 % sai số, chỉ lấy từ RBG đang trống: URLLC và eMBB vi phạm **ít hơn cả oracle** (oracle không có dự phòng), epoch bình thường URLLC 0,5 %.
5. **Phát hiện phụ — vị trí khối RBG**: robust làm mMTC xấu đi (5,8 → 18,4 %) dù quota mMTC không giảm. Nguyên nhân: các khối xếp liền eMBB → URLLC → mMTC, biên URLLC đẩy khối mMTC lên đầu trên dải tần, nơi 1–2 UE mMTC ở xa bị fading chọn lọc tần số. Hình: `results/block_position/heatmap.png` (seed × vị trí khối; seed 1 ở RBG 51–52: 91 % epoch vi phạm, seed 5–6: 0 % ở mọi vị trí).

Hình / bảng có sẵn cho slide:
- `results/block_position/heatmap.png` / `.pdf` — mMTC vi phạm theo seed × vị trí khối (cũng có trên ổ WD: `ubuntu-backup-2026-12-02/block_position/`)
- `results/ri/r_i_per_seed.png` — dung lượng theo quota từng seed
- `results/experiments/summary_hybrid.txt`, `results/experiments_fast/summary_hybrid.txt` — bảng đầy đủ (CI, epoch quá tải/bình thường, theo seed)
- `results/forecast/{slow,fast}/summary.txt` — MAE các bộ dự báo

## Câu hỏi nghiên cứu

| RQ | Câu hỏi | Trạng thái |
|---|---|---|
| RQ1 | Lưu lượng biến động ảnh hưởng thế nào đến phân bổ tĩnh? | ✅ static vi phạm eMBB 38%, URLLC 10%; oracle (biết trước nhu cầu) ~2–3% ở epoch bình thường |
| RQ2 | Phân bổ phản ứng cải thiện chất lượng và hiệu quả tài nguyên ra sao? | ✅ slow: eMBB vi phạm 38 → 5%, gần oracle, ít RBG bỏ trống hơn static; thua oracle chủ yếu ở epoch đầu burst URLLC (vi phạm 100%) |
| RQ3 | Dự báo lưu lượng có giúp phân bổ tốt hơn không? | 🔄 slow: không (predictive ≈ reactive); fast: có cho eMBB (vi phạm 18,0 → 8,9%), không cho URLLC (burst). Dự báo theo slice (hybrid) lấy được cả hai: URLLC ≈ reactive, eMBB fast ≈ ARIMA |
| RQ4 | Sai số dự báo ảnh hưởng thế nào? Cần chính xác đến mức nào? | 🔄 sai số URLLC tập trung ở epoch đầu burst (~14 Mbit/s), không dự báo được; biên an toàn q99 từ RBG trống giảm vi phạm URLLC 7,3 → 4,1% (slow), dưới cả oracle nhưng mMTC xấu (vị trí khối); q95 (biên URLLC 0,3 Mbit/s) cân bằng: 3,1 / 5,3 / 4,4 % — không slice nào xấu hơn oracle quá 1 điểm. Độ nhạy (2026-12-10): eMBB cần σ ≲ 2,5 % để gần oracle (σ 10 % → 27 %); bias +10 % bù được σ 10 % với 3,6 RBG/epoch; kiểm chứng ns-3 khớp eMBB/URLLC |
| RQ5 | Có cần mô hình phức tạp (LSTM...) hay mô hình đơn giản là đủ? | ⬜ |

## Chi tiết

### ✅ Môi trường
- [x] ns-3.48 + 5G-LENA v5.1, hai cây build: optimized (`ns-3.48`) và debug có test (`ns-3.48-debug`)
- [x] Test baseline: 465/465 suite PASS (gồm 107 suite nr); ví dụ nr 78 PASS / 1 SKIP
- [x] Giới hạn RAM khi build (systemd-run, -j3) — ghi trong `CLAUDE.md`

### ✅ Module `nr-slicing`
- [x] `NrMacSchedulerOfdmaSlicedPf`: PF trong từng khối RBG theo quota, trace `SliceAllocation`
- [x] `TracePoissonClient`: Poisson với tốc độ thay đổi theo epoch
- [x] Kiểm chứng quota (`slicing-quota-validation`): PASS, 0 slot vượt quota, thông lượng 0,51/0,29/0,20 → 0,20/0,29/0,51

### ✅ Kịch bản chính `slicing-scenario`
- [x] 1 gNB, 4 eMBB + 4 URLLC + 10 mMTC UE, 53 RBG, epoch 1 s
- [x] Đầu ra theo epoch × slice (`*_epochs.csv`) và theo UE (`*_ues.csv`)
- [x] Bộ sinh trace `tools/traffic_trace.py` (tuần hoàn + đột biến + AR(1))
- [x] Smoke test 20 epoch (static 50/30/20)
- [x] Quyết định HARQ ban đầu: giữ mặc định 5G-LENA (BLER 10–19%, ~26% slot bị HARQ chiếm) — thay đổi 2026-11-03: HARQ trong khối slice

### ✅ Tuần 1
- [x] **Đo r_i / mô hình dung lượng bão hòa** `tput = a + b·x` cho từng seed (`results/ri/ri_model.csv`, đo lại lần 3 ngày 2026-10-14 với CSI-RS + CSI-IM, seed 1–7, 126 lần chạy)
  - Dung lượng bão hòa ở 20 RBG (Mbit/s): eMBB 23–27, URLLC 18–24, mMTC 14–20 — cao hơn 15–60% so với cấu hình CQI băng rộng ban đầu
- [x] **Sửa link adaptation** (2026-10-14) — nguyên nhân gốc của NACK lớn và oracle vi phạm SLA:
  - Lỗi 1: CQI băng rộng + fading chọn lọc tần số → MCS quá cao, NACK 10–45% → dùng CQI băng con 4 PRB, chọn MCS theo băng con được cấp
  - Lỗi 2: CSI tính từ PDSCH coi PDSCH của UE khác cùng cell là nhiễu → MCS sụt 23 → 10 khi tải cao → dùng CSI-RS + CSI-IM
  - Kết quả: NACK 0–3%, MCS ổn định ~24–28, URLLC p99 2,5–6 ms (trước: 59 ms – >1 s)
- [x] **Dung lượng theo SLA** c(x) (`tools/measure_sla_capacity.py`, 7 seed × 17 quota = 119 lần chạy, thang tải 0,3–1,2 × dung lượng bão hòa, tiêu chí chặt: không epoch nào vi phạm)
  - Ở quota 20 RBG: eMBB 20,7–27,2 Mbit/s; mMTC (10 RBG) 6,7–8,9; URLLC (10 RBG) 8,4–10,6 ở seed tốt
  - c(x) không đơn điệu theo quota do HARQ chiếm trọn slot → làm mượt bằng hồi quy đơn điệu (isotonic) trong `allocation.py`
- [x] **Chọn bộ seed chính: 1, 2, 3, 5, 6** (tiêu chí: URLLC đạt SLA khi tải nhẹ). Seed 4 = trường hợp biên (UE URLLC xa 77–99 m, URLLC chững ~4 Mbit/s), báo cáo riêng; seed 7 bỏ
- [x] **Chỉnh lưu lượng** (theo dung lượng SLA): eMBB 26, URLLC 5 (+ burst 10–14), mMTC 4,5 Mbit/s
  - Tải trung bình / cell: 68 / 72 / 83 / 66 / 64% (seed 1/2/3/5/6); epoch quá tải: 1 / 4,5 / 29 / 0 / 0% (trung bình ~7%, chỉ ở đỉnh)
- [x] Công cụ: `allocation.py`, `sla.py`, `calibrate_traffic.py`, `run_experiment.py`, `analyze.py`, `measure_sla_capacity.py`; thống kê theo UE × epoch (`*_ue_epochs.csv`, `rlc_drops`)
- [x] **Chạy oracle và baseline static** (2026-10-25, 5 seed × 600 epoch mỗi chính sách, 10 tiến trình song song, ~4–4,7 giờ). Kết quả: `results/experiments/summary.txt`, `summary.csv`, `summary_per_seed.csv`
  - Tỉ lệ epoch vi phạm SLA (trung bình 5 seed, ± CI 95%):

    | Slice | Static: tổng | Static: epoch không quá tải | Static: epoch quá tải | Oracle: tổng | Oracle: epoch không quá tải | Oracle: epoch quá tải |
    |---|---|---|---|---|---|---|
    | eMBB | 15,3% ± 6,7 | 10,6% | 88% | 29,6% ± 23,8 | 29,0% | 67% |
    | URLLC | 8,9% ± 3,8 | 7,4% | 70% | 32,0% ± 33,2 | 31,8% | 73% |
    | mMTC | 0,6% ± 1,6 | 0,6% | 0% | 22,0% ± 20,4 | 22,3% | 51% |

  - Quota / RBG dùng trung bình: static 26/15/10 → dùng 19,3/5,7/6,0; oracle 22,6/7,5/6,7 → dùng 19,3/5,8/5,6
  - RBG bỏ trống mỗi slot: static 21,9; oracle 22,3 (phân chia cứng, phần quota dư không cho slice khác mượn)
  - NACK ≤ 1,7% ở mọi slice (link adaptation mới ổn định cả trong chạy dài)
  - Epoch quá tải: 6,8% (giống nhau vì cùng trace)
- [x] ⛔ **Oracle KHÔNG ĐẠT kiểm chứng (HARQ cũ)** — vi phạm ở epoch không quá tải 22–32%, **tệ hơn static**. Đã biết:
  - Thiếu tài nguyên toàn slice, không phải lỗi của 1 UE: ví dụ seed 5 eMBB, cả 4 UE đều mất ~11% gói (RLC bỏ gói theo PDB), trễ max ~230 ms; với static: mất 0,3–0,5%, trễ max ~7 ms
  - Chênh lệch lớn giữa các seed: seed 5 tệ nhất (eMBB 61%, URLLC 74%), seed 2/6 tốt nhất (eMBB ~21%, URLLC 8–10%)
  - Dư dung lượng theo mô hình 10–30% vẫn vi phạm 16–37%; vi phạm không phụ thuộc rõ vào việc quota thay đổi giữa hai epoch
  - Giả thuyết cần kiểm tra: (1) dung lượng SLA đo với tải nền danh nghĩa và cửa sổ ngắn (4 epoch/mức) nên lạc quan so với chạy dài; (2) slice nền trong oracle tải cao hơn → nhiều phát lại HARQ chiếm slot hơn; (3) cần hệ số an toàn kappa > 1 với mô hình SLA
- [x] **Nguyên nhân oracle thua static** (2026-11-03): phát lại HARQ của slice có quota hẹp (URLLC/mMTC 5–7 RBG → TB nhỏ 60–200 B, NACK tới 3%) chiếm trọn slot của **mọi** slice. Oracle mất 3–14% slot (seed 5: 14% → eMBB chỉ có dữ liệu mới ở ~1500–1700/2000 slot), static chỉ ~1–2%
- [x] **Sửa scheduler: HARQ trong khối slice** (theo quyết định 2026-11-03): phát lại chỉ dùng RBG trong khối của chính slice, cùng symbol với dữ liệu mới, tính vào quota (`SliceHarqRetx=true`)
  - Trường hợp lỗi (eMBB quota 25, seed 2, tải 27 Mbit/s): slot có dữ liệu mới 1598 → 1999/2000; eMBB mất gói → 0; không assert nào trong bản debug
  - Kiểm chứng quota: PASS ở cả optimized và debug (sửa thêm lỗi cũ gọi `ConfigureCell()` hai lần trong ví dụ kiểm chứng)
  - Kết quả với HARQ cũ lưu ở `results/{ri,sla_capacity,experiments}_harqslot`
- [x] **Đo lại r_i + dung lượng SLA** (seed 1–7) với HARQ mới — xong 2026-11-14 (`results/ri`, `results/sla_capacity`)
  - r_i tuyến tính hơn: R² ≥ 0,997 ở seed chính (HARQ cũ: thấp nhất 0,974); hệ số b của mMTC ổn định 0,86–1,05 Mbit/s/RBG (cũ 0,62–1,04, có chặn a dương vô lý)
  - Dung lượng SLA (tiêu chí nghiêm, 0 epoch vi phạm) tăng mạnh ở quota nhỏ, ví dụ seed 2: URLLC x=5 2,6 → 4,6; mMTC x=5 2,7 → 3,8; eMBB x=35 33,7 → 43,3 Mbit/s
  - c(x) **đơn điệu** ở mọi slice của seed 1, 2, 5, 6 (các chỗ tụt do HARQ đã hết). Còn 1 điểm lõm: seed 3 mMTC x=8, 10 (NACK 7–8% so với 2% ở x=7 → mất gói ~0,5–1% ngay ở tải thấp; nghi do fading chọn lọc tần số ở RBG mới thêm vào khối) — làm mượt isotonic xử lý
  - Seed 4 (URLLC x ≤ 10 không đạt SLA ở mọi tải) và seed 7 (URLLC ~½ các seed khác) vẫn là trường hợp biên như trước
- [x] **Hiệu chỉnh lại lưu lượng** (2026-11-14): tăng ×1,2 → eMBB 31, URLLC 6 (+ burst 12–17), mMTC 5,4 Mbit/s. Tải trung bình 73–82% cell, quá tải 3–7% epoch (trung bình 5%), 98% số epoch quá tải nằm trong burst URLLC
- [x] **Chạy lại oracle + static** (2026-11-14, `results/experiments/summary.txt`, 5 seed × 600 epoch) — **oracle đạt**:

  | Tỉ lệ epoch vi phạm SLA | eMBB | URLLC | mMTC |
  |---|---|---|---|
  | Static — epoch bình thường | 36,4% | 5,7% | 5,0% |
  | Static — epoch quá tải | 75,0% | 94,1% | 1,1% |
  | **Oracle — epoch bình thường** | **1,8%** | **2,6%** | **2,9%** |
  | Oracle — epoch quá tải | 59,4% | 50,0% | 38,9% |
  | (Oracle trước khi sửa HARQ — bình thường) | 29,0% | 31,8% | 22,3% |

  - Oracle dùng ít tài nguyên hơn: 15,9 RBG/slot bỏ trống so với 17,6 của static. Quota thay đổi trung bình 1,07 RBG/epoch
  - Static (50/30/20) thiếu nặng cho eMBB với lưu lượng mới (vi phạm 38%), thừa cho URLLC (dùng 6,7/15 RBG); seed 1 mMTC vi phạm 24% ở static
  - Còn lại ở oracle: seed 1 mMTC 10,8%, seed 2 URLLC 8,2%, seed 6 eMBB 7,8% — cần xem có phải do điểm biên của c(x) không
- [x] **Baseline static (RQ1) — kết quả sơ bộ:** static vừa **lãng phí** (~22 RBG/slot bỏ trống; URLLC dùng 5,7/15 RBG) vừa **thiếu ở đỉnh tải** (eMBB vi phạm 88% epoch quá tải). Vi phạm chủ yếu dồn vào đỉnh eMBB và burst URLLC
- [ ] (tùy chọn) Chạy lại kiểm chứng quota với cấu hình link adaptation mới

### 🔄 Tuần 2 trở đi
- [x] Hàm phân bổ chung: x_req = quota nhỏ nhất có dung lượng SLA c(x) ≥ λ (`SlaCapacityModel.demand`); quá tải → giữ x_min, chia phần còn lại theo nhu cầu
- [x] Chính sách reactive (giữ giá trị đo của epoch trước) và predictive (ARIMA) trong `run_experiment.py --policy reactive|predictive`; đọc lưu lượng đo được từ lần chạy static cùng kịch bản; epoch 0 dùng quota static
- [x] **Hai kịch bản lưu lượng** (quyết định 2026-11-16): `slow` = cấu hình hiện tại (chu kỳ 300 epoch); `fast` = như trên nhưng chu kỳ 60 epoch (`traffic_trace.SCENARIOS`, `--scenario`). Mức quá tải như nhau (~5,5% epoch) nên không cần hiệu chỉnh lại. Ở `fast`, ARIMA giảm MAE eMBB 20% so với naive (1,05 → 0,83 Mbit/s); EMA/Holt/MA tệ hơn naive
- [x] **Chạy mô phỏng tuần 2** — xong 2026-11-18 (`results/experiments/summary_week2.txt`, `results/experiments_fast/summary.txt`)
  - **Đợt 1 xong (2026-11-17)**, kịch bản slow, tỉ lệ epoch vi phạm (toàn bộ / epoch bình thường):

    | | eMBB | URLLC | mMTC | RBG bỏ trống/slot | Δquota/epoch |
    |---|---|---|---|---|---|
    | Static | 38,3 / 36,4% | 10,2 / 5,7% | 4,9 / 5,0% | 17,6 | 0 |
    | **Reactive** | **5,2 / 3,0%** | **7,2 / 3,9%** | **6,4 / 5,1%** | 16,0 | 1,40 |
    | Predictive (ARIMA) | 5,6 / 4,0% | 8,5 / 4,4% | 4,6 / 3,4% | 16,0 | 1,12 |
    | Oracle | 4,7 / 1,8% | 5,1 / 2,6% | 4,5 / 2,9% | 15,9 | 1,07 |

  - **Đợt 2 xong (2026-11-17 ~22h)**: slow predictive (dòng ARIMA ở bảng trên) — **không hơn reactive một cách có ý nghĩa** (eMBB 5,6 vs 5,2%, CI ±3%), URLLC tệ hơn (8,5 vs 7,2%: ARIMA phản ứng quá mức sau burst, đúng như phân tích dự báo), mMTC tốt hơn (4,6 vs 6,4%: làm mượt nhiễu đo), quota ổn định hơn (Δ 1,12 vs 1,40 RBG/epoch). Fast oracle: eMBB 6,0 / 1,7%, URLLC 5,6 / 2,1%, mMTC 4,2 / 2,3%
  - **Đợt 3 xong (2026-11-18), kịch bản fast** (chu kỳ 60 epoch), vi phạm toàn bộ / epoch bình thường:

    | | eMBB | URLLC | mMTC | RBG bỏ trống/slot | Δquota/epoch |
    |---|---|---|---|---|---|
    | Static | 38,3 / 35,2% | 10,1 / 5,2% | 5,1 / 5,2% | 17,6 | 0 |
    | Reactive | 18,0 / 14,8% | 7,3 / 3,4% | 6,1 / 4,5% | 16,1 | 1,63 |
    | **Predictive (ARIMA)** | **8,9 / 5,8%** | 9,5 / 4,6% | 5,0 / 3,5% | 16,0 | 1,63 |
    | Oracle | 6,0 / 1,7% | 5,6 / 2,1% | 4,2 / 2,3% | 15,9 | 1,44 |

  - **RQ3: khi lưu lượng biến đổi nhanh, dự báo giúp rõ cho eMBB**: vi phạm giảm một nửa (18,0 → 8,9%), tốt hơn ở 4/5 seed (seed 3 ngang). Hiệu theo cặp seed: 9,1 ± 9,2 điểm % (CI 95%, 5 seed — vừa chạm 0; cần thêm seed để chắc). Reactive tụt mạnh ở slow → fast (5,2 → 18,0%) vì luôn trễ 1 epoch ở sườn lên của chu kỳ
  - URLLC: predictive vẫn tệ hơn reactive ở cả hai kịch bản (ARIMA phản ứng quá mức sau burst) → nên dùng bộ dự báo riêng cho từng slice (naive cho URLLC)
- [x] **Bộ dự báo theo slice `hybrid`** (2026-11-30): ARIMA cho eMBB/mMTC, giữ giá trị cũ cho URLLC (`--forecaster hybrid`, tag `predictive-hybrid`). Offline tốt nhất ở cả hai kịch bản (URLLC MAE 0,75 → 0,55 Mbit/s so với ARIMA; eMBB fast 1,05 → 0,84 so với naive)
- [x] **Mô phỏng predictive-hybrid** slow + fast (2026-12-01, `results/experiments*/summary_hybrid.txt`). Tỉ lệ vi phạm (mọi epoch, 5 seed) eMBB / URLLC / mMTC:
  - slow: hybrid 6,4 / 7,3 / 5,8 % — predictive (ARIMA) 5,6 / 8,5 / 4,6 — reactive 5,2 / 7,2 / 6,4 — oracle 4,7 / 5,1 / 4,5
  - fast: hybrid 9,8 / 7,4 / 5,7 % — predictive 8,9 / 9,5 / 5,0 — reactive 18,0 / 7,3 / 6,1 — oracle 6,0 / 5,6 / 4,2
  - URLLC của hybrid ≈ reactive (quota URLLC trùng reactive ở >99 % epoch), tốt hơn ARIMA ~1–2 điểm; eMBB ở fast giữ phần lớn lợi ích của ARIMA so với reactive (9,8 vs 18,0). Hybrid là đánh đổi, không trội hoàn toàn.
  - ⚠️ Nhiễu mô phỏng: quota mMTC của hybrid và predictive giống hệt nhau (≥99,7 % epoch) nhưng vi phạm mMTC vẫn khác tới 5 điểm/seed (seed 3: 4,8 vs 10,3 %) — đổi quota URLLC làm thay đổi bộ lập lịch/luồng ngẫu nhiên chung. Chênh lệch mMTC ~1–2 điểm giữa các chính sách (kể cả predictive vs reactive) **không có ý nghĩa**; cần thêm seed và so sánh ghép cặp.
  - Reactive đã thu hẹp gần hết khoảng cách static → oracle. URLLC: ngoài burst reactive = oracle (2,7%); **ở epoch đầu burst reactive vi phạm 100%** (oracle 28%), các epoch còn lại của burst 46% (oracle 33%) → phần thua oracle gần như toàn bộ do burst onset
- [x] **Dự báo đơn giản** (2026-11-16, `tools/forecast.py`, kết quả `results/forecast/{metrics.csv,summary.txt}`): naive (= đầu vào reactive), MA 3/5/10, EMA 0,3/0,5/0,8, Holt, ARIMA (bậc chọn theo AIC trên trace huấn luyện riêng — seed 101–103 — rồi giữ nguyên tham số khi áp lên seed thử, không fit lại)
  - Đại lượng dự báo: tốc độ λ(t) của trace; quan sát: lưu lượng đo được `gen_bits` của các epoch trước. Lưu lượng sinh ra **không phụ thuộc chính sách** (oracle và static giống hệt từng bit) nên dùng thẳng `gen_bits` của các lần chạy static; mô hình Poisson thay thế cho kết quả gần như trùng
  - Ngoài MAE/RMSE còn đo theo RBG qua hàm chuyển: tỉ lệ epoch cấp thiếu, số RBG thiếu/thừa trung bình
- [x] **Phân tích khả năng dự báo của lưu lượng hiện tại** (5 seed × 600 epoch, dự báo 1 bước):

  | MAE (Mbit/s) | naive | MA5 | EMA 0,8 | Holt | ARIMA |
  |---|---|---|---|---|---|
  | eMBB (31) | 0,74 | 0,92 | 0,70 | 0,72 | 0,70 |
  | URLLC (6) | **0,55** | 1,31 | 0,63 | 1,00 | 0,75 |
  | URLLC — epoch đầu burst | 14,6 | 14,1 | 14,5 | 14,5 | 14,4 |
  | mMTC (5,4) | 0,11 | 0,15 | 0,11 | 0,12 | 0,11 |

  - **Với lưu lượng hiện tại, giữ giá trị cũ (reactive) gần như tối ưu**: mọi bộ dự báo chênh < 0,05 RBG/epoch so với naive. Lý do: chu kỳ 300 epoch quá chậm (thay đổi ≤ 0,26 Mbit/s/epoch, nhỏ hơn nhiễu Poisson ~0,6 Mbit/s của eMBB), AR(1) φ = 0,9 gần bước ngẫu nhiên; dự báo xa hơn (2–5 epoch) cũng vậy
  - **Sai số lớn nhất là thời điểm bắt đầu burst URLLC** (~14,5 Mbit/s với mọi phương pháp): không bộ dự báo nhân quả nào đoán được — đây là chỗ biên an toàn (robust) mới có tác dụng
  - Khi rút chu kỳ xuống 60 / 30 epoch: ARIMA giảm MAE eMBB 20% / 54% so với naive (RBG thiếu 0,39 → 0,32 / 0,66 → 0,34), còn EMA/Holt tệ hơn naive → **độ khó dự báo điều chỉnh được bằng chu kỳ**
  - Với URLLC, naive tốt nhất vì burst có dạng bậc thang; ARIMA/Holt phản ứng quá mức sau burst
- [x] **Chính sách robust predictive** (2026-12-01, `run_experiment.py --policy robust [--quantile q] [--forecaster hybrid]`): quota predictive (hybrid) + biên an toàn = phân vị q của sai số dự báo trên trace huấn luyện (seed 101–103), **chỉ lấy từ RBG đang bỏ trống** (`allocation.allocate_robust`, không bao giờ lấy RBG của slice khác). Sai số URLLC hai đỉnh: phân vị 98 % ≈ 0,5 Mbit/s, 99 % ≈ 14 Mbit/s (= burst onset). Offline (slow, q99): URLLC nhận đủ biên ở 45 % lần burst bắt đầu (lúc đó cell gần quá tải), RBG thiếu ở onset giảm từ ~13 xuống trung vị ~3; RBG trống 12,8 → 1,9/slot
- [x] **Mô phỏng robust q99 + q95**, slow + fast — khởi chạy 2026-12-01 (`results/run_robust.sh`, ~10 giờ) → `results/experiments*/summary_robust.txt`
  - **q99 xong 2026-12-02** (vi phạm mọi epoch eMBB / URLLC / mMTC): slow 3,3 / 4,1 / **18,4** % (hybrid 6,4 / 7,3 / 5,8; oracle 4,7 / 5,1 / 4,5); fast 4,8 / 4,9 / **17,1** % (hybrid 9,8 / 7,4 / 5,7; oracle 6,0 / 5,6 / 4,2). Epoch bình thường: URLLC 0,5 %, eMBB 1,1–1,3 %. RBG trống chỉ giảm 16,0 → 15,7/slot (used), quota URLLC TB 17,8.
  - ⚠️ **mMTC xấu đi do vị trí khối RBG, không do thiếu RBG** (quota mMTC 8,1 ≥ hybrid 7,8): khối xếp eMBB→URLLC→mMTC, biên URLLC đẩy khối mMTC từ RBG ~32–41 lên ~43–51 và làm nó dịch theo từng epoch. Seed 1: NACK 1,2 → 6,1 %, epoch mất gói >1 % 13 → 65 %; seed 2: 3,0 → 7,0 %, 5 → 27 %; seed 3 không bị (0 %). Static (mMTC cố định ở 41–51, 10 RBG) seed 1 cũng mất gói 24 % → đầu trên dải tần là vùng fading của UE mMTC seed 1. Mô hình c(x) không tính vị trí khối.
  - **Phân tích vị trí khối mMTC (2026-12-02, `tools/block_position.py` → `results/block_position/`)**, gộp mọi chính sách, slow+fast, chỉ xét quota mMTC 7–9 RBG (khử độ rộng khối): tỉ lệ epoch vi phạm theo RBG cuối của khối
    - seed 1: ≤ 43 → 0–2 %, 44–47 → 14 %, **48–50 → 55 %, 51–52 → 91 %**; seed 2: ≤ 50 → 0–2 %, **51–52 → 52 %**; seed 3 ngược lại: **36–39 → 23 %**, 40–47 → 4–6 %, ≥ 48 → 0–1 %; seed 5, 6: 0 % ở mọi vị trí (heatmap `results/block_position/heatmap.png`, `tools/plot_block_position.py`). Vi phạm mMTC = 100 % do mất gói.
    - Cơ chế: 1–2 UE mMTC ở xa có kênh fading chọn lọc tần số. Seed 1 UE 12, 15 (91–95 m): MCS 18 → 13–14 khi khối lên RBG ≥ 48, mất gói 0 → 18–20 %; seed 2 UE 16: NACK 5 → 59 % ở RBG 51–53; seed 3 UE 9: NACK 18–29 %, mất gói 2–4 % ở RBG 40–48.
    - Khối **dịch chuyển** giữa các epoch không làm xấu hơn (epoch vừa dịch có tỉ lệ vi phạm thấp hơn hoặc bằng) → nguyên nhân là **vị trí**, không phải CQI cũ.
    - Hệ quả: với bố trí khối eMBB→URLLC→mMTC, vị trí mMTC phụ thuộc quota của **slice khác**; chính sách nào lấp đầy dải tần (static 41–51, robust q99 ~43–51) đẩy mMTC lên đầu trên → so sánh mMTC giữa các chính sách bị nhiễu bởi vị trí, kết quả phụ thuộc may rủi của seed.
    - Hướng xử lý: (A) neo vị trí slice (eMBB đầu dưới, mMTC đầu trên, RBG trống ở giữa) → vị trí mỗi slice chỉ phụ thuộc quota của chính nó; cần sửa scheduler, đo lại c(x), chạy lại mọi chính sách. (B) giữ nguyên, báo cáo như hạn chế của phân chia cứng, so sánh mMTC theo cặp / trên seed không bị ảnh hưởng. (C) chọn vị trí khối theo kênh (ngoài phạm vi). Đề xuất: B cho luận văn chính, A làm thí nghiệm kiểm chứng nếu còn thời gian — **chưa quyết định**
  - **q95 xong 2026-12-09** (biên slow: eMBB 1,42, URLLC 0,31, mMTC 0,22 Mbit/s — q95 không chạm đuôi burst của sai số URLLC): slow 3,1 / 5,3 / 4,4 %, fast 4,7 / 6,0 / 3,7 %. Quota URLLC TB 8,6 (q99: 17,8) → khối mMTC không bị đẩy lên đầu trên: mMTC seed 1 / 2 slow 12 / 7,5 % (q99: 65 / 27 %). URLLC epoch bình thường 1,9 % (q99 0,5 %). → **q95 là chính sách cân bằng nhất**; q99 vs q95 = đánh đổi bảo vệ URLLC lúc burst ↔ mMTC, và là bằng chứng trực tiếp cho cơ chế vị trí khối. 7 lần chạy cuối dùng 3 tiến trình song song, máy không sập (CPU ≤ 64 °C)
- [x] Phân tích độ nhạy theo sai số dự báo (2026-12-10) — `tools/sensitivity.py`, kết quả `results/sensitivity/`
  - Cách làm: dự báo tổng hợp λ·(1 + bias + σ·z) → `allocate` → **mô hình thay thế** (P(vi phạm) thực nghiệm theo slice, bin biên dung lượng c(quota)/λ − 1, seed, vị trí cuối khối mMTC, backlog mang sang) học từ mọi lần chạy ns-3 đã có. Kiểm tra bỏ-một-chính-sách: MAE 1,0 điểm %, lớn nhất 3,5.
  - Vi phạm theo σ (slow, không bias, eMBB / URLLC): σ 0 → 5,3 / 4,9 %; 2,5 % → 7,0 / 5,4; 5 % → 13,3 / 7,8; 10 % → 26,8 / 14,8; 20 % → 38,8 / 26,6; 40 % → 44,8 / 37,1. Fast gần như giống hệt. → hàm chuyển không có dư địa nên eMBB rất nhạy; **muốn gần oracle cần σ ≲ 2,5 %**, cỡ nhiễu đo Poisson (~1,9 %).
  - Bộ dự báo thật: σ eMBB 3,2–4,5 % (σ tương đương 0–3 %); URLLC σ 31–35 % nhưng trung vị |e| 1,8–4,4 % (sai số đuôi do burst), σ tương đương 4–6 %.
  - Bù bằng bias (thổi phồng dự báo) để eMBB + URLLC không xấu hơn σ = 0 quá 1 điểm: σ ≤ 5 % cần +5 % (1,9 RBG thừa/epoch); 10 % → +10 % (3,6 RBG); 15 % → +20 % (6,1); 20 % → +30 / +40 % (8,1 / 9,6); σ ≥ 30 % không bias nào đủ (hết RBG).
  - **Kiểm chứng ns-3** (slow, 5 seed, cùng chuỗi sai số rep 0), eMBB / mMTC / URLLC: σ10 ns-3 26,9 / 10,9 / 14,7 vs mô hình thay thế 27,7 / 5,5 / 14,7; σ10 b+10 ns-3 5,1 / 6,8 / 6,0 vs 6,5 / 6,1 / 5,4. → eMBB và URLLC khớp trong 1,4 điểm. **mMTC σ10 lệch 5,4 điểm**: theo seed ns-3 21 / 11 / 17 % ở seed 1 / 2 / 3 (mô hình 12 / 8 / 6). Nguyên nhân (đính chính 2026-12-11, tách theo epoch): 8,4 trong 10,9 điểm đến từ epoch mMTC **bị cấp thiếu** (23 % số epoch, vi phạm 24 %) hoặc còn backlog (25 %, vi phạm 11 %); vị trí khối gần như không đổi so với oracle (vi phạm kỳ vọng chỉ theo vị trí 4,2 vs 3,8 %). Mô hình đoán thấp vì dữ liệu học chỉ có 5 % epoch mMTC thiếu → kết luận "mMTC không nhạy với σ" của mô hình thay thế **không đúng**. Hình `viol_vs_sigma.png` có điểm ◆ ns-3.
- [ ] 🔄 **Thêm seed 8–12** (bắt đầu 2026-12-11) — lý do: CI 95 % theo cặp 5 seed, fast eMBB predictive − reactive = −9,1 ± 9,3 điểm, chưa có ý nghĩa thống kê
  - Bước 1: đo r_i và c(x) (`results/run_new_seeds.sh`, log ở `results/new_seeds/`). Bước 2: kịch bản fast, 6 chính sách
  - Tiêu chí sàng lọc, chốt trước khi có số của seed mới: (1) URLLC đạt SLA ở mức tải thấp nhất với mọi quota (loại seed 4); (2) c_URLLC(10 RBG) ≥ 5 Mbit/s = tải URLLC trung bình (loại seed 7: 4,81). Áp lên seed 1–7 cho đúng bộ 1, 2, 3, 5, 6
  - **Bước 1 xong 2026-12-12** (22:17 → 08:27, 175 lần chạy, 3 song song, không lỗi): **cả 5 seed đạt**; số liệu seed 1–7 không đổi (`results/new_seeds/check.txt`). Tải trung bình / cell 73–92 %; seed 9 và 10 URLLC yếu (c(20) ≈ 12 Mbit/s so với 17–22) → epoch quá tải 21 % và 14 % (seed cũ 3–7 %)
  - Bước 2 bắt đầu 2026-12-12 09:36 (`results/run_new_seeds_fast.sh`, log `results/new_seeds/fast.log`), ~25 giờ
- [ ] 🔄 **RQ5 (thu hẹp): thí nghiệm dự báo offline** (2026-12-12, `tools/rq5_forecast.py`, kết quả `results/rq5/`)
  - Mô hình phức tạp học trên **20 trace** (seed 101–120; ARIMA chỉ 3): AR tuyến tính bậc 20, MLP 2 lớp ẩn (numpy) và **LSTM** 1 lớp, 32 nút (PyTorch CPU, cài 2026-12-12). Kiểm thử seed 1, 2, 3, 5, 6, quan sát = `gen_bits` của static
  - eMBB: MLP giảm MAE so với ARIMA 1 % (slow, 0,697 → 0,687) và **18 % (fast, 0,837 → 0,683)**; LSTM bằng MLP (0,684; slow 0,683); AR20 tuyến tính gần bằng (0,702) → lợi ích đến từ **lịch sử dài hơn** (20 epoch, chu kỳ fast 60), không phải tính phi tuyến. Ước lượng vi phạm eMBB bằng mô hình thay thế: fast 10,0 → 8,5 % (MLP) / 8,7 % (LSTM), slow 7,9 → 6,6 / 7,5 % — nhỏ hơn sai số của mô hình thay thế với bộ dự báo thật (±2–3 điểm) → cần ns-3
  - URLLC: MAE ở epoch đầu burst ~14 Mbit/s với **mọi** bộ dự báo (MLP 14,0, LSTM 14,2, naive 14,5) → đầu burst không dự báo được kể cả với mô hình phức tạp; MLP và LSTM tổng thể kém naive (0,96 / 0,80 vs 0,54)
  - Kiểm chứng ns-3 đã xếp lịch: `predictive-mlphybrid` (MLP cho eMBB/mMTC, giữ giá trị cũ cho URLLC), fast, 10 seed, chạy sau bước 2 (`results/run_rq5_mlp.sh`); LSTM ≈ MLP nên không chạy riêng LSTM trên ns-3
- [ ] Viết luận văn

## Vấn đề mở / bị chặn

- ✅ **CQI băng rộng + fading chọn lọc tần số → NACK lớn** (2026-10-13) — khắc phục 2026-10-14 bằng CQI băng con 4 PRB + CSI-RS/CSI-IM (CLAUDE.md 4e–4g).
- ✅ **CSI dựa trên PDSCH tính nhiễu nội cell giả** (2026-10-14) — chuyển sang CSI-RS + CSI-IM (CLAUDE.md 4g).
- ✅ **Oracle vi phạm SLA nhiều** — khắc phục 2026-11-14: nguyên nhân là HARQ chiếm trọn slot; sau khi sửa scheduler, đo lại dung lượng và hiệu chỉnh lưu lượng, oracle vi phạm 1,8/2,6/2,9% ở epoch bình thường. Chi tiết: lần 1 (2026-10-13, mô hình backlog): eMBB 53%, URLLC 35%, mMTC 13% ở epoch không quá tải; lần 2 (2026-10-25, mô hình SLA + link adaptation mới): eMBB 29%, URLLC 32%, mMTC 22% — vẫn tệ hơn static. Hàm chuyển lưu lượng → RBG chưa đủ tin cậy; phải sửa trước khi làm reactive/predictive.
- ⚠️ **Hạn chế cần nêu trong luận văn:**
  - Bỏ kẹp CQI băng con [-1,+2] của 3GPP (CLAUDE.md 4f)
  - Kênh tĩnh, UE đứng yên → kết quả phụ thuộc mạnh vào vị trí UE (seed); seed 4 là trường hợp biên
  - Một số UE mMTC/URLLC bị cấp MCS 0 do CQI cũ (ProjectIdea 6.1)
- ⛔ **Máy sập khi chạy mô phỏng dài** (3 lần, 2026-12-01 22h55, 2026-12-02 ~9h00 và 12h44): treo cứng, thấy "Bus error" và `Failed to write entry to /var/log/journal`. Nhiệt độ (CPU ≤ 70 °C) và RAM (còn 5,6 GB) bình thường theo `results/health.log`; ổ NVMe khỏe. **Nghi ổ Netac SSD 128 GB (sdb, chứa Ubuntu)** hoặc dây/cổng SATA — ổ này từng làm sập Windows. Đã sao lưu toàn bộ dự án + `results/` sang ổ WD (`/media/qminh/New Volume/ubuntu-backup-2026-12-02/`) và push code lên GitHub. Cần: `sudo smartctl -a /dev/sdb`, thử dây/cổng SATA khác, hoặc cài lại Ubuntu sang ổ khác. Chưa chạy tiếp mô phỏng.
- ⚠️ **Vị trí khối RBG ảnh hưởng kết quả mMTC** (2026-12-02) — xem mục robust; cần nêu trong luận văn và quyết định hướng A/B.
- ✅ Git: repo `kamevric1337/AdaptiveNetworkSlicing` (SSH), commit mới nhất 2026-12-02. `results/` không lên git (`.gitignore`) — sao lưu riêng.

## Nhật ký

| Ngày | Việc đã làm |
|---|---|
| 2026-12-10 | Phân tích độ nhạy theo sai số dự báo (`tools/sensitivity.py`, chính sách `synthetic`): eMBB cần σ ≲ 2,5 % để gần oracle, σ 10 % → 27 % vi phạm; bù bằng bias +10 % tốn 3,6 RBG/epoch. Kiểm chứng ns-3 10 lần chạy: eMBB/URLLC khớp mô hình thay thế (≤ 1,4 điểm), mMTC σ10 cao hơn dự đoán 5,4 điểm (mMTC bị cấp thiếu, mô hình ít mẫu vùng này) |
| 2026-12-09 | Robust q95 xong 10/10 (3 tiến trình song song, máy ổn định): slow 3,1 / 5,3 / 4,4 %, fast 4,7 / 6,0 / 3,7 % — cân bằng nhất; mMTC không xấu vì quota URLLC nhỏ, không đẩy khối mMTC lên vùng fading |
| 2026-12-03 | Đổi tên đề tài (GVHD đồng ý) thành "When Does Forecasting Pay Off? Elastic and Predictive Network Slicing under Dynamic Traffic Demand": kết quả cho thấy dự báo chỉ có ích có điều kiện (kịch bản nhanh), sai số chính ở đầu đột biến xử lý bằng dự phòng; phạm vi, mô hình và số liệu giữ nguyên. Viết bản thảo báo cáo `BaoCao_draft.pdf` (Phụ lục A: lý do đổi tên) |
| 2026-12-02 | Robust q99 xong (URLLC/eMBB tốt hơn oracle, mMTC xấu); máy sập 3 lần — nghi ổ Netac (sdb), sao lưu sang ổ WD + push GitHub; phân tích vị trí khối mMTC: vi phạm phụ thuộc vị trí khối theo seed (seed 1 RBG 51–52: 91 %), vẽ heatmap; cập nhật PROGRESS.md (tóm tắt cho slide) |
| 2026-12-01 | Kết quả predictive-hybrid: URLLC ≈ reactive, eMBB fast gần ARIMA; phát hiện nhiễu liên-slice ~5 điểm/seed ở mMTC → cần thêm seed |
| 2026-12-01 | Thêm chính sách robust (biên theo phân vị sai số, chỉ dùng RBG trống); chạy q99/q95 cho 2 kịch bản |
| 2026-11-30 | Thêm bộ dự báo theo slice (hybrid: ARIMA eMBB/mMTC, naive URLLC); chạy mô phỏng predictive-hybrid cho 2 kịch bản |
| 2026-11-18 | Xong mô phỏng tuần 2. Slow: reactive ≈ predictive ≈ oracle (eMBB 5,2/5,6/4,7%). Fast: predictive giảm vi phạm eMBB một nửa so với reactive (18,0 → 8,9%); URLLC predictive tệ hơn reactive ở cả hai |
| 2026-11-16 | Tuần 2: bộ dự báo (naive, MA, EMA, Holt, ARIMA) + đánh giá theo RBG. Với lưu lượng hiện tại naive gần tối ưu; sai số chính là lúc burst URLLC bắt đầu; chu kỳ ngắn (30–60 epoch) mới làm ARIMA hơn naive rõ → chọn 2 kịch bản slow/fast; cài reactive + predictive (ARIMA); chạy mô phỏng (~15 giờ) |
| 2026-11-14 | Đo lại xong với HARQ trong khối slice: r_i tuyến tính hơn, c(x) đơn điệu và cao hơn ở quota nhỏ. Hiệu chỉnh lưu lượng 31/6(+12–17)/5,4 Mbit/s; chạy lại oracle + static: **oracle đạt** (vi phạm 1,8/2,6/2,9% ở epoch bình thường so với static 36/6/5%) |
| 2026-11-03 | Tìm ra nguyên nhân oracle thua static (HARQ của slice quota hẹp chặn slot mọi slice); sửa scheduler: HARQ trong khối slice, kiểm chứng quota PASS; đo lại r_i + dung lượng SLA |
| 2026-10-28 | Phân tích oracle vs static (5 seed × 600 epoch): static vi phạm eMBB 15%, URLLC 9%, mMTC 0,6%, 22 RBG bỏ trống/slot; oracle vi phạm 30/32/22% → kiểm chứng oracle không đạt, đang tìm nguyên nhân |
| 2026-10-25 | Chạy lại oracle và baseline static song song (10 tiến trình) |
| 2026-10-14 | Oracle (mô hình SLA, lưu lượng mới) khởi chạy rồi tạm dừng do tắt máy — cần chạy lại `results/run_oracle.sh` |
| 2026-10-14 | Đo lại lần 2 xong (CSI-RS + CSI-IM): dung lượng SLA tăng rõ ở cả 3 slice. Chọn seed chính 1, 2, 3, 5, 6 (seed 4 trường hợp biên, bỏ seed 7). Mô hình dung lượng làm mượt isotonic (điểm lõm do HARQ chiếm trọn slot). Hiệu chỉnh lưu lượng 26/5(+10–14)/4,5 Mbps. Chạy oracle |
| 2026-10-14 | Đo lại xong nhưng lộ lỗi CSI dựa trên PDSCH (nhiễu nội cell giả → MCS sụt khi tải cao); chuyển sang CSI-RS + CSI-IM, thử nghiệm: MCS ổn định, URLLC p99 3–6 ms; đo lại lần 2 |
| 2026-10-14 | Tìm ra CQI băng rộng là gốc của NACK lớn; chuyển sang CSI-RS + CQI băng con; đo lại r_i và dung lượng SLA cho seed 1–7 |
| 2026-10-13 | Đo dung lượng SLA (CQI băng rộng); seed 4 URLLC không khả thi |
| 2026-10-13 | Hiệu chỉnh lưu lượng (eMBB 20/URLLC 4/mMTC 3 Mbps); kiểm chứng oracle không đạt SLA → cần mô hình dung lượng theo SLA |
| 2026-10-13 | Đo r_i 5 seed, chọn mô hình dung lượng riêng theo seed; tạo PROGRESS.md và README.md |
| trước đó | Cài môi trường; viết lại toàn bộ mã; scheduler theo slice + kiểm chứng; kịch bản chính; bộ sinh trace; quyết định HARQ |
