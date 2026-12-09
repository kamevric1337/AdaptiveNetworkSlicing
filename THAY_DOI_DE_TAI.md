# Thay đổi tên đề tài

Ngày quyết định: **2026-12-03**. Giảng viên hướng dẫn (PGS.TS Nguyễn Thành Chuyên) đã đồng ý.

| | Tên đề tài |
|---|---|
| **Ban đầu** | **Elastic and Predictive Network Slicing under Dynamic Traffic Demand**<br>Phân bổ tài nguyên mạng linh hoạt và dự báo trong Network Slicing dưới nhu cầu lưu lượng động |
| **Sau điều chỉnh** | **When Does Forecasting Pay Off? Elastic and Predictive Network Slicing under Dynamic Traffic Demand**<br>Khi nào dự báo lưu lượng mang lại lợi ích? Phân bổ tài nguyên linh hoạt và dự báo trong Network Slicing 5G với nhu cầu lưu lượng biến động |

Tên ban đầu được giữ lại làm phụ đề, nên **phạm vi đề tài không đổi** và không cần chạy lại thí nghiệm nào.

## 1. Đề tài ban đầu

Tên ban đầu đặt hai cơ chế ngang hàng như hai thành phần của giải pháp:

- **elastic**: chia lại tài nguyên theo nhu cầu thay vì chia cố định;
- **predictive**: chia theo lưu lượng dự báo thay vì lưu lượng vừa đo được.

Kế hoạch là so sánh bốn chính sách (static, reactive, predictive, robust predictive) qua năm câu hỏi nghiên cứu:

| | Câu hỏi |
|---|---|
| RQ1 | Lưu lượng biến động ảnh hưởng thế nào đến phân bổ tĩnh? |
| RQ2 | Phân bổ phản ứng cải thiện chất lượng và hiệu quả tài nguyên ra sao? |
| RQ3 | Dự báo lưu lượng có giúp phân bổ tốt hơn không? |
| RQ4 | Sai số dự báo ảnh hưởng thế nào? Cần chính xác đến mức nào? |
| RQ5 | Có cần mô hình dự báo phức tạp (LSTM...) hay mô hình đơn giản là đủ? |

Tên ban đầu ngầm chứa một giả thuyết: phân bổ theo dự báo tốt hơn phân bổ phản ứng, và cộng thêm dự phòng theo sai số dự báo thì còn tốt hơn nữa.

## 2. Kết quả thu được so với kỳ vọng

Số liệu: % epoch vi phạm SLA, 5 seed (1, 2, 3, 5, 6) × 600 epoch. Chi tiết xem `PROGRESS.md` và `BaoCao_draft.pdf`, Chương 5.

| | Kỳ vọng ban đầu | Kết quả mô phỏng | Mức phù hợp |
|---|---|---|---|
| RQ1 | Chia cố định kém khi lưu lượng biến động | Static vi phạm SLA eMBB ở 38,3% epoch, trong khi URLLC chỉ dùng 6,7/15 RBG | Đúng kỳ vọng |
| RQ2 | Reactive cải thiện nhưng luôn chậm một epoch | eMBB 38,3% → 5,2%, gần oracle (4,7%) ở kịch bản chậm; vi phạm 100% ở epoch đầu đột biến URLLC | Đúng, lợi ích lớn hơn dự kiến |
| RQ3 | Predictive tốt hơn reactive | Chỉ tốt hơn khi lưu lượng đổi nhanh (kịch bản nhanh: eMBB 18,0% → 8,9%, 4/5 seed). Ở kịch bản chậm thì không hơn. Với URLLC, ARIMA kém hơn giữ giá trị cũ | Đúng một phần, có điều kiện |
| RQ4 | Sai số dự báo nhỏ thì predictive tiến gần oracle | Sai số có hại tập trung ở epoch đầu đột biến (~14,5 Mbit/s với mọi bộ dự báo), không giảm được bằng mô hình tốt hơn. Robust q99 (dự phòng lấy từ RBG trống) đưa URLLC/eMBB xuống 4,1%/3,3%, dưới oracle, nhưng mMTC xấu đi 5,8% → 18,4% do vị trí khối RBG. Robust q95 (dự phòng nhỏ hơn) cân bằng cả ba slice: 3,1% / 5,3% / 4,4% | Khác kỳ vọng: cần dự phòng, không cần dự báo tốt hơn |
| RQ5 | So sánh với mô hình phức tạp | Chưa thực hiện. Bằng chứng gián tiếp: các mô hình đơn giản cho kết quả gần nhau, và sai số chính không thể dự báo theo kiểu nhân quả | Chưa kết luận |
| Phát sinh | Không dự kiến | Vị trí khối RBG trên dải tần ảnh hưởng mạnh đến mMTC ở một số bố trí UE (seed 1: tới 91% epoch vi phạm khi khối nằm ở RBG 51–52) | Phát hiện mới |

Kết quả bảng tổng hợp:

| Chính sách | Chậm: eMBB / URLLC / mMTC | Nhanh: eMBB / URLLC / mMTC |
|---|---|---|
| Static 50/30/20 | 38,3 / 10,2 / 4,9 | 38,3 / 10,1 / 5,1 |
| Reactive | 5,2 / 7,2 / 6,4 | 18,0 / 7,3 / 6,1 |
| Predictive (ARIMA) | 5,6 / 8,5 / 4,6 | 8,9 / 9,5 / 5,0 |
| Predictive-hybrid | 6,4 / 7,3 / 5,8 | 9,8 / 7,4 / 5,7 |
| Robust q99 | 3,3 / 4,1 / 18,4 | 4,8 / 4,9 / 17,1 |
| Robust q95 | 3,1 / 5,3 / 4,4 | 4,7 / 6,0 / 3,7 |
| Oracle | 4,7 / 5,1 / 4,5 | 6,0 / 5,6 / 4,2 |

**Tóm lại:** phần *elastic* cho kết quả rõ và đúng kỳ vọng. Phần *predictive* không dẫn tới kết luận đơn giản là dự báo tốt hơn, mà cho một kết luận có điều kiện:

1. dự báo chỉ có ích khi lưu lượng biến đổi nhanh hơn mức nhiễu đo;
2. mô hình dự báo phải chọn theo dạng lưu lượng của từng slice;
3. phần sai số không dự báo được (thời điểm bắt đầu đột biến) phải xử lý bằng dự phòng, không phải bằng một bộ dự báo tốt hơn.

## 3. Kết quả đã ảnh hưởng đến việc đổi tên như thế nào

Tên ban đầu không sai về phạm vi. Tuy nhiên nó đặt *predictive* như một thành phần mặc định của giải pháp, nên dễ khiến người đọc kỳ vọng phân bổ theo dự báo luôn tốt hơn phân bổ phản ứng, và số liệu mô phỏng không ủng hộ khẳng định đó. Điều các thí nghiệm trả lời được bằng số liệu là **khi nào** dự báo đáng dùng và phần nào của sai số dự báo thực sự gây hại. Vì vậy câu hỏi này được đưa lên làm tên chính.

| | Nội dung |
|---|---|
| **Giữ nguyên** | Mô hình hệ thống, kịch bản mô phỏng, bộ lập lịch, mô hình lưu lượng, hàm chuyển, bốn chính sách và oracle, ngưỡng SLA, thước đo, toàn bộ số liệu đã có. Không chạy lại thí nghiệm. |
| **Đổi trọng tâm trình bày** | RQ3 và RQ4 trở thành kết quả trung tâm. Kết luận viết theo điều kiện (tốc độ biến đổi lưu lượng so với nhiễu đo, dạng lưu lượng từng slice, phần sai số không dự báo được). Việc predictive không hơn reactive ở kịch bản chậm được trình bày như một phát hiện, không phải một thất bại. |
| **Thu hẹp RQ5** (đề xuất) | Không chạy mô phỏng với mô hình học sâu. Trả lời bằng lập luận từ phân tích sai số, và nếu còn thời gian thì thêm một thí nghiệm dự báo offline (`tools/forecast.py`, không cần ns-3). |
| **Vị trí khối RBG** (đề xuất) | Trình bày như hạn chế của phân chia cứng và là hướng phát triển (hướng B); không mở rộng phạm vi để xử lý. |

## 4. Việc còn lại trong 2 tuần cuối

- [ ] Bổ sung CI 95% theo seed vào bảng tổng hợp (từ `results/experiments*/summary_*.txt`).
- [x] Robust q95: xong 10/10 (2026-12-09). Cân bằng nhất trong các chính sách; q99 vs q95 là đánh đổi URLLC lúc đột biến ↔ mMTC.
- [ ] RQ5 theo hướng thu hẹp ở trên.
- [ ] Hoàn thiện tổng quan tài liệu [1]–[4] và các mục "Ghi chú bản thảo" trong `BaoCao_draft.pdf`.
- [ ] Cập nhật tên mới trên trang bìa của `Slide.pptx` và `Slide_de_hieu.pptx`.

## Các file đã cập nhật theo tên mới

- `BaoCao_draft.pdf`: bìa, tiêu đề trang, lời nói đầu, **Phụ lục A** (cùng nội dung với file này).
- `README.md`, `CLAUDE.md`, `PROGRESS.md`: tên đề tài (có ghi tên cũ) và một dòng nhật ký ngày 2026-12-03.
