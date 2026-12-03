# When Does Forecasting Pay Off? Elastic and Predictive Network Slicing under Dynamic Traffic Demand

Mã nguồn luận văn về phân bổ tài nguyên vô tuyến cho ba slice 5G (**eMBB, URLLC, mMTC**) tại một gNB khi lưu lượng thay đổi theo thời gian. Mỗi epoch (1 s), một chính sách đặt số RBG (quota) cho từng slice. Sau đó scheduler MAC chia băng thông theo các quota đó trong từng slot. Đề tài so sánh bốn chính sách:

| Chính sách | Đầu vào để tính quota |
|---|---|
| Static | Tỉ lệ cố định |
| Reactive | Lưu lượng đo được ở epoch trước |
| Predictive | Lưu lượng dự báo cho epoch tới |
| Robust predictive | Dự báo cộng thêm biên an toàn theo sai số dự báo |

Toàn bộ đánh giá dùng mô phỏng **ns-3.48 + 5G-LENA v5.1**. Mô tả đầy đủ đề tài và các câu hỏi nghiên cứu RQ1–RQ5 nằm trong `ProjectIdea.txt`. Tiến độ được theo dõi trong [`PROGRESS.md`](PROGRESS.md).

## Cấu hình mô phỏng

- **Trạm và UE:** 1 gNB; 4 UE eMBB, 4 UE URLLC, 10 UE mMTC. UE đứng yên, đặt ngẫu nhiên cách gNB 10–100 m.
- **Vô tuyến:** 3,5 GHz, 20 MHz, numerology 1 (slot 0,5 ms), 53 PRB, 1 RBG = 1 PRB; kênh 3GPP UMi; chỉ downlink; búp sóng quasi-omni.
- **Scheduler:** mỗi slice nhận một khối RBG liền nhau đúng bằng quota, bên trong khối dùng Proportional Fair. Không cho mượn RBG thừa giữa các slice.
- **Lưu lượng:** gói đến theo Poisson, tốc độ đổi theo từng epoch theo một trace. Trace gồm dao động chu kỳ, đột biến (burst) và nhiễu AR(1).
- **SLA được kiểm tra theo từng epoch:**

| Slice | Thông lượng tối thiểu | Độ trễ tối đa | Mất gói tối đa |
|---|---|---|---|
| eMBB | 95% lưu lượng đến | 100 ms (trung bình) | 1% |
| URLLC | 99% lưu lượng đến | 10 ms (p99) | 0,1% |
| mMTC | 90% lưu lượng đến | 1 s (trung bình) | 1% |

## Cấu trúc thư mục

```
Projects/
├── README.md, PROGRESS.md, CLAUDE.md, ProjectIdea.txt
├── nr-slicing/                 # module ns-3 của dự án (C++)
│   ├── model/
│   │   ├── nr-mac-scheduler-ofdma-sliced-pf.{h,cc}   # scheduler PF chia theo quota slice
│   │   └── trace-poisson-client.{h,cc}               # nguồn Poisson tốc độ thay đổi theo epoch
│   └── examples/
│       ├── slicing-quota-validation.cc               # kiểm chứng scheduler
│       └── slicing-scenario.cc                       # kịch bản chính
├── tools/                      # script Python
│   ├── traffic_trace.py        # sinh trace lưu lượng
│   ├── measure_ri.py           # đo dung lượng mỗi RBG (r_i) của từng slice
│   ├── plot_ri.py              # vẽ kết quả r_i
│   └── run_nr_examples.py      # chạy các ví dụ của 5G-LENA để kiểm tra cài đặt
├── results/                    # kết quả (không đưa vào git)
├── ns-3.48/                    # ns-3 bản optimized (không đưa vào git)
└── ns-3.48-debug/              # ns-3 bản debug + tests (không đưa vào git)
```

## Cài đặt

Đã thử trên Ubuntu 24.04 với g++ 13, CMake ≥ 3.13, Ninja và Python 3.12.

```bash
cd ~/Projects

# ns-3.48 + 5G-LENA v5.1
git clone --branch ns-3.48 https://gitlab.com/nsnam/ns-3-dev.git ns-3.48
git clone --branch v5.1 https://gitlab.com/cttc-lena/nr.git ns-3.48/contrib/nr
ln -s ~/Projects/nr-slicing ns-3.48/contrib/nr-slicing

cd ns-3.48
./ns3 configure --build-profile=optimized --enable-examples --disable-tests
./ns3 build -j 3

# Python
cd ~/Projects
python3 -m venv .venv
.venv/bin/pip install numpy pandas scipy statsmodels matplotlib seaborn pyyaml tqdm
```

**Cây debug** (tùy chọn, để chạy test suite) là một bản clone ns-3.48 thứ hai, đặt ở `ns-3.48-debug/`:
- `contrib/nr` và `contrib/nr-slicing` là symlink về cùng mã nguồn của cây chính.
- Configure bằng `--build-profile=debug --enable-examples --enable-tests`.

Phải dùng hai cây riêng vì mỗi cây ns-3 chỉ giữ được một profile build.

> **Lưu ý RAM:** với máy khoảng 8 GB RAM, build với `-j 3` và không chạy hai build cùng lúc, nếu không systemd-oomd có thể kill cả phiên terminal. Chi tiết xem `CLAUDE.md`.

## Sử dụng

Các lệnh dưới đây chạy từ `~/Projects`, đặt `BIN=ns-3.48/build/contrib/nr-slicing/examples`.

**1. Kiểm chứng scheduler.** Kịch bản dùng 3 UE với tải bão hòa, quota 50/30/20% rồi đổi sang 20/30/50%. Kết quả mong đợi là `RESULT: PASS`, tức không slot nào dùng vượt quota.

```bash
$BIN/ns3.48-slicing-quota-validation-optimized
```

**2. Sinh trace lưu lượng.** File trace có dạng CSV `epoch,embb,urllc,mmtc`, đơn vị bit/s.

```bash
.venv/bin/python tools/traffic_trace.py --epochs 600 --seed 1 -o results/traces/base_s1.csv
.venv/bin/python tools/traffic_trace.py --print-config   # xem tham số mặc định
```

- Tắt từng thành phần bằng `--no-periodic`, `--no-bursts`, `--no-ar`.
- Ghi đè tham số bằng `--config file.json`.

**3. Chạy kịch bản chính.**

```bash
mkdir -p results/run1
$BIN/ns3.48-slicing-scenario-optimized \
    --trace=results/traces/base_s1.csv \
    --staticShares=0.5,0.3,0.2 \
    --numEpochs=20 --outDir=results/run1 --tag=static --RngRun=1
```

- **Quota:** dùng `--staticShares` cho chính sách tĩnh, hoặc `--quotaFile=Q.csv` (`epoch,embb,urllc,mmtc`, đơn vị RBG) cho chính sách tính sẵn bằng Python.
- **Seed:** `--RngRun` quyết định vị trí UE. Bộ thí nghiệm chính dùng seed 1–5.
- **Tham số khác:** xem `--help`, ví dụ `--epoch`, `--nEmbb`, `--txPower`, `--pktEmbb`.
- **Tốc độ:** mô phỏng chậm hơn thời gian thực khoảng 5 lần và mỗi lần chạy dùng khoảng 75 MB RAM.

Kịch bản ghi ra hai file:

| File | Nội dung |
|---|---|
| `<tag>_epochs.csv` | Mỗi dòng là một cặp epoch × slice: quota, RBG đã dùng, lưu lượng sinh ra / nhận được / mất, độ trễ (trung bình, p50, p99, max), số TB mới và NACK HARQ, MCS trung bình |
| `<tag>_ues.csv` | Mỗi UE: slice, khoảng cách tới gNB, thông lượng |

**4. Đo dung lượng mỗi RBG (r_i).** Lệnh dưới chạy lại được từ chỗ dừng, các lần đã chạy sẽ được bỏ qua. Kết quả là mô hình `thông lượng = a + b·x` cho từng seed và từng slice, ghi trong `results/ri/ri_model.csv`. Chính sách dùng mô hình này để đổi lưu lượng λ thành quota theo công thức `x = max(5, ceil((kappa·λ − a) / b))`.

```bash
.venv/bin/python tools/measure_ri.py --seeds 1 2 3 4 5 --jobs 6
.venv/bin/python tools/plot_ri.py
```

## Hạn chế đã biết

- **Phát lại HARQ** của 5G-LENA được xếp trước và chiếm trọn slot của mọi slice, nằm ngoài quota. Vì vậy chỉ khoảng 74% slot mang dữ liệu mới. Các kết quả luôn báo kèm số NACK.
- **Quota tối thiểu:** quota ≤ 4 RBG làm slice ngừng hoạt động hẳn, do vòng lặp CQI hết hạn → MCS 0. Vì vậy mọi slice có quota tối thiểu 5 RBG.
- **Dung lượng mỗi RBG không cố định:** r_i phụ thuộc vị trí UE và giảm dần khi quota tăng, nên dùng mô hình riêng cho từng seed thay vì một hằng số.

## Trạng thái

Đã xong: scheduler theo slice, kịch bản chính và đo r_i. Đang làm: hiệu chỉnh lưu lượng và baseline static. Các chính sách reactive, predictive và robust predictive chưa được cài đặt. Chi tiết xem [`PROGRESS.md`](PROGRESS.md).
