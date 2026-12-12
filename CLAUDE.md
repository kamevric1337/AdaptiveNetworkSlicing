# CLAUDE.md

Hướng dẫn cho Claude Code khi làm việc với dự án này. Tài liệu gốc mô tả đề tài: `ProjectIdea.txt` (đọc khi cần chi tiết hoặc lý do đằng sau một quyết định).

## Đề tài

**When Does Forecasting Pay Off? Elastic and Predictive Network Slicing under Dynamic Traffic Demand** (tên ban đầu, đổi ngày 2026-12-03: *Elastic and Predictive Network Slicing under Dynamic Traffic Demand*) — luận văn về phân bổ tài nguyên vô tuyến (RBG) cho 3 slice 5G (eMBB, URLLC, mMTC) tại một gNB khi lưu lượng thay đổi theo thời gian. So sánh 4 chính sách: **Static**, **Reactive**, **Predictive**, **Robust predictive**. Đánh giá hoàn toàn bằng mô phỏng **ns-3.48 + 5G-LENA v5.1** (module `nr`).

Câu hỏi nghiên cứu: RQ1 (tác động biến động lên static), RQ2 (reactive), RQ3 (predictive có tốt hơn không), RQ4 (sai số dự báo chấp nhận được), RQ5 (mô hình đơn giản có đủ không, hay cần LSTM...).

## Môi trường trên máy này

Ubuntu 24.04, 12 nhân, **7,8 GB RAM** (swap 4 GB), g++ 13.3, CMake 3.28, Ninja. Máy được cài mới ngày 2026-10-12. Mã scheduler có quota, scenario và script Python của các tuần trước **chưa có trên máy này** và cần viết lại hoặc đưa vào.

| Thành phần | Đường dẫn |
|---|---|
| Cây chính, bản **optimized** (chạy thí nghiệm, không biên dịch tests) | `~/Projects/ns-3.48/` (ns-3 tag `ns-3.48`) |
| 5G-LENA v5.1 | `~/Projects/ns-3.48/contrib/nr/` (tag `v5.1`) |
| Cây **debug** (tìm lỗi, chạy test suite) | `~/Projects/ns-3.48-debug/`. Trong đó `contrib/nr` là **symlink** về cây chính |
| Python venv | `~/Projects/.venv/` (numpy, pandas, scipy, statsmodels, matplotlib, seaborn, jupyterlab, pyyaml, tqdm) |

Phải dùng hai cây riêng vì `./ns3` và `test.py` chỉ đọc một file `.lock-ns3_linux_build` ở thư mục gốc, nên một cây không giữ được hai profile cùng lúc. **Mọi module tự viết đặt trong `ns-3.48/contrib/` và symlink sang `ns-3.48-debug/contrib/`**, để sửa ở một chỗ là cả hai bản build đều nhận.

## ⚠️ Giới hạn RAM khi build (quan trọng)

systemd-oomd đã **kill cả terminal chứa Claude Code** khi build với `-j4` hoặc khi chạy hai build song song (`./ns3 run` mặc định dùng hết 12 nhân). Các quy tắc sau là bắt buộc:
- **Không bao giờ chạy hai build cùng lúc.** Khi một build đang chạy, không gọi `./ns3 build` hay `./ns3 run` trong cùng cây đó.
- Build dài thì chạy trong unit systemd có giới hạn bộ nhớ, ghi log ra file, rồi kiểm tra log và các file output trên đĩa:
  ```
  systemd-run --user --unit=ns3-build --collect -p MemoryHigh=3500M -p MemoryMax=5G \
    --working-directory=$HOME/Projects/ns-3.48 bash -c '(time ./ns3 build -j 3) > build.log 2>&1; echo EXIT=$? >> build.log'
  ```
- Build nhỏ, chỉ vài file, thì có thể dùng `./ns3 build -j 3` trực tiếp.
- Kiểm tra build xong bằng nội dung log (`[N/N]`, `EXIT=0`, không có `FAILED`). Không tin vào thông báo của các task chạy nền.

## Cấu trúc mã & lệnh

- Build: `cd ~/Projects/ns-3.48 && ./ns3 build -j 3`. Cây debug làm tương tự (profile đã được configure sẵn).
  - Configure lại optimized: `./ns3 configure --build-profile=optimized --enable-examples --disable-tests`
  - Configure lại debug: `./ns3 configure --build-profile=debug --enable-examples --enable-tests`
- Chạy (đã build sẵn): `./ns3 run --no-build "<program> --arg=..."`, hoặc gọi thẳng binary trong `build/.../ns3.48-<name>-optimized`. Chạy từ thư mục output riêng, vì nhiều ví dụ ghi file vào thư mục hiện hành.
- Kiểm tra nhanh: `build/contrib/nr/examples/ns3.48-cttc-nr-demo-optimized` chạy khoảng 3 giây, cho thông lượng trung bình khoảng 56 Mbps.
- Test suite (bản debug): `cd ~/Projects/ns-3.48-debug && ./test.py -n --jobs 6`. Có 1002 mục và chạy hơn 2 giờ ở bản debug (`nr-test-csi` riêng đã khoảng 1 giờ). Chạy một suite: `./test.py -n -s <suite>`.
  - **Mốc tham chiếu (2026-10-13):** 465/465 suite PASS, gồm 107 suite nr. 4 suite performance bị test.py bỏ qua theo mặc định. 255 ví dụ core/wifi PASS; phần ví dụ còn lại (wifi…) chưa chạy vì máy tắt giữa chừng.
  - Ví dụ nr: `python3 ~/Projects/tools/run_nr_examples.py [out_dir] [jobs]` chạy danh sách trong `contrib/nr/test/examples-to-run.py` bằng bản debug và chạy tiếp được từ chỗ dừng. Kết quả: 78 PASS, 1 SKIP (`gsoc-nr-rl-based-sched` cần ns3-ai), bỏ qua 2 mục `TAKES_FOREVER`.
- Python: `~/Projects/.venv/bin/python`, hoặc `source ~/Projects/.venv/bin/activate`.
- **Module `nr-slicing`** (mã của dự án): `~/Projects/nr-slicing/`, symlink vào `contrib/nr-slicing` của cả hai cây. Module mới hoặc file mới phải chạy lại `./ns3 configure ...` trong từng cây.
  - `model/nr-mac-scheduler-ofdma-sliced-pf.{h,cc}`: lớp `NrMacSchedulerOfdmaSlicedPf` kế thừa `NrMacSchedulerOfdmaPF`. Ghi đè `AssignDLRBG`: với mỗi slice, giới hạn DL notched mask vào khối RBG của slice, gọi PF gốc với các UE của slice, rồi khôi phục mask. API gồm `SetUeSlice(rnti, slice)` và `SetSliceQuotas({...})`; quota mới áp dụng từ slot kế tiếp. Trace `SliceAllocation(Time, quotas, used)` chỉ phát ở slot có DL data mới; `used` gồm cả RBG của phát lại HARQ. **Từ 2026-11-03 ghi đè cả `ScheduleDlHarq`** (thuộc tính `SliceHarqRetx`, mặc định true): phát lại HARQ đặt **trong khối RBG của slice**, cùng symbol với dữ liệu mới, tính vào quota (giữ RBG cũ nếu còn trong khối, nếu không lấy RBG trống thấp nhất của khối, rồi RBG ngoài mọi khối; không vừa thì hoãn sang slot sau). `CreateDlDci` được ghi đè để trừ lại số symbol của phát lại khi có DCI dữ liệu mới phủ chúng (giữ `m_numSymAlloc` đúng). `SliceHarqRetx=false` = mặc định 5G-LENA (phát lại chiếm symbol riêng, chặn cả slot). Mô phỏng dừng nếu có hơn 1 beam, nếu UE không có slice, hoặc nếu tổng quota lớn hơn số RBG.
  - Cấu hình bắt buộc khi dùng: `nrHelper->SetAttribute("NumRbPerRbg", UintegerValue(1))`, vì v5.1 mặc định 4 PRB/RBG và chỉ còn 14 RBG; `BeamformingMethod = QuasiOmniDirectPathBeamforming`; numerology 1. RNTI chỉ có sau khi UE attach, nên gọi `SetUeSlice` bằng `Simulator::Schedule` trước khi app bắt đầu.
  - `examples/slicing-quota-validation.cc`: kiểm chứng mục 5.2. Kết quả 2026-10-13 là PASS, 53 RBG, chia 0,511/0,294/0,195, sau khi đổi quota là 0,196/0,294/0,510, không slot nào vượt quota (cả bản optimized và debug).
- `model/trace-poisson-client.{h,cc}`: ứng dụng UDP sinh gói theo quá trình Poisson với tốc độ cố định trong từng epoch (`SetRateSchedule(origin, epoch, rates)`). Gói mang `SeqTsSizeHeader`, nên `PacketSink` với `EnableSeqTsSizeHeader=true` đo được độ trễ từng gói.
- **Scenario chính** `examples/slicing-scenario.cc` (mục 5.4):
  ```
  build/contrib/nr-slicing/examples/ns3.48-slicing-scenario-optimized --trace=T.csv \
      [--quotaFile=Q.csv | --staticShares=0.5,0.3,0.2] [--numEpochs=N] --outDir=D --tag=X --RngRun=K
  ```
  - Input: `T.csv` = `epoch,embb,urllc,mmtc` (bit/s) và `Q.csv` = `epoch,embb,urllc,mmtc` (số RBG). Slice 0/1/2 = eMBB/URLLC/mMTC. Lưu lượng của slice chia đều cho các UE của slice.
  - Output `X_epochs.csv` (một dòng cho mỗi epoch × slice): `quota_rbg, used_rbg_mean` (trung bình trên **mọi** slot, slot không có dữ liệu mới tính là 0), `sched_slots`, `offered_bps`, `gen_*/rx_*/lost_pkts/delay_*`. Các cột này tính theo **epoch mà gói được tạo** (mục 6.4). `arr_bits` tính theo thời điểm nhận. Ngoài ra có `tb_new, tb_nack, mcs_mean, rlc_drops` (gói RLC của gNB bỏ, tính theo epoch bị bỏ). File `X_ues.csv` ghi vị trí, slice và thông lượng của từng UE. `X_ue_epochs.csv` (mặc định bật, `--ueStats=false` để tắt): mỗi UE × epoch có `gen_pkts, rx_pkts, rlc_drops, delay_mean/max_ms, tb_new, tb_nack, tb_low_mcs (MCS≤2), mcs_mean, tb_bytes`.
  - Mặc định (tự chọn, cần hiệu chỉnh): gói eMBB/URLLC/mMTC 1400/200/100 B, `rlcBuffer` 200 KB/bearer, `txPower` 30 dBm, warmup 0,5 s, drain 1 s (gói chưa tới sau drain tính là mất). Vị trí UE phân bố đều trên vành khuyên 10–100 m và chỉ phụ thuộc `--RngRun`.
  - Hiệu năng: chậm hơn thời gian thực khoảng **5,4 lần** (20 epoch mất khoảng 2 phút), RAM khoảng **75 MB** mỗi lần chạy, nên chạy song song nhiều seed được.
  - Phải gọi `ConfigureCell()` trước khi đọc `GetRbNum()`. Nếu không, cell chỉ được cấu hình lúc attach và `GetRbNum()` trả về 0, làm quota tĩnh thành 0.
- `tools/traffic_trace.py`: sinh trace (dao động chu kỳ + burst không chồng nhau + AR(1)). Mỗi thành phần có RNG riêng theo (seed, slice, thành phần); các cờ `--no-periodic/--no-bursts/--no-ar` để tắt từng thành phần, `--config` nhận JSON ghi đè, `--components` ghi thêm từng thành phần. Ví dụ: `.venv/bin/python tools/traffic_trace.py --epochs 600 --seed 1 -o results/traces/base_s1.csv`.
- `tools/measure_ri.py`: đo r_i. Slice đích được cho tải gấp khoảng 2 lần dung lượng, quota x thuộc {5…30}; hai slice còn lại chạy tải danh nghĩa với quota 20/12/8; 9 epoch, bỏ epoch đầu; 3 seed. Lệnh chạy lại được từ chỗ dừng. Output gồm `results/ri/per_run.csv`, `by_quota.csv`; `tools/plot_ri.py` vẽ ra `results/ri/r_i.png`.
  - **Kết quả (2026-10-13), Mbit/s cho mỗi RBG quota, mọi điểm đều bão hòa:** eMBB **1,13** ± 0,07 (giảm từ 1,30 ở x=5 xuống 1,03 ở x≥25); URLLC **0,86** ± 0,10 (0,98 xuống 0,79); mMTC **0,58** ± 0,02 (0,64 xuống 0,56).
  - r_i **giảm khi x tăng**. Fit tuyến tính `tput = a + b·x` cho b = 0,96/0,76/0,54 và a = 2,0/1,1/0,4 Mbit/s. Tỉ lệ NACK tăng theo x (eMBB 0,4% lên 10%), nên số slot bị phát lại chặn cũng tăng.
  - **Quyết định 2026-10-13: dùng mô hình dung lượng riêng cho từng seed.** Bộ thí nghiệm chính là **seed 1–5** (`--RngRun`), cố định vị trí UE. File `results/ri/ri_model.csv` có các cột `seed, slice, a_bps, b_bps, r2, n, x_min, x_max, r_mean_bps`. Hàm chuyển dùng `x_req = max(x_min, ceil((kappa*lambda - a)/b))`. R² ≥ 0,97 ở 14/15 cặp (seed, slice); riêng URLLC seed 5 R² = 0,935, và URLLC seed 2, 5 cong xuống ở quota lớn. Mô hình chỉ được đo trong khoảng x của từng slice (eMBB 5–30, URLLC 5–25, mMTC 5–20), nên ngoài khoảng đó là ngoại suy. Thêm seed thì chạy `measure_ri.py --seeds ...`, các lần chạy cũ được tự bỏ qua. Biểu đồ ở `results/ri/r_i_per_seed.png`.
  - r_i **phụ thuộc mạnh vào vị trí UE (seed)**, nhất là eMBB và URLLC vì mỗi slice chỉ có 4 UE. Ví dụ URLLC: seed 2 (UE ở 16–77 m) r ≈ 1,1, còn seed 1 và 3 (UE ở 63–98 m) r ≈ 0,7. mMTC (10 UE) ổn định. Thứ tự eMBB > URLLC > mMTC chủ yếu do overhead header với gói 1400/200/100 B; MCS trung bình khoảng 27,9 ở mọi slice.
- `tools/allocation.py`: hàm chuyển dùng chung (`CapacityModel(seed).demand`, `share_cell`, `allocate`). `tools/sla.py`: ngưỡng SLA (một chỗ duy nhất) + `evaluate`. `tools/calibrate_traffic.py`: kiểm tra cấu hình lưu lượng bằng mô hình, không mô phỏng. `tools/run_experiment.py --policy static|oracle`: seed k dùng trace seed k và `--RngRun=k`, kết quả ở `results/experiments/<policy>_s<k>/`. `tools/analyze.py <root> --policies ...`: tỉ lệ vi phạm (tách epoch quá tải/bình thường), CI 95% theo seed, RBG bỏ trống, chi phí thay đổi.
- `tools/measure_sla_capacity.py`: đo **dung lượng theo SLA** c(x) — tải Poisson lớn nhất mà quota x còn giữ SLA (tải slice đích tăng theo 11 bậc 0,3…1,0 × (a+b·x), bước 5% quanh 0,55–0,9, mỗi bậc 6 epoch, bỏ 2 epoch đầu; bậc đạt nếu ≤ 25% epoch vi phạm). Output `results/sla_capacity/{levels,sla_capacity}.csv`.
- Mô phỏng 600 epoch ≈ 90–110 phút khi chạy 5 tiến trình song song; RAM mỗi tiến trình tăng dần tới ~300 MB (giữ mẫu trễ của mọi gói).
- `tools/forecast.py`: bộ dự báo 1 bước (naive, MA, EMA, Holt, ARIMA tham số cố định từ trace huấn luyện seed 101–103) và đánh giá (MAE + RBG thiếu/thừa qua hàm chuyển); `--scenarios` tách theo thành phần lưu lượng. Quan sát = `gen_bits` của lần chạy static (lưu lượng sinh ra không phụ thuộc chính sách), đích = λ(t) của trace. Kết quả `results/forecast/`.
- Chính sách reactive/predictive (2026-11-16): `run_experiment.py --policy reactive|predictive [--forecaster arima|hybrid|<tên trong forecast.py>]` (hybrid = ARIMA cho eMBB/mMTC, naive cho URLLC; tag `predictive-<forecaster>` khi khác arima), `--scenario slow|fast` (`traffic_trace.SCENARIOS`: slow = DEFAULT_CONFIG chu kỳ 300 epoch, kết quả `results/experiments`; fast = chu kỳ 60 epoch, `results/experiments_fast`). Phải chạy static của kịch bản trước (lấy `gen_bits` làm lưu lượng đo được). Epoch 0 dùng quota static. Robust (2026-12-01): `--policy robust [--quantile 0.99] [--forecaster hybrid]`, tag `robust-<forecaster>-q<100q>`; biên = phân vị sai số dự báo trên trace huấn luyện (`forecast.margins`), cộng thêm **chỉ từ RBG bỏ trống** sau khi chia theo dự báo (`allocation.allocate_robust`/`share_spare`).
- Phân tích độ nhạy (2026-12-10): `tools/sensitivity.py [--validate]` — dự báo tổng hợp λ·(1 + bias + σ·z) (`synthetic_loads`, rng `default_rng([seed, 777, slice_idx, rep])`), chấm bằng mô hình thay thế học từ mọi lần chạy ns-3 trong `results/experiments{,_fast}` (khóa `slice, rb, seed, endm, blb`; ô < 30 epoch thì bỏ khóa cuối). Output `results/sensitivity/` (`summary.txt`, `sweep.csv`, `surrogate_check.txt`, hình). Kiểm chứng bằng ns-3: `run_experiment.py --policy synthetic --sigma 0.1 [--bias 0.1]` (tag `synthetic-s10[-b+10]`, dùng rep 0; σ = 0 cho quota trùng oracle); `results/run_synthetic.sh`. Mô hình thay thế đúng cho eMBB/URLLC nhưng **đánh giá thấp mMTC** khi mMTC bị cấp thiếu, vì dữ liệu học có ít epoch như vậy (σ10: 5,5 vs ns-3 10,9 %).
- RQ5 offline (2026-12-12): `tools/rq5_forecast.py` — AR20, MLP numpy (2 lớp ẩn, Adam, dừng sớm) và LSTM PyTorch (1 lớp, 32 nút, 2 luồng) học trên trace 101–120, so với naive/ARIMA/hybrid bằng `forecast.evaluate` và mô hình thay thế. `run_experiment.py --policy predictive --forecaster mlphybrid` (MLP cho eMBB/mMTC, naive cho URLLC; huấn luyện ~12 s mỗi lần gọi, tất định). PyTorch 2.15 CPU cài vào venv 2026-12-12 (không có scikit-learn).

## Kiến trúc chính

- **Hai nhịp thời gian**: scheduler MAC chạy mỗi slot (0,5 ms, μ=1); bộ phân bổ của nghiên cứu chạy mỗi **epoch = 1 s**, đặt quota `x_i(t)` RBG cho slice i. Ràng buộc `Σ x_i(t) ≤ C = 53`.
- **Scheduler có quota (tự viết, C++)**: mỗi slot chia dải RBG thành các khối liền nhau, mỗi slice một khối đúng bằng quota; bên trong khối dùng PF gốc của 5G-LENA. **Phân chia cứng — không cho mượn RBG thừa** (cố ý, để thấy rõ tác động của quyết định phân bổ). Quota mới có hiệu lực ngay.
- **Chính sách được tính bằng Python, đưa vào cùng scenario qua file quota** — không sửa C++ để thêm chính sách mới.
- **Hàm chuyển lưu lượng → RBG dùng chung** cho Reactive/Predictive/Robust; chỉ khác đầu vào:
  `x_req = max(x_min, ceil(kappa * lambda / r_i))`, kappa: eMBB 1.1, URLLC 1.5, mMTC 1.2. Khi tổng > C: bảo đảm `x_min` trước, phần còn lại chia theo tỉ lệ nhu cầu (hoặc theo ưu tiên).
- **Sinh lưu lượng**: trung bình × (1 + biên độ·sin) + burst + nhiễu AR(1); mỗi thành phần bật/tắt độc lập (để điều chỉnh độ khó dự báo cho RQ4/RQ5). Gói đến Poisson, tốc độ đổi mỗi epoch theo trace. Hiện tại (hiệu chỉnh 2026-11-14 theo dung lượng SLA đo lại với HARQ trong khối slice, isotonic): eMBB 31 Mbps, URLLC 6 Mbps (burst thêm 12–17 Mbps), mMTC 5,4 Mbps, lệch pha nhau; tải trung bình 73–82% cell, quá tải 3/6/7/5/5% epoch ở seed 1/2/3/5/6, gần như toàn bộ trong burst URLLC. Trước đó: 26/5(+10–14)/4,5 (2026-10-14, HARQ cũ), 20/4(+8–12)/3 (2026-10-13). Cấu hình gốc ProjectIdea (40/4+10–16/1) làm quá tải 39–87% epoch.

## Cấu hình mô phỏng chuẩn

1 gNB; 4 UE eMBB, 4 UE URLLC, 10 UE mMTC; đứng yên, ngẫu nhiên 10–100 m; 3,5 GHz, 20 MHz, μ=1 (30 kHz), 53 PRB, 1 RBG = 1 PRB; kênh 3GPP UMi; chỉ downlink; scheduler PF; búp quasi-omni.

## SLA (mỗi epoch; vi phạm bất kỳ điều kiện nào = vi phạm)

| Slice | Thông lượng tối thiểu | Độ trễ tối đa | Mất gói tối đa |
|---|---|---|---|
| eMBB | 95% lưu lượng đến | 100 ms (trung bình) | 1% |
| URLLC | 99% lưu lượng đến | 10 ms (p99) | 0,1% |
| mMTC | 90% lưu lượng đến | 1 s (trung bình) | 1% |

Ngưỡng còn có thể hiệu chỉnh — đừng hard-code rải rác, giữ ở một chỗ cấu hình.

## Bẫy đã biết — KHÔNG được quên

1. **"Lưu lượng đến" = lượng dữ liệu THỰC SỰ phát sinh trong epoch**, không phải trung bình lý thuyết của trace. So với trung bình lý thuyết từng khiến URLLC bị tính vi phạm 67% epoch dù không mất gói.
2. **x_min = 5 RBG cho mọi slice.** Quota ≤ 4 RBG làm slice chết hẳn (mất 100%) do vòng lặp CQI hết hạn → MCS 0 → TB quá nhỏ → không cấp → không có CQI mới. Ngưỡng sắc nét, không phụ thuộc số UE hay kích thước gói. Báo CSI-RS định kỳ đã thử, không khắc phục được và làm giảm thông lượng slice khác → chưa dùng.
3. **Phải giữ một búp sóng chung (quasi-omni).** Beam riêng cho từng UE khiến 5G-LENA tách UE theo thời gian thay vì tần số, làm vô nghĩa việc chia PRB. Scheduler có assert dừng mô phỏng nếu vi phạm — không gỡ bỏ kiểm tra này.
4. **(Đã khắc phục 2026-11-03 — xem mô tả scheduler.) Trước đây: phát lại HARQ không bị tính vào quota, và chặn trọn slot của mọi slice** (quyết định giữ ngày 2026-10-13 đã được thay đổi 2026-11-03 sau khi oracle thua static: slice quota hẹp, TB nhỏ, NACK tới 3% → oracle mất 3–14% slot, static ~1–2%). Scheduler OFDMA của 5G-LENA xếp phát lại trước, và mỗi lần phát lại chiếm toàn bộ symbol của lần truyền gốc, tức cả slot. AMC nhắm cứng BLER 10% (`nr-amc.cc:447`). Số đo: BLER eMBB 10%, mMTC 13%, URLLC 19%; khoảng 0,58 NACK/slot; chỉ khoảng 73,5% slot có dữ liệu mới. Khi tắt HARQ (`--ns3::NrMacSchedulerNs3::EnableHarqReTx=false`) thì 99,95% slot có dữ liệu mới. Luôn báo cáo `tb_nack` kèm kết quả. Trace `DlScheduling` chỉ phát cho TB mới (ndi = 1), nên phải đếm phát lại qua `DlHarqFeedback`.
4c. **Mất gói = RLC bỏ gói theo PDB, không phải hàng đợi đầy.** Bearer mặc định là 5QI 9 (PDB 300 ms) và `NrRlcUm::EnablePdcpDiscarding=true`: khi gói đầu hàng đợi của UE đã chờ > 300 ms thì gói mới đến bị bỏ. Đã xác nhận `lost_pkts ≈ rlc_drops`. Vì vậy slice có thể mất gói nhiều trong khi trễ (của gói tới nơi) vẫn thấp — chỉ vài UE bị nghẽn.
4d. **Mô hình dung lượng đo khi backlog (a + b·x) đánh giá dư dung lượng khi tải Poisson** (kiểm chứng oracle 2026-10-13, 5 seed × 600 epoch, `results/experiments_backlog/oracle_s*`): dù cấp quota theo đúng lưu lượng thật với kappa, SLA vẫn vi phạm ở epoch không quá tải — eMBB 53%, URLLC 35%, mMTC 13%. eMBB ở 85–95% dung lượng mô hình đã dùng hết RBG, trễ trung bình 140–180 ms. mMTC ở 5 RBG chỉ mang ~2,2 Mbps (mô hình: 3,0). URLLC p99 nền ~7,5 ms dù dùng ~55% quota, nên SLA p99 10 ms rất sát. Quyết định: thay bằng dung lượng theo SLA (`measure_sla_capacity.py`).
4e. **Nguồn NACK chính là CQI băng rộng + fading chọn lọc tần số** (2026-10-13; đã khắc phục 2026-10-14, xem 4f). Kênh UMi tĩnh, SINR giữa các RB của cùng UE chênh tới ~17 dB. Mặc định `CsiFeedbackFlags=CQI_PDSCH_SISO` chỉ báo CQI băng rộng và `McsCsiSource=WIDEBAND_MCS`, nên MCS 26–28 được chọn cho cả cấp phát dù vài RB yếu → TBLER ~0,4–0,99. Hệ quả: NACK phụ thuộc **vị trí và độ rộng khối RBG** của slice (ví dụ seed 6, UE URLLC 84 m: quota 5 ở RBG 20–24 → 0 TB; quota 8 ở RBG 20–27 → 99% NACK ở MCS 28, trong khi UE báo WB CQI 13–15). Đổi `McsCsiSource` không có tác dụng vì không có CQI băng con; muốn có phải bật `NrHelper::SetupMimoPmi` (PM search + `SubbandSize`). Mô phỏng là tất định: cùng input + seed cho kết quả giống hệt.
4f. **Cấu hình link adaptation chuẩn từ 2026-10-14 (mặc định của `slicing-scenario`)**: CSI-RS định kỳ + CSI-IM (`CsiFeedbackFlags = CQI_CSI_RS|CQI_CSI_IM` = 6, `--csiFlags`, chu kỳ 10 slot), CQI băng con 4 PRB (`SetupMimoPmi`, `NrPmSearchFull`, rank 1), **không** kẹp [-1,+2] (`SubbandCqiClamping=false`), `McsCsiSource=AVG_SPEC_EFF`. Trên 5 trường hợp lỗi: NACK 18–42% → 0–0,5%, slot có dữ liệu mới 67–75% → 98–99,6%; thông lượng tăng ở 3/5 và giảm ở 2/5 (MCS thận trọng hơn). Chậm hơn ~16%. `--subbandCqi=0` quay về mặc định 5G-LENA. Lệch 3GPP: bỏ kẹp CQI băng con (khi giữ kẹp, MCS bị chọn quá thấp). Biến thể khác đã thử: băng con 1 PRB qua PDSCH (tốt ở seed 5–6 nhưng không ở seed 1, 4), bỏ kẹp nhưng không CSI-RS (mất thông lượng ở băng con chưa đo). **Mọi kết quả trước 2026-10-14 (r_i, dung lượng SLA, oracle) dùng CQI băng rộng** và được lưu ở `results/*_widebandcqi`, `results/experiments_backlog`.
4h. **Bộ seed chính 2026-10-14: 1, 2, 3, 5, 6** (mặc định của `run_experiment.py`, `analyze.py`, `calibrate_traffic.py`). Tiêu chí: URLLC đạt SLA khi tải nhẹ ở mọi quota. Seed 4 (URLLC chững ~4 Mbps ở quota 7–16, UE xa 77–99 m) báo cáo riêng như trường hợp biên; seed 7 (URLLC ~60% các seed tốt) không dùng.
4i. **Dung lượng SLA không đơn điệu theo quota** (vd. seed 3 eMBB: c(20)=26,2, c(25)=23,0, c(30)=21,8 Mbps) — không phải nhiễu đo: khi khối RBG của slice nền (mMTC/URLLC, gói nhỏ) rơi vào vùng fading, slice đó có ~9% NACK (AMC nhắm BLER 10%); mỗi lần phát lại HARQ chiếm trọn các symbol của slot (5G-LENA mặc định, `NrMacSchedulerHarqRr`), nên slice đích mất ~20% slot ("No symbols available for new DL data transmissions", 413/2000 slot ở eMBB x25 seed 2). Kết quả này thuộc cấu hình HARQ cũ (lưu ở `results/*_harqslot`); Đo lại với HARQ trong khối slice (2026-11-14, `results/sla_capacity`): c(x) đơn điệu ở mọi slice của seed 1, 2, 5, 6; còn seed 3 mMTC x=8, 10 lõm (NACK 7–8% so với 2% ở x=7, mất gói 0,5–1% ngay ở tải thấp — nghi fading chọn lọc tần số ở RBG mới thêm vào khối). `SlaCapacityModel` làm mượt bằng hồi quy đơn điệu (isotonic, `fit="isotonic"`, mặc định); `fit="envelope"` = max tích lũy (lạc quan).
4g. **Không dùng CSI dựa trên PDSCH (`CQI_PDSCH_MIMO`, cờ 1/3)** (phát hiện 2026-10-14). Ở UE, hiệp phương sai nhiễu của PDSCH (`m_interferenceData`, `nr-spectrum-phy.cc` ~dòng 664) cộng **cả PDSCH của chính gNB gửi UE khác trên RB khác**; CQI băng con ở các RB đó bị báo rất thấp, nên khi cell bận MCS của mọi UE (kể cả UE 15 m) sụt đồng loạt 23 → ~10, dung lượng mMTC/URLLC giảm một nửa và không đơn điệu theo quota. CSI-IM chỉ cộng tín hiệu **khác cell** (dòng ~686) nên đúng. Cờ 2 (chỉ CSI-RS) cho kết quả giống hệt cờ 6 trong kịch bản 1 cell. Kết quả đo với cờ 3 (chạy đêm 2026-10-14) lưu ở `results/ri_pdschcsi`, `results/sla_capacity_pdschcsi`; không dùng.
4b. Mô phỏng có thấy hiện tượng ở mục 6.1: UE mMTC/URLLC lâu không được phục vụ bị cấp RBG ở **MCS 0** (TB 18–36 byte). Điều này làm các slice gói nhỏ tốn RBG hơn hẳn so với lượng bit thực sự truyền.
5. `r_i` (bit/s mỗi RBG) đã được đo ngày 2026-10-13 (xem `tools/measure_ri.py`). r_i **không phải hằng số**: nó giảm khi quota tăng và đổi mạnh theo vị trí UE. Một giá trị r_i chung cho mọi seed có thể làm hàm chuyển cấp thiếu hoặc thừa tới khoảng ±30% cho eMBB và URLLC.
6. Mô phỏng chậm (~4 s thực / 1 s mô phỏng; trace 600 epoch ≈ 45 phút/lần). Dùng bản build optimized cho thí nghiệm. Có thể chạy nhiều seed song song, nhưng phải đo RAM của một lần chạy trước rồi mới chọn số tiến trình (máy chỉ có 7,8 GB). Thử nghiệm ý tưởng bằng trace ngắn trước.

## Thước đo

Mỗi slice × mỗi epoch: thông lượng, độ trễ (trung bình, p99), tỉ lệ mất gói, tỉ lệ epoch vi phạm SLA, mức sử dụng tài nguyên, RBG bỏ trống, chi phí thay đổi (tổng |Δquota|). Gộp nhiều seed, báo CI 95%. **MAE/RMSE của dự báo KHÔNG phải thước đo cuối cùng** — chỉ là thông tin phụ.

## Nguyên tắc thí nghiệm

- Mọi chính sách chạy trên **cùng scenario, cùng trace, cùng seed set**.
- **Chỉ thay đổi một yếu tố mỗi lần.**
- Mọi kết luận phải dựa trên số liệu mô phỏng; mô hình dung lượng `R_i = x_i * r_i` chỉ dùng để lập luận.
- Ưu tiên mô hình dự báo đơn giản (giữ giá trị cũ, trung bình trượt, EMA, ARIMA); chỉ dùng ML khi có bằng chứng chúng không đủ.
- Kết quả sơ bộ (20 epoch, 1 seed) chỉ mang tính minh họa — không trích dẫn như kết luận.

## Việc tiếp theo (theo kế hoạch)

- **Tuần 1 (xong 2026-11-14)**: đo `r_i`, dung lượng SLA, chỉnh lưu lượng, baseline static + oracle (RQ1).
- **Tuần 2 (xong 2026-11-18)**: phân tích lưu lượng, mô hình dự báo đơn giản (`tools/forecast.py`), reactive + predictive trên 2 kịch bản slow/fast.
- **Tuần 3–4 (đang làm)**: reactive vs predictive — dự báo theo slice (hybrid), thêm seed.
- Tuần 5–7: tối ưu phân bổ, phân tích sai số dự báo, robust.
- Tuần 8–9: thí nghiệm đầy đủ, viết luận văn.

## Quy ước làm việc

- Trao đổi bằng tiếng Việt; tên biến/hàm/comment trong code bằng tiếng Anh.
- Khi sửa scheduler C++: xác minh lại bằng thí nghiệm kiểm chứng quota (3 UE, 3 slice, tải bão hòa, 50/30/20 → 20/30/50; kỳ vọng RBG dùng = quota, thông lượng ≈ 0,51/0,29/0,20, không slot nào vượt quota) và chạy test suite.
- Tiến độ được theo dõi trong `PROGRESS.md`. Mỗi khi xong một hạng mục hoặc có quyết định mới: đánh dấu checklist, cập nhật bảng tuần/RQ và thêm một dòng vào Nhật ký.
