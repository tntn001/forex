# Tài liệu Yêu cầu Kỹ thuật & Kiến trúc — MVP

**Dự án:** Hệ thống nghiên cứu, kiểm định và xuất chiến thuật Forex sang Expert Advisor (MT5)
**Phiên bản tài liệu:** 0.9 (bản nháp để review)
**Ngày:** 2026-12-01
**Trạng thái:** Đã chốt Q1–Q3, Q15, đòn bẩy. Đã chốt rủi ro 2,5%/lệnh. Đã chốt Q12, Q13 (2026-12-01). Chờ các câu hỏi mở còn lại tại mục 14

---

## 0. Quy ước đọc tài liệu

| Nhãn | Ý nghĩa |
|---|---|
| **[ĐÃ CHỐT]** | Quyết định đã được chủ dự án xác nhận |
| **[ĐỀ XUẤT]** | Đề xuất kỹ thuật, cần review, có thể thay đổi |
| **[CẦN CHỐT]** | Thông tin còn thiếu, chưa thể thiết kế chi tiết nếu chưa có câu trả lời (xem mục 14) |
| **[CẦN XÁC MINH]** | Giả định kỹ thuật phải kiểm chứng trên môi trường thật trước khi triển khai |

Mã yêu cầu: `FR-xx` (chức năng), `NFR-xx` (phi chức năng), `RK-xx` (giới hạn rủi ro), `G-x` (cổng duyệt).
Mức ưu tiên: **P0** bắt buộc cho MVP, **P1** nên có trong MVP, **P2** giai đoạn sau.

---

## 1. Mục tiêu và phạm vi

### 1.1 Mục tiêu MVP
Xây dựng một hệ thống chạy trên Windows, gồm desktop app Python và một Expert Advisor (EA) MQL5 khuôn mẫu, cho phép:

1. Thu thập và lưu trữ dữ liệu giá H1 từ MT5 (IC Markets).
2. Sàng lọc cặp tiền theo các chỉ số đo được về khả năng giao dịch.
3. Tạo, tối ưu và kiểm định chiến thuật dựa trên luật chỉ báo, với kiểm định walk-forward và dữ liệu out-of-sample tách biệt.
4. Theo dõi liên tục tín hiệu của chiến thuật trên dữ liệu mới (shadow tracking) và so sánh với thực tế.
5. Xuất chiến thuật đã qua các cổng duyệt thành gói cấu hình cho EA khuôn mẫu.
6. Bắt buộc con người duyệt trước khi bất kỳ chiến thuật nào chạy trên tài khoản thật.

### 1.2 Quyết định đã chốt
| Hạng mục | Quyết định |
|---|---|
| Nền tảng | MT5 **[ĐÃ CHỐT]** |
| Broker | IC Markets **[ĐÃ CHỐT]** |
| Khung thời gian | H1 **[ĐÃ CHỐT]** |
| Ngôn ngữ app | Python **[ĐÃ CHỐT]** |
| Loại chiến thuật | Hybrid: luật chỉ báo sinh tín hiệu, ML lọc tín hiệu. **MVP chỉ làm luật chỉ báo, ML ở giai đoạn 2** **[ĐỀ XUẤT, chủ dự án chưa phản đối]** |
| Chất lượng | Production-grade, không phải prototype **[ĐÃ CHỐT]** |
| Loại tài khoản | IC Markets Raw Spread (spread thấp + commission) **[ĐÃ CHỐT]** |
| Vốn tài khoản thật | 100 USD **[ĐÃ CHỐT]**. Ràng buộc nghiêm trọng, xem mục 3.1 |
| Drawdown tối đa chấp nhận | 30% từ đỉnh equity **[ĐÃ CHỐT]** |
| Đòn bẩy | 1:100 **[ĐÃ CHỐT]** |
| Tài khoản demo | IC Markets MT5 demo, số dư 200 USD (mức tối thiểu của broker) **[ĐÃ CHỐT]**. Dùng vốn ảo 100 USD để mô phỏng tài khoản thật (FR-33b) |
| Rủi ro mỗi lệnh | 2,5% (2,5 USD), SL ≤ 25 pip EURUSD/GBPUSD/AUDUSD, ≈ 37–40 pip (theo tỷ giá USDJPY) USDJPY **[ĐÃ CHỐT]** (mục 3.2) |
| Cặp tiền | EURUSD, USDJPY, AUDUSD, GBPUSD **[ĐÃ CHỐT]** (tên symbol trên server không có hậu tố, đã xác minh 2026-11-30) |

### 1.3 Ngoài phạm vi MVP
- Lớp lọc ML (ONNX trong MQL5): giai đoạn 2.
- MT4, broker khác IC Markets, nhiều khung thời gian.
- Tự động triển khai chiến thuật lên tài khoản thật (bị cấm theo thiết kế, không chỉ là ngoài phạm vi).
- Tối ưu danh mục nhiều chiến thuật đồng thời trên cùng tài khoản.
- Tích hợp nguồn tin tức kinh tế tự động (MVP chỉ hỗ trợ khung giờ chặn nhập tay, xem RK-10).
- Chạy trên cloud, đa người dùng.

---

## 2. Điều chỉnh so với ý tưởng ban đầu (có lý do)

| Ý tưởng ban đầu | Điều chỉnh | Lý do |
|---|---|---|
| Duyệt khi "% dự báo đúng" đạt ngưỡng | Duyệt theo **expectancy, profit factor, max drawdown sau chi phí** (spread, commission, slippage, swap) và số lệnh tối thiểu | Tỷ lệ đúng hướng không phản ánh lợi nhuận. Tỷ lệ thắng 60% vẫn lỗ nếu lệnh thua lớn hơn lệnh thắng. |
| App tự điều chỉnh chiến thuật liên tục | **Tái tối ưu theo lịch**, mỗi lần sinh ra một **phiên bản ứng viên mới, bất biến**, phải đi lại toàn bộ cổng duyệt | Điều chỉnh liên tục trên cùng dữ liệu dẫn tới overfitting và làm mất khả năng truy vết. |
| Chọn "cặp tiền ổn định nhất, dễ dự báo nhất" | Xếp hạng theo **bộ chỉ số đo được** (mục 5.2) và **đánh giá lại định kỳ** | "Ổn định" không đồng nghĩa có lợi nhuận. Lợi suất FX gần như không tự tương quan, nên "dễ dự báo" phải được đo qua hiệu quả out-of-sample của chiến thuật, không qua cảm nhận. |
| Export chiến thuật thành EA | **Một EA khuôn mẫu duy nhất** đọc **file cấu hình chiến thuật** do app xuất ra | Không sinh code MQL5 mới cho từng chiến thuật. Một codebase EA được kiểm thử kỹ một lần, giảm lỗi. |

---

## 3. Bối cảnh và ràng buộc kỹ thuật

| Ràng buộc | Hệ quả thiết kế |
|---|---|
| Thư viện Python `MetaTrader5` chỉ chạy trên Windows và cần terminal MT5 đang mở | App chỉ hỗ trợ Windows. Mọi truy cập MT5 đi qua một lớp adapter để test được bằng fake trên mọi OS. |
| Thư viện `MetaTrader5` không phải thread-safe **[CẦN XÁC MINH]** | Mọi lời gọi MT5 tập trung trong **một tiến trình/luồng duy nhất** (MT5 Gateway). |
| Độ sâu lịch sử H1 phụ thuộc broker và thiết lập "Max bars in chart" của terminal **[CẦN XÁC MINH]** | Bước đầu tiên của M1 là đo độ sâu lịch sử thực tế từng cặp trên IC Markets. |
| Mốc thời gian trả về từ MT5 là giờ server broker. IC Markets dùng GMT+2/GMT+3 theo DST của New York **[CẦN XÁC MINH]** | Lưu song song thời gian server và UTC. Mọi logic phiên giao dịch tính theo UTC. |
| Trường `spread` trong dữ liệu nến là spread tại một thời điểm trong nến, không phải trung bình **[CẦN XÁC MINH]** | Mô hình chi phí dùng spread từ tick (mẫu) hoặc phân vị spread theo giờ, không dùng thẳng trường `spread` của nến. |
| MQL5 không có thư viện JSON chuẩn | File cấu hình EA dùng định dạng `key=value` đơn giản, có schema version và checksum (mục 8.3). |
| Backtest Python và EA MQL5 là hai bản cài đặt cùng một logic | **Rủi ro lệch logic là rủi ro kỹ thuật lớn nhất của dự án.** Bắt buộc có kiểm thử parity (mục 9, cổng G-4). |

### 3.1 Ràng buộc vốn 100 USD (ảnh hưởng toàn bộ quản trị rủi ro)

**Giả định cần xác minh ở M1 bằng `symbol_info()`:** lot tối thiểu 0,01, bước lot 0,01 cho cả 4 cặp trên tài khoản Raw Spread MT5; đồng tiền tài khoản USD **[CẦN XÁC MINH]**. Commission 3,5 USD/lot/chiều (7 USD/lot khứ hồi) theo mức công bố chính thức của IC Markets cho Raw Spread MT5, spread EURUSD trung bình công bố 0,1 pip; chờ đối chiếu sao kê tài khoản thật. Spread công bố chỉ dùng tham khảo, mô hình chi phí dùng spread đo thực tế (FR-05).

**Giá trị 1 pip ở lot tối thiểu 0,01:**
| Cặp | Giá trị 1 pip @ 0,01 lot | Ghi chú |
|---|---|---|
| EURUSD, GBPUSD, AUDUSD | 0,10 USD | Đồng định giá là USD, cố định |
| USDJPY | ≈ 0,065–0,07 USD | Phụ thuộc tỷ giá USDJPY (≈ 10 JPY / pip) |

**Rủi ro tối thiểu mỗi lệnh (không thể giảm thấp hơn vì lot không chia nhỏ hơn 0,01):**
| Khoảng cách SL | Rủi ro @ 0,01 lot (cặp USD định giá) | % trên 100 USD |
|---|---|---|
| 15 pip | 1,50 USD | 1,5% |
| 20 pip | 2,00 USD | 2% |
| 30 pip | 3,00 USD | 3% |
| 50 pip | 5,00 USD | 5% |

SL hợp lý trên H1 thường khoảng 1,5–3 × ATR(14) H1, tức xấp xỉ 20–50 pip với các cặp này **[CẦN XÁC MINH bằng dữ liệu ở M1]**. Chi phí khứ hồi ở 0,01 lot ≈ 0,07 USD commission + spread, tức khoảng 0,8–1 pip, nhỏ so với SL nên không phải vấn đề chính.

**Hệ quả:**
1. Quy tắc phổ biến "rủi ro 0,5–1% mỗi lệnh" **không thực hiện được** với 100 USD trên H1. Rủi ro thực tế mỗi lệnh là 2–5%.
2. **Khối lượng không co giãn được.** Mọi lệnh đều là 0,01 lot. Tính khối lượng theo % rủi ro trở thành: tính lot lý tưởng, nếu < 0,01 thì **bỏ tín hiệu** (không làm tròn lên). Hệ quả là chiến thuật có SL rộng sẽ bị lọc gần hết tín hiệu, và backtest phải mô phỏng đúng việc bỏ tín hiệu này.
3. **Xác suất chạm drawdown 30% cao, kể cả khi chiến thuật có lợi thế thật.** Mô phỏng Monte Carlo (100.000 lần, 200 lệnh, rủi ro cố định theo USD, đã trừ ~0,09 USD chi phí/lệnh), do tôi chạy để minh hoạ, không phải dự báo:

   | Rủi ro/lệnh | Chiến thuật giả định | Expectancy | P(chạm DD 30%) | DD trung vị |
   |---|---|---|---|---|
   | 2 USD | Win 45%, RR 1,5 | +0,125R | 26% | 22% |
   | 2 USD | Win 40%, RR 2,0 | +0,2R | 20% | 20% |
   | 3 USD | Win 45%, RR 1,5 | +0,125R | 46% | 29% |
   | 3 USD | Win 40%, RR 2,0 | +0,2R | 39% | 26% |
   | 4 USD | Win 45%, RR 1,5 | +0,125R | 61% | 34% |

   Đọc: với rủi ro 3 USD/lệnh, gần một nửa số kịch bản chạm giới hạn 30% trong 200 lệnh, dù chiến thuật có kỳ vọng dương.
4. **Tương quan giữa 4 cặp:** cả 4 đều chứa USD. EURUSD, GBPUSD, AUDUSD thường tương quan dương; USDJPY thường ngược chiều với nhóm còn lại. Hai lệnh mở đồng thời có thể tương đương một lệnh rủi ro gấp đôi. Với 100 USD, **chỉ được mở tối đa 1 vị thế trên toàn tài khoản** (RK-04).
5. Ký quỹ không phải ràng buộc chính. Đòn bẩy tài khoản 1:100 **[ĐÃ CHỐT]**: 0,01 lot (1.000 đơn vị) cần khoảng 1–2 USD ký quỹ tuỳ cặp. Khi chỉ có 1 vị thế 0,01 lot và equity ≥ 70 USD, mức ký quỹ (margin level) ở mức hàng nghìn %, nên mức stop-out của broker (thông tin tham khảo 50% **[CẦN XÁC MINH]**) không bị chạm trước giới hạn DD 30%. IC Markets có thể áp ký quỹ cao hơn (tham khảo 1:200 trên lệnh mới quanh giờ mở/đóng phiên, cuối tuần, tin mạnh **[CẦN XÁC MINH]**); với 1 lệnh 0,01 lot điều này không ảnh hưởng đáng kể. EA vẫn phải kiểm `OrderCalcMargin` trước mỗi lệnh.

**Lựa chọn (Q15) — đã quyết định: phương án A, giảm rủi ro mỗi lệnh, giữ DD 30%, chưa tăng vốn:**
| Phương án | Mô tả | Đánh giá |
|---|---|---|
| **A. Giữ 100 USD, coi là live pilot (ĐÃ CHỌN)** | RK-01 = 2,5% theo mục 3.2, chỉ nhận tín hiệu có SL ≤ 25 pip (≈ 37–40 pip (theo tỷ giá USDJPY) USDJPY). Mục tiêu là kiểm chứng vận hành và chi phí thật, chấp nhận khả năng cao EA tự dừng ở DD 30% | Khả thi kỹ thuật. Rủi ro dừng sớm cao, kết quả live ít ý nghĩa thống kê |
| B. Tăng vốn trước khi live | Rủi ro 1% với SL 30 pip cần ≈ 300 USD; rủi ro 0,5% cần ≈ 600 USD | Quản trị rủi ro đúng chuẩn, kết quả live có ý nghĩa hơn |
| C. Tìm tài khoản cho phép lot < 0,01 | Kiểm tra IC Markets có loại tài khoản/sản phẩm nào cho lot nhỏ hơn không **[CẦN XÁC MINH, tôi chưa có thông tin đáng tin cậy]** | Nếu có, giải quyết được vấn đề khối lượng mà không cần tăng vốn |

**Quyết định:** Phương án A (live pilot 100 USD), hệ thống thiết kế **không phụ thuộc mức vốn** (mọi giới hạn tính theo %, khối lượng tính theo thông số symbol) để chuyển sang B mà không phải sửa code. Toàn bộ nghiên cứu và demo forward mô phỏng đúng 100 USD và lot 0,01.

### 3.2 Giảm rủi ro mỗi lệnh: mức trần SL và đánh đổi

Với lot cố định 0,01, **giảm rủi ro mỗi lệnh chỉ có một cách là thu hẹp stop-loss**. Mức trần SL suy ra từ rủi ro:

| Rủi ro/lệnh | Trần SL EURUSD, GBPUSD, AUDUSD | Trần SL USDJPY (≈ 0,067 USD/pip) |
|---|---|---|
| 3% (3 USD) | 30 pip | ≈ 45 pip |
| **2,5% (2,5 USD) — ĐÃ CHỐT** | **25 pip** | **≈ 37–40 pip (theo tỷ giá USDJPY)** |
| 2% (2 USD) | 20 pip | ≈ 30 pip |
| 1,5% (1,5 USD) | 15 pip | ≈ 22 pip |
| 1% (1 USD) | 10 pip | ≈ 15 pip |

(Trần thực tế nhỏ hơn một chút vì commission ≈ 0,07 USD/lệnh được tính vào rủi ro. EA tính theo USD từ `tick_value`, không hard-code pip.)

**Xác suất chạm DD theo rủi ro/lệnh** (Monte Carlo 100.000 lần, 200 lệnh, minh hoạ; giả định lợi thế chiến thuật **không đổi** khi thu SL, xem đánh đổi bên dưới):

| Rủi ro/lệnh | Chiến thuật giả định | P(DD ≥ 30%) | P(DD ≥ 40%) | P(DD ≥ 50%) |
|---|---|---|---|---|
| 1,5 USD | Win 45%, RR 1,5 | 16% | 5% | 1% |
| 1,5 USD | Win 40%, RR 2,0 | 10% | 3% | 1% |
| 2 USD | Win 45%, RR 1,5 | 26% | 11% | 4% |
| 2 USD | Win 40%, RR 2,0 | 20% | 7% | 2% |
| **2,5 USD** | **Win 45%, RR 1,5** | **37%** | **18%** | **8%** |
| **2,5 USD** | **Win 40%, RR 2,0** | **29%** | **13%** | **5%** |
| 3 USD | Win 45%, RR 1,5 | 46% | 25% | 13% |
| 3 USD | Win 40%, RR 2,0 | 38% | 18% | 9% |

Ghi chú về câu hỏi tăng giới hạn DD lên 40–50%: xác suất chạm giới hạn giảm, nhưng đó chỉ là chấp nhận mất nhiều tiền hơn trước khi dừng, không cải thiện chiến thuật. Chủ dự án đã chốt giữ 30%.

**Đánh đổi khi thu hẹp SL trên H1:**
1. **Dễ bị quét SL bởi nhiễu.** SL nên lớn hơn biên độ dao động thông thường của 1 nến. ATR(14) H1 ước lượng (tham khảo, **[CẦN XÁC MINH bằng dữ liệu M1]**): EURUSD, AUDUSD khoảng 8–15 pip; GBPUSD khoảng 12–20 pip; USDJPY khoảng 15–25 pip. SL 20 pip ≈ 1,0–2,5 × ATR: chấp nhận được với EURUSD/AUDUSD, sát với GBPUSD. SL 15 pip thường chỉ ≈ 1 × ATR, tỷ lệ bị quét cao.
2. **Ít tín hiệu đủ điều kiện hơn.** Tín hiệu có SL tự nhiên (theo ATR hoặc cấu trúc giá) vượt trần sẽ bị từ chối. Ở giai đoạn biến động cao, gần như không có lệnh. Số lệnh ít làm kết quả kiểm định kém tin cậy và kéo dài demo forward.
3. **Win rate giảm, chi phí tương đối tăng.** Chi phí khứ hồi ≈ 0,8–1 pip là ≈ 5% của SL 20 pip, so với ≈ 3% của SL 30 pip. Vì vậy bảng Monte Carlo ở trên là **lạc quan** với SL chặt: lợi thế giả định có thể không còn ở trần SL thấp.
4. **Chiến thuật phải được thiết kế cho SL chặt,** không phải lấy chiến thuật SL rộng rồi cắt bớt. Ưu tiên các họ có điểm dừng tự nhiên gần: breakout từ vùng tích luỹ hẹp (SL ở cạnh đối diện), vào lệnh theo nhịp hồi trong xu hướng (SL dưới đáy/đỉnh nhịp hồi gần nhất).

**Mức trần đã chốt: rủi ro 2,5%/lệnh (RK-01), tương đương SL ≤ 25 pip với EURUSD/GBPUSD/AUDUSD và ≈ 37–40 pip (theo tỷ giá USDJPY) với USDJPY.** Khuyến nghị ban đầu là 2%; chủ dự án chọn 2,5% để có SL rộng hơn. Đánh đổi so với 2%:
- Được: SL 25 pip ≈ 1,3–3 × ATR H1 ước lượng, ít bị quét hơn, nhiều tín hiệu khả thi hơn (đặc biệt GBPUSD).
- Mất: P(DD ≥ 30%) trong mô phỏng tăng từ 20–26% lên 29–37%; chuỗi 12 lệnh thua liên tiếp (≈ 30 USD) đủ chạm giới hạn.
- Hệ quả cho cổng duyệt: tiêu chí Monte Carlo của G-2 (P(DD ≥ 30%) ≤ 20%) khó đạt hơn ở 2,5%; chiến thuật cần lợi thế lớn hơn mức giả định trong bảng để qua cổng. Ngưỡng này **giữ nguyên**, không nới theo mức rủi ro.

Lý do tham khảo khi so sánh các mức:
- 1,5% (SL 15 pip) quá sát ATR H1, dự kiến loại phần lớn tín hiệu và tăng tỷ lệ bị quét.
- 3% có xác suất chạm DD 30% khoảng 40–46% trong mô phỏng, quá cao.
- 2% là điểm cân bằng; khả năng thực thi được kiểm bằng dữ liệu, không bằng giả định: FR-16 đo % tín hiệu khả thi ở trần này cho từng cặp. **Nếu sau M5 một cặp có < 50% tín hiệu khả thi hoặc không qua G-2 ở trần đã chốt (2,5%), cặp đó bị loại khỏi giao dịch live** thay vì nới trần.

### 3.3 Kết quả kiểm tra môi trường thực tế (2026-11-30, MT5 demo, chỉ đọc)

| Hạng mục | Kết quả đo | Hệ quả |
|---|---|---|
| Máy | Windows 10 Pro 19045; Python 3.12.10 (kèm 2.7); Git 2.56.1; uv 0.13.0 | Đủ cho M0 |
| Terminal | MT5 build 6361, "MetaTrader 5 IC Markets Global" (Raw Trading Ltd), maxbars 100.000.000 | |
| Thư viện | `MetaTrader5` 5.0.6231 cài và kết nối được trên Python 3.12 | Xoá giả định [CẦN XÁC MINH] về wheel |
| Tài khoản | ICMarketsSC-Demo, USD, 1:100, số dư 200, chế độ **hedging**; stop-out 50%, margin call 100% | Xác nhận Q14 (USD). EA phải quản lý vị thế theo ticket/magic vì hedging cho phép nhiều vị thế cùng cặp |
| Algo Trading | Đang **tắt** (`trade_allowed = False`) | Phải bật trước khi EA chạy demo (M7/G-5). Chỉ đọc dữ liệu thì không cần |
| Symbol | Tên không hậu tố. Cả 4 cặp: lot min 0,01, step 0,01, max 200, contract 100.000, stops_level 0, swap ×3 vào thứ Tư | Xác nhận giả định mục 3.1 và FR-31 |
| Tick value | EURUSD/GBPUSD/AUDUSD 1,0 USD/tick/lot; USDJPY 0,6267 USD/tick/lot tại thời điểm đo | 1 pip USDJPY @ 0,01 lot ≈ 0,063 USD → trần SL 2,5% ≈ 39 pip (thay đổi theo tỷ giá, EA tính động) |
| Spread tức thời | **Đính chính (v0.8):** lần đo đầu 0,9–1,0 pip là trên tài khoản Standard. Tài khoản demo Raw Spread đo lại được 0,0–0,2 pip (theo thread triển khai) | Khớp mức công bố. Vẫn giữ FR-05: mô hình chi phí dùng phân phối spread đo thực tế theo giờ, gồm cả giờ tin tức và giờ chuyển phiên khi spread giãn rộng |
| Lịch sử H1 | ≈ 100.000 nến/cặp, từ tháng 10/2010 đến nay (≈ 16 năm) | Đủ cho walk-forward: ví dụ holdout 20% ≈ 3,2 năm cuối, phần còn lại ≈ 12,8 năm |
| Giờ server | UTC+2 tại thời điểm đo (mùa đông) | Xác nhận mô hình GMT+2/+3 theo DST Mỹ; chuyển đổi phải theo quy tắc DST, không cộng cố định |

---

## 4. Kiến trúc tổng thể

### 4.1 Sơ đồ thành phần

```
┌──────────────────────────── Windows PC / VPS ─────────────────────────────┐
│                                                                           │
│  ┌─────────────── Desktop App (Python) ───────────────┐                   │
│  │                                                    │                   │
│  │  UI (PySide6) ──► Application Services ◄── CLI     │                   │
│  │                        │                           │                   │
│  │   ┌──────────┬─────────┼──────────┬───────────┐    │                   │
│  │   ▼          ▼         ▼          ▼           ▼    │                   │
│  │  Data     Screening  Research   Tracking   Release │                   │
│  │  Ingest   (cặp tiền) (backtest, (shadow    (registry,                  │
│  │                      walk-fwd)  signals)   approval, export)           │
│  │   │          │         │          │           │    │                   │
│  │   └──────────┴────┬────┴──────────┴───────────┘    │                   │
│  │                   ▼                                │                   │
│  │         Storage (SQLite + Parquet)                 │                   │
│  │                   │                                │                   │
│  │            Job Scheduler / Worker processes        │                   │
│  │                   │                                │                   │
│  │            MT5 Gateway (tiến trình riêng) ─────────┼──┐                │
│  └────────────────────────────────────────────────────┘  │                │
│                                                          │ MetaTrader5    │
│                                                          │ Python API     │
│  ┌──────────────── MT5 Terminal (IC Markets) ────────────▼──────────────┐ │
│  │                                                                      │ │
│  │  Template EA (MQL5) ◄── đọc ── MQL5\Common\Files\strategies\*.cfg    │ │
│  │   ├─ Config Loader (kiểm schema, checksum, hạn dùng)                 │ │
│  │   ├─ Signal Engine (cùng định nghĩa luật với Python)                 │ │
│  │   ├─ Risk Guard (giới hạn cứng, độc lập chiến thuật)                 │ │
│  │   ├─ Execution (CTrade)                                              │ │
│  │   └─ Journal (ghi log lệnh ra file cho app đối soát)                 │ │
│  │                                                                      │ │
│  │  Strategy Tester (chạy tự động bằng dòng lệnh để kiểm parity)        │ │
│  └──────────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────────────┘
```

### 4.2 Nguyên tắc kiến trúc
1. **EA tự chủ khi chạy:** EA tự tính tín hiệu và tự quản trị rủi ro. App tắt, treo hay mất kết nối thì EA vẫn giao dịch đúng và an toàn. App không gửi lệnh giao dịch trực tiếp trong MVP.
2. **Lõi nghiệp vụ không phụ thuộc UI và MT5:** Lõi là thư viện Python thuần, test được trên mọi OS. UI và CLI chỉ là lớp vỏ gọi Application Services.
3. **Bất biến và truy vết được:** Dữ liệu snapshot, phiên bản chiến thuật, kết quả kiểm định đều bất biến và có mã băm. Mọi kết quả trỏ được về đúng dữ liệu, cấu hình và phiên bản code đã sinh ra nó.
4. **Tất định (deterministic):** Cùng dữ liệu, cùng cấu hình, cùng seed thì cùng kết quả.
5. **Không có look-ahead:** Tín hiệu chỉ tính trên nến H1 đã đóng, lệnh khớp tại giá mở nến kế tiếp cộng chi phí.
6. **An toàn mặc định:** Mọi thứ không rõ ràng (config lỗi, checksum sai, hết hạn, tài khoản không khớp) đều dẫn tới EA **không giao dịch** và báo lỗi.

### 4.3 Stack công nghệ **[ĐỀ XUẤT]**
| Lớp | Công nghệ | Ghi chú |
|---|---|---|
| Ngôn ngữ | Python 3.12 **[ĐÃ CHỐT, đã cài trên máy]** (máy có thêm Python 2.7, dự án pin 3.12 qua `.python-version` và `requires-python`) | Pin phiên bản chính xác |
| Quản lý môi trường | `uv` + `pyproject.toml` + lockfile | Build tái lập được |
| UI | PySide6 | Mọi tác vụ nặng chạy ngoài luồng UI |
| Dữ liệu | pandas, numpy, pyarrow | Vector hoá chỉ báo và backtest |
| Lưu trữ | SQLite (WAL mode) cho metadata/kết quả. Parquet cho dữ liệu giá | Xem mục 7 |
| Truy cập DB / migration | SQLAlchemy Core + Alembic | Schema có version, nâng cấp không mất dữ liệu |
| Validate cấu hình | pydantic v2 | Schema cho cấu hình app và chiến thuật |
| Lập lịch | APScheduler | Job định kỳ: cập nhật dữ liệu, tracking, tái tối ưu |
| Logging | `logging` chuẩn, format JSON, xoay file | |
| Test | pytest, hypothesis (property-based), pytest-cov | |
| Chất lượng code | ruff, mypy (strict cho lõi), pre-commit | |
| Đóng gói | PyInstaller (thư mục) + bộ cài Inno Setup **[ĐÃ CHỐT 2026-12-01, Q12]** | Build trên Windows, không build chéo |
| EA | MQL5, thư viện chuẩn `Trade\Trade.mqh` | |

---

## 5. Yêu cầu chức năng

### 5.1 Thu thập dữ liệu (Data Ingestion)
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-01 | Kết nối terminal MT5 đang chạy qua `MetaTrader5.initialize()`. Không lưu mật khẩu tài khoản trong app. Nếu cần đăng nhập, dùng Windows Credential Manager (`keyring`). | P0 |
| FR-02 | Tải dữ liệu nến H1 (OHLC, tick volume, spread) cho danh sách cặp tiền cấu hình được, từ ngày bắt đầu cấu hình được. | P0 |
| FR-03 | Cập nhật tăng dần (incremental) mỗi giờ sau khi nến H1 đóng, có độ trễ an toàn cấu hình được (mặc định 1 phút). | P0 |
| FR-04 | Kiểm tra chất lượng dữ liệu: nến thiếu ngoài cuối tuần/ngày lễ, nến trùng, OHLC sai logic (high < low…), bước nhảy giá bất thường, khoảng trống cuối tuần. Ghi báo cáo chất lượng cho từng cặp. | P0 |
| FR-05 | Thu thập mẫu tick để ước lượng phân phối spread theo giờ trong ngày cho mỗi cặp. | P0 |
| FR-06 | Lưu thông số symbol: digits, point, contract size, tick value, lot min/max/step, stop level, freeze level, swap long/short, chế độ tính swap. Lưu lịch sử thay đổi. | P0 |
| FR-07 | Tạo **data snapshot** bất biến (khoảng thời gian, danh sách cặp, mã băm nội dung) để mọi lần nghiên cứu trỏ về đúng snapshot. | P0 |
| FR-08 | Tự kết nối lại khi mất kết nối MT5, backoff tăng dần, cảnh báo trên UI sau N lần thất bại. | P0 |

### 5.2 Sàng lọc cặp tiền (Pair Screening)
Mục tiêu: xếp hạng cặp tiền theo khả năng giao dịch được trên H1, không phải tìm cặp "chắc thắng".

| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-10 | Tính bộ chỉ số cho mỗi cặp trên cửa sổ thời gian cấu hình được (mặc định 2 năm gần nhất **[ĐỀ XUẤT]**). Danh sách MVP: EURUSD, USDJPY, AUDUSD, GBPUSD. Danh sách cấu hình được để mở rộng sau. | P0 |
| FR-11 | Lọc cứng: loại cặp có chi phí quá cao hoặc dữ liệu kém chất lượng. | P0 |
| FR-12 | Xếp hạng theo điểm tổng hợp có trọng số cấu hình được. Hiển thị từng chỉ số thành phần, không chỉ điểm tổng. | P0 |
| FR-13 | Chạy lại định kỳ (mặc định hàng tháng **[ĐỀ XUẤT]**), lưu lịch sử xếp hạng, cảnh báo khi cặp đang có chiến thuật chạy rơi khỏi nhóm đạt chuẩn. | P1 |
| FR-14 | Sau khi có kết quả nghiên cứu, bổ sung chỉ số "độ nhất quán OOS của chiến thuật" vào xếp hạng (đây mới là thước đo "dễ dự báo" có ý nghĩa). | P1 |
| FR-15 | Tính ma trận tương quan lợi suất H1 (cửa sổ lăn) giữa các cặp, hiển thị và dùng làm đầu vào cho RiskGuard khi mở rộng sang nhiều vị thế đồng thời. | P1 |
| FR-16 | Thêm chỉ số "tỷ lệ tín hiệu khả thi ở lot tối thiểu": % tín hiệu có rủi ro tại 0,01 lot ≤ RK-01. Cặp có ATR quá lớn so với vốn sẽ bị lọc gần hết tín hiệu (mục 3.1). | P0 |

**Bộ chỉ số đề xuất [ĐỀ XUẤT]:**

| Nhóm | Chỉ số | Ý nghĩa |
|---|---|---|
| Chi phí | Tỷ lệ chi phí = (spread trung vị + commission) / ATR(14) H1 trung vị | Chi phí chiếm bao nhiêu phần biên độ một nến. Càng thấp càng tốt. Lọc cứng nếu vượt ngưỡng. |
| Biến động | ATR% trung vị, hệ số biến thiên của ATR theo tháng | Biến động đủ để có lời, và ổn định qua thời gian |
| Cấu trúc | Variance ratio, Hurst exponent, tự tương quan lợi suất | Thiên hướng xu hướng hay đảo chiều. Dùng để ghép cặp với họ chiến thuật phù hợp, không dùng như điểm "tốt/xấu" |
| Ổn định chế độ | Tỷ lệ thời gian ở mỗi regime (trend/range, biến động cao/thấp), tần suất chuyển regime | Thị trường đổi trạng thái thường xuyên thì chiến thuật khó bền |
| Rủi ro gap | Tần suất và độ lớn gap đầu tuần | Rủi ro trượt SL |
| Chất lượng dữ liệu | % nến thiếu, số bất thường | Lọc cứng |
| Hiệu quả chiến thuật (FR-14) | Tỷ lệ cửa sổ walk-forward có lãi, độ lệch PF giữa các cửa sổ | Thước đo trực tiếp nhất của "dễ dự báo" |

### 5.3 Định nghĩa chiến thuật (Strategy Definition)
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-20 | Chiến thuật được định nghĩa **khai báo** (declarative) từ một **thư viện luật cố định**, không phải code tuỳ ý. Mỗi luật có bản cài đặt Python và bản cài đặt MQL5 tương ứng, được kiểm thử parity. | P0 |
| FR-21 | Cấu trúc chiến thuật: bộ lọc (phiên giao dịch, regime, spread) → điều kiện vào lệnh → stop-loss → take-profit/thoát lệnh → quản lý vị thế (trailing, break-even) → khối lượng (theo % rủi ro). | P0 |
| FR-22 | Mỗi tham số có miền giá trị và bước khai báo sẵn, dùng làm không gian tối ưu. | P0 |
| FR-23 | Stop-loss là bắt buộc với mọi chiến thuật. Cấm martingale, grid, nhồi lệnh khi lỗ ở cấp thiết kế thư viện luật. | P0 |
| FR-24 | MVP hỗ trợ 2–3 họ chiến thuật **[CẦN CHỐT]**. Đề xuất: (a) theo xu hướng: giao cắt EMA + lọc ADX, SL/TP theo ATR; (b) breakout: phá vỡ kênh Donchian theo phiên; (c) đảo chiều: RSI/Bollinger trong regime range. | P0 |
| FR-26 | **Bộ lọc tin tức theo lịch** là một thành phần của chiến thuật: không mở lệnh mới trong khoảng [−X, +Y] phút quanh tin quan trọng đã có lịch (mức tác động cao, liên quan đồng tiền của cặp). X, Y, danh sách loại tin là tham số. Dùng được khi chạy thật vì lịch tin công bố trước. Backtest phải áp dụng đúng bộ lọc này trên lịch tin lịch sử. Nguồn lịch tin lịch sử và độ phủ từ 2010 **[CẦN XÁC MINH]** (ứng viên: lịch kinh tế tích hợp của MT5 qua hàm `Calendar*` trong MQL5, xuất ra file cho Python). Nếu không có nguồn đủ phủ, dùng RK-10 nhập tay và ghi rõ hạn chế trong báo cáo. | P1 |
| FR-27 | **Không loại bỏ dữ liệu quanh sự kiện lớn** (khủng hoảng, bầu cử, can thiệp NHTW, flash crash) khỏi backtest và kiểm định. Các sự kiện bất ngờ không lọc trước được khi chạy thật, nên phải nằm trong dữ liệu kiểm định. Báo cáo kiểm định liệt kê riêng hiệu quả trong các giai đoạn này để đánh giá rủi ro. | P0 |
| FR-25 | Chỉ báo chỉ dùng loại có định nghĩa khớp chính xác với hàm built-in MT5 (iMA, iRSI, iATR, iADX, iBands…) hoặc tự cài đặt ở cả hai phía. Giá trị chỉ báo Python phải khớp MT5 trong sai số 1e-6 **[ĐỀ XUẤT]** sau giai đoạn warm-up. | P0 |

### 5.4 Backtest
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-30 | Engine backtest theo nến H1, tín hiệu tại nến đóng, khớp tại giá mở nến kế tiếp. | P0 |
| FR-31 | Mô hình chi phí: spread (theo giờ trong ngày, từ FR-05), commission tài khoản Raw Spread (mặc định 3,5 USD/lot/chiều = 7 USD/lot khứ hồi trên MT5 theo trang Raw Spread chính thức của IC Markets, kiểm tra 2026-11-30; cấu hình được; **chờ đối chiếu sao kê tài khoản thật**), slippage cấu hình được (mặc định bất lợi), swap qua đêm và swap ×3 ngày thứ Tư **[CẦN XÁC MINH ngày ×3 của IC Markets]**. | P0 |
| FR-32 | Xử lý chạm SL/TP trong cùng một nến: khi không xác định được thứ tự, **giả định bất lợi** (SL chạm trước). Đánh dấu số lệnh rơi vào trường hợp này. | P0 |
| FR-33 | Tính khối lượng theo % rủi ro với đúng quy tắc làm tròn lot step, lot min/max và quy đổi tick value sang tiền tệ tài khoản. Làm tròn **xuống** theo lot step. Nếu kết quả < lot min thì **bỏ tín hiệu và ghi lý do**, không bao giờ làm tròn lên. Logic này phải giống hệt trong EA (RiskGuard) và được kiểm parity. | P0 |
| FR-33a | Vốn ban đầu của backtest/walk-forward mặc định bằng vốn tài khoản thật (100 USD), để kết quả phản ánh đúng hiệu ứng lot tối thiểu. | P0 |
| FR-33b | **Vốn ảo (virtual capital):** EA và app có tham số `virtual_capital`. Khi > 0, equity dùng cho tính rủi ro và mọi giới hạn RK = `virtual_capital + (equity hiện tại − equity lúc gắn EA)`. Mục đích: demo 200 USD cho kết quả lọc tín hiệu, khối lượng và drawdown giống hệt tài khoản thật 100 USD. Mặc định `virtual_capital = 100` trên demo, `= 0` (dùng equity thật) trên live. Mốc equity ban đầu lưu trong StateStore. | P0 |
| FR-34 | Xử lý gap cuối tuần: SL khớp tại giá mở nếu giá mở đã vượt SL. | P0 |
| FR-35 | Xuất danh sách lệnh, đường equity, và bộ chỉ số (mục 5.6). | P0 |
| FR-36 | Hiệu năng: một lần backtest một chiến thuật trên một cặp, 10 năm H1 (≈ 62.000 nến), dưới 1 giây **[ĐỀ XUẤT]** để tối ưu khả thi. | P1 |

### 5.5 Tối ưu và Walk-forward
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-40 | Chia dữ liệu: **Holdout** (đoạn cuối, mặc định 20% **[ĐỀ XUẤT]**) bị khoá, không được dùng cho bất kỳ bước tối ưu nào. Phần còn lại dùng cho walk-forward. | P0 |
| FR-41 | Walk-forward lăn (rolling) hoặc mở rộng (anchored): cửa sổ in-sample (IS) tối ưu, cửa sổ out-of-sample (OOS) kế tiếp đánh giá. Kích thước cấu hình được (đề xuất IS 24 tháng, OOS 6 tháng). | P0 |
| FR-42 | Tối ưu tham số bằng grid hoặc random search trong không gian giới hạn. Ghi lại **tổng số cấu hình đã thử** cho mỗi nghiên cứu (dùng để đánh giá rủi ro data-snooping). | P0 |
| FR-43 | Ưu tiên tham số nằm trong "vùng ổn định" (lân cận cũng tốt) thay vì đỉnh đơn lẻ. Báo cáo độ nhạy tham số. | P1 |
| FR-44 | Holdout chỉ được chạy **một lần** cho mỗi phiên bản ứng viên. Hệ thống ghi log và chặn chạy lại trên cùng phiên bản. Nếu ứng viên trượt holdout, sửa đổi phải tạo phiên bản mới, và holdout đó được đánh dấu "đã bị nhìn". | P0 |
| FR-45 | Chạy song song đa tiến trình (multiprocessing), có thể huỷ giữa chừng, có tiến độ trên UI. | P0 |
| FR-46 | Kiểm định thống kê bổ sung: Monte Carlo xáo trộn thứ tự lệnh để ước lượng phân phối max drawdown. | P1 |
| FR-47 | Deflated Sharpe Ratio / kiểm định White's Reality Check. | P2 |

### 5.6 Chỉ số đánh giá
Tất cả chỉ số tính **sau chi phí**.

| Chỉ số | Mô tả |
|---|---|
| Expectancy | Lợi nhuận kỳ vọng mỗi lệnh, theo R (bội số rủi ro) và theo tiền |
| Profit Factor | Tổng lãi / tổng lỗ |
| Max Drawdown | % từ đỉnh equity, và thời gian hồi phục |
| Số lệnh | Tổng và trung bình mỗi tháng |
| Win rate, avg win/avg loss | Chỉ để tham khảo, **không dùng làm tiêu chí duyệt chính** |
| Sharpe, Sortino (theo ngày) | So sánh giữa các ứng viên |
| Tỷ lệ cửa sổ OOS có lãi | Độ nhất quán |
| Tỷ lệ hiệu quả OOS/IS | OOS expectancy / IS expectancy, phát hiện overfitting |
| Chi phí / lợi nhuận gộp | Mức nhạy cảm với chi phí |
| Kiểm tra chịu chi phí | Kết quả khi nhân đôi spread và slippage |

### 5.7 Theo dõi tín hiệu liên tục (Shadow Tracking)
Đáp ứng yêu cầu "dự báo luôn chạy và so sánh với thực tế".

| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-50 | Sau mỗi nến H1 đóng, tính tín hiệu của mọi chiến thuật đang ở trạng thái Candidate/Demo/Live trên dữ liệu mới, ghi lại lệnh giả lập (paper trade). | P0 |
| FR-51 | So sánh định kỳ (mặc định hàng tuần) kết quả paper với phân phối kỳ vọng từ backtest OOS: expectancy, win rate, drawdown nằm trong hay ngoài dải tin cậy. | P0 |
| FR-52 | Phát hiện suy giảm (degradation): cảnh báo khi chỉ số trượt khỏi dải tin cậy, hoặc drawdown vượt mức tệ nhất của Monte Carlo ở phân vị cấu hình được. | P0 |
| FR-53 | Đối soát lệnh thật/demo từ journal của EA với paper trade của app: lệch tín hiệu, lệch giá khớp, lệch slippage thực tế. Đây là nguồn dữ liệu hiệu chỉnh mô hình chi phí. | P0 |
| FR-54 | Cảnh báo suy giảm **chỉ đề xuất** hành động (tạm dừng, tái tối ưu). Không tự động thay đổi chiến thuật đang chạy. | P0 |

### 5.8 Tái tối ưu định kỳ
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-60 | Lập lịch tái tối ưu (mặc định hàng tháng **[ĐỀ XUẤT]**) hoặc kích hoạt bởi cảnh báo suy giảm. | P1 |
| FR-61 | Kết quả là **phiên bản ứng viên mới**, đi lại toàn bộ cổng duyệt. Không bao giờ ghi đè phiên bản đang chạy. | P0 |
| FR-62 | Báo cáo so sánh phiên bản mới với phiên bản đang chạy trên cùng dữ liệu OOS. | P1 |

### 5.9 Registry, phiên bản và duyệt
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-70 | Mỗi phiên bản chiến thuật bất biến, có ID, số phiên bản ngữ nghĩa, mã băm cấu hình, liên kết tới data snapshot, phiên bản code app, phiên bản EA tương thích, và toàn bộ báo cáo kiểm định. | P0 |
| FR-71 | Vòng đời: `Draft → Validated → ParityPassed → DemoForward → Approved → Live → Suspended → Retired`. Chuyển trạng thái chỉ đi theo đường hợp lệ, có điều kiện kiểm tra tự động (mục 9). | P0 |
| FR-72 | Bước `DemoForward → Approved` và `Approved → Live` **bắt buộc con người thao tác** trên UI, nhập lý do, hệ thống ghi audit log (ai, khi nào, phiên bản nào, chỉ số lúc duyệt). | P0 |
| FR-73 | Rollback: kích hoạt lại phiên bản `Approved` trước đó bằng một thao tác, có audit log. | P0 |
| FR-74 | So sánh hai phiên bản bất kỳ: khác biệt tham số và chỉ số. | P1 |

### 5.10 Xuất gói EA (Export)
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-80 | Xuất gói phát hành gồm: file cấu hình chiến thuật `.cfg`, file `.set` tương ứng cho Strategy Tester, file manifest (phiên bản, checksum, phiên bản EA tối thiểu), báo cáo kiểm định tóm tắt. | P0 |
| FR-81 | Cấu hình có trường `mode` = `tester` / `demo` / `live`. Cấu hình `live` chỉ xuất được khi phiên bản ở trạng thái `Approved`, và gắn với **số tài khoản** cụ thể. | P0 |
| FR-82 | Cấu hình có **ngày hết hạn** (mặc định 90 ngày **[ĐỀ XUẤT]**). EA từ chối mở lệnh mới khi hết hạn, buộc review định kỳ. | P1 |
| FR-83 | App có thể triển khai file cấu hình vào thư mục `MQL5\Common\Files\` của terminal, nhưng **không tự gắn EA lên chart live**. Gắn EA lên tài khoản thật là thao tác thủ công của con người. | P0 |

### 5.11 Giao diện (UI)
| Mã | Màn hình | Ưu tiên |
|---|---|---|
| FR-90 | Dashboard: trạng thái kết nối MT5, job đang chạy, cảnh báo, chiến thuật đang Live/Demo và PnL. | P0 |
| FR-91 | Dữ liệu: danh sách cặp, độ phủ lịch sử, báo cáo chất lượng, snapshot. | P0 |
| FR-92 | Sàng lọc cặp: bảng xếp hạng, chỉ số thành phần, lịch sử. | P0 |
| FR-93 | Nghiên cứu: tạo nghiên cứu, chọn họ chiến thuật và cặp, chạy walk-forward, xem kết quả (equity, bảng lệnh, chỉ số theo cửa sổ). | P0 |
| FR-94 | Registry: danh sách phiên bản, trạng thái, cổng đã qua, nút duyệt/rollback/tạm dừng, audit log. | P0 |
| FR-95 | Tracking: paper vs kỳ vọng, đối soát journal EA. | P0 |
| FR-96 | Cài đặt: danh sách cặp, tham số chi phí, ngưỡng cổng duyệt, lịch job, đường dẫn terminal. | P0 |
| FR-97 | Mọi tác vụ dài chạy nền, UI không bao giờ bị treo. | P0 |
| FR-98 | Ngôn ngữ giao diện: **tiếng Anh [ĐÃ CHỐT 2026-12-01]**, thống nhất với CLI, log và báo cáo. | P0 |

### 5.12 CLI
| Mã | Yêu cầu | Ưu tiên |
|---|---|---|
| FR-99 | Mọi chức năng lõi (tải dữ liệu, sàng lọc, nghiên cứu, export, parity test) chạy được qua CLI không cần UI. Phục vụ chạy headless trên VPS, tự động hoá và kiểm thử. Riêng thao tác duyệt Live chỉ có trên UI. | P0 |

---

## 6. Expert Advisor khuôn mẫu (MQL5)

### 6.1 Cấu trúc mô-đun
| Mô-đun | Trách nhiệm |
|---|---|
| `ConfigLoader` | Đọc file `.cfg`, kiểm schema version, checksum, ngày hết hạn, `mode`, số tài khoản. Sai bất kỳ điểm nào thì EA vào trạng thái **Halted**, không giao dịch. |
| `SignalEngine` | Cài đặt thư viện luật (FR-20) bằng MQL5, chỉ tính trên nến đóng (`OnTick` kiểm tra nến mới). |
| `RiskGuard` | Kiểm tra mọi lệnh trước khi gửi theo giới hạn cứng mục 6.2. Có quyền phủ quyết `SignalEngine`. |
| `Execution` | Gửi/sửa/đóng lệnh qua `CTrade`, xử lý mã lỗi trả về, retry có giới hạn với lỗi tạm thời (requote, off quotes), không retry với lỗi logic. |
| `StateStore` | Lưu trạng thái cần thiết qua restart (equity đỉnh, lỗ trong ngày, trạng thái Halted) vào file, khôi phục khi `OnInit`. |
| `Journal` | Ghi mọi sự kiện (tín hiệu, lệnh, từ chối của RiskGuard, lỗi) ra file CSV trong `Common\Files` để app đối soát (FR-53). |

### 6.2 Giới hạn rủi ro cứng (độc lập chiến thuật)
Các giới hạn này là **input của EA**, không nằm trong file cấu hình chiến thuật, để chiến thuật lỗi không thể nới lỏng chúng. Giá trị mặc định dưới đây tính cho vốn 100 USD, DD tối đa 30%, phương án A ở mục 3.1. Mọi giá trị tính theo %, nên khi tăng vốn chỉ cần đổi input, không sửa code.

| Mã | Giới hạn | Đề xuất mặc định (100 USD) |
|---|---|---|
| RK-01 | Rủi ro tối đa mỗi lệnh (% equity), tính tại SL và gồm cả commission | **2,5% [ĐÃ CHỐT]** (mục 3.2). Tín hiệu vượt mức này ở lot tối thiểu bị **từ chối** |
| RK-02 | Lỗ tối đa trong ngày (% equity đầu ngày, theo giờ server) | 5% (≈ 2 lệnh thua) → dừng mở lệnh mới đến hết ngày |
| RK-03 | Drawdown tối đa từ đỉnh equity | **30% [ĐÃ CHỐT]** → **Halted**, đóng lệnh đang mở, chỉ con người mở lại |
| RK-03a | Cảnh báo sớm drawdown | 20% → cảnh báo trên app, không tự dừng |
| RK-04 | Số vị thế mở tối đa (mỗi EA / toàn tài khoản) | 1 / **1** (bắt buộc với 100 USD vì 4 cặp đều chứa USD, mục 3.1) |
| RK-05 | Lot tối đa mỗi lệnh | 0,01 khi vốn < 300 USD |
| RK-06 | Spread tối đa khi vào lệnh | Theo cặp, ví dụ 2× spread trung vị |
| RK-07 | Độ trượt giá tối đa (deviation) | Cấu hình theo cặp |
| RK-08 | Stop-loss bắt buộc, khoảng cách tối thiểu ≥ stop level của broker | Bắt buộc |
| RK-09 | Chặn mở lệnh quanh mở/đóng cửa tuần | Ví dụ 2 giờ cuối thứ Sáu |
| RK-10 | Khung giờ chặn (tin tức quan trọng): danh sách nhập tay, độc lập với bộ lọc tin của chiến thuật (FR-26) | Danh sách do người dùng nhập |
| RK-11 | Magic number riêng cho từng (chiến thuật, cặp). EA chỉ quản lý lệnh của mình | Bắt buộc |
| RK-12 | Kiểm tra loại tài khoản: cấu hình `demo` không chạy trên tài khoản real và ngược lại (`ACCOUNT_TRADE_MODE`) | Bắt buộc |
| RK-13 | Kill switch: một file cờ hoặc GlobalVariable do app/người dùng đặt khiến mọi EA đóng băng mở lệnh mới | Bắt buộc |

### 6.3 Yêu cầu chất lượng EA
- Biên dịch không cảnh báo (`#property strict` tương đương, compiler warnings = 0).
- Không dùng DLL ngoài.
- Xử lý được restart terminal, mất kết nối, đổi chart, thay đổi giờ server mà không mở trùng lệnh.
- Bộ kiểm thử EA chạy trên Strategy Tester với các kịch bản: config lỗi, checksum sai, hết hạn, sai tài khoản, vượt từng giới hạn RK, gap qua SL.

---

## 7. Mô hình dữ liệu

### 7.1 Phân chia lưu trữ
| Loại | Nơi lưu | Lý do |
|---|---|---|
| Nến H1, mẫu tick spread | Parquet, phân vùng theo cặp/năm | Đọc cột nhanh, nén tốt, bất biến theo snapshot |
| Metadata, kết quả, registry, audit | SQLite (WAL) | Giao dịch ACID, truy vấn quan hệ, một file dễ backup |
| Danh sách lệnh của backtest | Parquet, tham chiếu từ SQLite | Khối lượng lớn |
| Cấu hình app | File TOML, validate bằng pydantic | Chỉnh tay được, có schema |

### 7.2 Thực thể chính (rút gọn)
| Bảng | Trường chính |
|---|---|
| `symbols` | symbol, digits, point, contract_size, lot_min/max/step, stop_level, swap_long/short, valid_from |
| `data_snapshots` | id, symbols, from_utc, to_utc, content_hash, created_at |
| `data_quality_reports` | snapshot_id, symbol, missing_bars, anomalies, score |
| `pair_screenings` | id, run_at, window, metrics (JSON), rank |
| `studies` | id, snapshot_id, strategy_family, symbol, wf_config, n_trials, status, code_version |
| `wf_windows` | study_id, idx, is_range, oos_range, best_params, is_metrics, oos_metrics |
| `strategy_versions` | id, semver, family, symbol, params, config_hash, study_id, state, ea_min_version |
| `gate_results` | version_id, gate, passed, metrics, evaluated_at |
| `holdout_access` | version_id, accessed_at (ràng buộc duy nhất, chặn chạy lại) |
| `approvals` | version_id, action, actor, reason, metrics_snapshot, at |
| `paper_trades` | version_id, open/close time & price, pnl, cost breakdown |
| `ea_journal_imports` | version_id, account, event, ticket, price, slippage, at |
| `alerts` | type, severity, version_id, message, acknowledged |
| `jobs` | type, params, status, started/finished, error |

### 7.3 Sao lưu
- Backup tự động SQLite (online backup API) hàng ngày, giữ N bản **[ĐỀ XUẤT N=30]**.
- Parquet bất biến nên chỉ cần sao lưu thêm phân vùng mới.

---

## 8. Giao tiếp App ↔ EA

### 8.1 Hướng App → EA
File cấu hình chiến thuật đặt trong `MQL5\Common\Files\fxapp\strategies\` (thư mục dùng chung mọi terminal, EA đọc bằng cờ `FILE_COMMON`).

### 8.2 Hướng EA → App
File journal CSV trong `MQL5\Common\Files\fxapp\journal\`, app đọc và nhập định kỳ. Bổ sung: app đọc lịch sử deal trực tiếp qua `history_deals_get()` để đối chiếu chéo.

### 8.3 Định dạng file cấu hình **[ĐỀ XUẤT]**
```
schema_version=1
strategy_id=trend_ema_adx
strategy_version=1.3.0
symbol=EURUSD
timeframe=H1
mode=demo
account_login=12345678
expires_utc=2027-03-01T00:00:00Z
magic=230113
rule.entry=ema_cross
rule.entry.fast=21
rule.entry.slow=89
rule.filter.adx_min=22
rule.sl=atr
rule.sl.mult=2.0
...
checksum_sha256=<băm của toàn bộ các dòng phía trên>
```
Lý do không dùng JSON: MQL5 không có parser JSON chuẩn, thêm thư viện ngoài tăng rủi ro. Định dạng `key=value` phẳng đủ cho cấu trúc luật cố định của MVP.

---

## 9. Quy trình kiểm định và cổng duyệt

```
Draft ─G1─► Validated ─G2,G3─► (ứng viên) ─G4─► ParityPassed ─G5─► DemoForward ─G6─► Approved ─(người gắn EA)─► Live
```

Ngưỡng dưới đây là **đề xuất khởi điểm, [CẦN CHỐT]**. Tất cả tính sau chi phí.

| Cổng | Nội dung | Ngưỡng đề xuất | Tự động? |
|---|---|---|---|
| G-1 Kiểm tra tĩnh | Cấu hình hợp lệ, có SL, tham số trong miền, không vi phạm thư viện luật | Pass/fail | Tự động |
| G-2 Walk-forward OOS | Gộp tất cả cửa sổ OOS, mô phỏng vốn 100 USD và lot 0,01 | PF ≥ 1,20; expectancy > 0; MaxDD ≤ 20% (chừa biên 10 điểm so với giới hạn 30%, vì DD thật thường lớn hơn backtest); Monte Carlo: P(DD ≥ 30%) trong 200 lệnh ≤ 20%; ≥ 100 lệnh OOS; ≥ 60% cửa sổ OOS có lãi; OOS/IS efficiency ≥ 0,5; vẫn có lãi khi nhân đôi chi phí | Tự động |
| G-3 Holdout | Chạy một lần duy nhất (FR-44) | PF ≥ 1,10; expectancy > 0; MaxDD ≤ 25% | Tự động |
| G-4 Parity MT5 | Chạy EA với cùng cấu hình trên MT5 Strategy Tester (dòng lệnh, chế độ "1 minute OHLC" hoặc "Every tick based on real ticks"), so với backtest Python | ≥ 95% lệnh khớp thời điểm vào/ra; chênh lệch tổng PnL ≤ 5% | Tự động |
| G-5 Demo forward | Chạy EA trên tài khoản demo IC Markets | Tối thiểu **[CẦN CHỐT]** 8 tuần và 30 lệnh; chỉ số nằm trong dải tin cậy của backtest OOS; không vi phạm RK nào; đối soát tín hiệu EA–app khớp 100% | Tự động đánh giá, **người xác nhận** |
| G-6 Phê duyệt | Người review báo cáo tổng hợp, nhập lý do | Thao tác người | **Chỉ người** |

Lưu ý thống kê: 30 lệnh demo không đủ để chứng minh lợi thế, chỉ đủ để phát hiện sai lệch nghiêm trọng giữa backtest và thực tế. Mục đích chính của G-5 là kiểm tra vận hành và chi phí thực, không phải chứng minh lợi nhuận.

---

## 10. Yêu cầu phi chức năng

| Mã | Hạng mục | Yêu cầu |
|---|---|---|
| NFR-01 | Độ tin cậy | App crash không ảnh hưởng EA. Job bị gián đoạn được đánh dấu thất bại và chạy lại được. Không mất dữ liệu đã ghi (SQLite WAL, ghi theo giao dịch). |
| NFR-02 | Tất định | Cùng snapshot + cấu hình + seed thì kết quả giống hệt bit-for-bit trên cùng phiên bản code. Có test hồi quy kiểm tra điều này. |
| NFR-03 | Truy vết | Mọi kết quả lưu kèm code version (git commit), snapshot hash, config hash. |
| NFR-04 | Audit | Mọi thao tác duyệt, rollback, tạm dừng, sửa ngưỡng cổng duyệt đều có audit log không xoá được từ UI. |
| NFR-05 | Hiệu năng | UI phản hồi < 200 ms. Cập nhật dữ liệu H1 toàn bộ danh sách cặp < 30 giây. Walk-forward một họ chiến thuật trên một cặp, 10 năm, ≤ 10.000 cấu hình: < 15 phút trên CPU 8 nhân **[ĐỀ XUẤT, cần đo]**. |
| NFR-06 | Bảo mật | Không lưu mật khẩu MT5 dạng rõ. Không gửi dữ liệu tài khoản ra ngoài máy. Log không chứa thông tin đăng nhập. |
| NFR-07 | Khả năng quan sát | Log JSON xoay vòng, có mức độ. Cảnh báo hiển thị trên UI và ghi DB. Kênh thông báo ngoài (Telegram/email) **[P2]**. |
| NFR-08 | Khả năng bảo trì | Kiến trúc phân lớp (mục 11), lõi không import PySide6 hay MetaTrader5. mypy strict cho lõi. |
| NFR-09 | Kiểm thử | Độ phủ test ≥ 90% cho backtest, chi phí, khối lượng, chỉ số, risk; ≥ 80% toàn lõi. |
| NFR-10 | Nền tảng | Windows 10/11 64-bit. Lõi chạy được trên Linux/macOS (cho CI), trừ MT5 Gateway. |
| NFR-11 | Thời gian | Toàn bộ thời gian nội bộ lưu UTC. Hiển thị theo múi giờ người dùng. Chuyển đổi giờ server broker có test riêng cho các mốc chuyển DST. |

---

## 11. Cấu trúc mã nguồn **[ĐỀ XUẤT]**

```
D:\Work\Forex\
├── docs\                      # Tài liệu (tài liệu này, ADR, hướng dẫn vận hành)
├── app\                       # Python package
│   ├── pyproject.toml
│   ├── src\fxlab\
│   │   ├── domain\            # Thực thể, value object, quy tắc nghiệp vụ thuần
│   │   ├── indicators\        # Chỉ báo, khớp định nghĩa MT5
│   │   ├── rules\             # Thư viện luật chiến thuật
│   │   ├── backtest\          # Engine, mô hình chi phí, khối lượng
│   │   ├── research\          # Tối ưu, walk-forward, holdout, Monte Carlo
│   │   ├── screening\         # Sàng lọc cặp tiền
│   │   ├── tracking\          # Shadow tracking, đối soát journal
│   │   ├── registry\          # Phiên bản, vòng đời, cổng duyệt, audit
│   │   ├── export\            # Sinh .cfg / .set / manifest
│   │   ├── infra\
│   │   │   ├── mt5\           # MT5 Gateway (adapter thật + fake)
│   │   │   ├── storage\       # SQLite, Parquet, migration
│   │   │   ├── scheduler\
│   │   │   └── tester\        # Điều khiển MT5 Strategy Tester qua dòng lệnh
│   │   ├── services\          # Application services (use case)
│   │   ├── cli\
│   │   └── ui\                # PySide6, chỉ gọi services
│   └── tests\
│       ├── unit\
│       ├── property\
│       ├── golden\            # Kết quả backtest chuẩn để chống hồi quy
│       └── parity\            # So sánh với dữ liệu xuất từ MT5
├── ea\                        # MQL5
│   ├── Experts\FxTemplateEA.mq5
│   ├── Include\FxLab\         # ConfigLoader, SignalEngine, RiskGuard, ...
│   └── tests\                 # Cấu hình kịch bản Strategy Tester
└── tools\                     # Script phụ trợ (xuất giá trị chỉ báo từ MT5 cho parity test)
```

Quy tắc phụ thuộc: `ui`, `cli` → `services` → `domain`, `rules`, `backtest`, … → không phụ thuộc ngược. `infra` cài đặt interface do lõi khai báo.

---

## 12. Chiến lược kiểm thử

| Tầng | Nội dung |
|---|---|
| Unit | Từng chỉ báo, luật, mô hình chi phí, làm tròn lot, quy đổi tiền tệ, chuyển đổi múi giờ |
| Property-based | Bất biến của backtest: equity cuối = vốn đầu + tổng PnL − tổng chi phí; không lệnh nào mở trước khi có tín hiệu; khối lượng luôn trong [lot_min, lot_max] |
| Golden | Bộ dữ liệu cố định + chiến thuật cố định → kết quả lưu sẵn. Mọi thay đổi kết quả phải được review |
| Parity chỉ báo | Script MQL5 xuất giá trị iMA/iRSI/iATR/iADX/iBands từ MT5, so với Python |
| Parity chiến thuật | Cổng G-4, chạy tự động |
| Tích hợp MT5 | Chạy thủ công/định kỳ trên máy Windows có terminal demo (không chạy trong CI) |
| EA | Kịch bản Strategy Tester cho từng giới hạn RK và từng lỗi cấu hình |
| UI | Smoke test bằng pytest-qt cho luồng chính |

CI **[CẦN CHỐT nơi lưu repo]**: chạy lint, type check, unit, property, golden trên mỗi commit.

---

## 13. Lộ trình MVP (milestone)

Thứ tự ưu tiên giảm rủi ro kỹ thuật lớn nhất trước (parity Python–MQL5). Chưa ước lượng thời gian vì phụ thuộc các câu hỏi mở.

| Mốc | Nội dung | Tiêu chí hoàn thành |
|---|---|---|
| M0 | Khung dự án: repo, cấu trúc, tooling, CI, logging, cấu hình, migration | CI xanh, app khởi động rỗng |
| M1 | MT5 Gateway + thu thập dữ liệu + chất lượng dữ liệu + snapshot. **Đo độ sâu lịch sử thực tế của IC Markets** | Dữ liệu H1 các cặp lưu đủ, báo cáo chất lượng |
| M2 | Chỉ báo + parity chỉ báo với MT5 | Sai số ≤ ngưỡng FR-25 |
| M3 | Backtest engine + mô hình chi phí + chỉ số + golden test | Test property/golden xanh |
| M4 | **Spike parity:** EA khuôn mẫu tối thiểu với 1 họ chiến thuật + điều khiển Strategy Tester + so sánh | Đạt ngưỡng G-4 cho 1 chiến thuật |
| M5 | Walk-forward, holdout, tối ưu, sàng lọc cặp | Chạy trọn nghiên cứu qua CLI |
| M6 | Registry, vòng đời, cổng duyệt, audit, export | Đi hết G-1 → G-4 qua CLI |
| M7 | EA hoàn chỉnh: RiskGuard, StateStore, Journal, bộ kịch bản kiểm thử EA | Pass toàn bộ kịch bản RK |
| M8 | Shadow tracking, đối soát journal, cảnh báo suy giảm | Chạy liên tục 1 tuần không lỗi trên demo |
| M9 | UI PySide6 cho toàn bộ luồng | Thao tác được mọi chức năng P0 trên UI |
| M10 | Đóng gói, hướng dẫn vận hành, demo forward test chiến thuật đầu tiên (G-5) | Bản phát hành cài được trên máy sạch |

---

## 14. Câu hỏi mở cần chủ dự án chốt

Sắp xếp theo mức ảnh hưởng tới thiết kế.

| # | Câu hỏi | Ảnh hưởng tới | Đề xuất nếu chưa có ý kiến |
|---|---|---|---|
| Q1 | ~~Loại tài khoản IC Markets~~ | | **Đã chốt: Raw Spread** |
| Q2 | ~~Vốn và drawdown tối đa~~ | | **Đã chốt: 100 USD, DD 30%** |
| Q3 | ~~Danh sách cặp tiền~~ | | **Đã chốt: EURUSD, USDJPY, AUDUSD, GBPUSD** |
| Q15 | ~~Phương án vốn~~ | | **Đã chốt: A, giữ 100 USD và DD 30%, giảm rủi ro/lệnh. Rủi ro 2,5%/lệnh (mục 3.2)** |
| Q16 | Commission thực tế trên tài khoản Raw Spread (đòn bẩy **đã chốt 1:100**) | Mô hình chi phí | **Dùng mức công bố 3,5 USD/lot/chiều.** Đối chiếu với deal đầu tiên trên sao kê demo/live (FR-53); lot min/step đọc bằng `symbol_info()` ở M1 |
| Q4 | Ngưỡng các cổng duyệt G-2 → G-5 có chấp nhận như đề xuất? | Toàn bộ quy trình duyệt | Dùng đề xuất, cho phép chỉnh trong Cài đặt (có audit) |
| Q5 | Thời gian demo forward tối thiểu? | Tốc độ đưa chiến thuật vào live | 8 tuần và ≥ 30 lệnh |
| Q6 | Chọn họ chiến thuật cho MVP (FR-24)? | Phạm vi thư viện luật và EA | Bắt đầu 1 họ (theo xu hướng) để hoàn thành M4, thêm 2 họ còn lại sau |
| Q7 | Có cho giữ lệnh qua đêm và qua cuối tuần? | Chi phí swap, rủi ro gap, RK-09 | Cho qua đêm, không giữ qua cuối tuần |
| Q8 | MT5 live chạy trên PC cá nhân hay VPS? | Yêu cầu vận hành, độ trễ, chế độ headless | VPS Windows gần server IC Markets cho live; PC cho nghiên cứu |
| Q9 | Một cặp chỉ chạy một chiến thuật tại một thời điểm? | Registry, RiskGuard, magic number | Có, MVP giới hạn 1 chiến thuật Live mỗi cặp |
| Q10 | ~~Lọc tin tức~~ | | **Đã chốt hướng:** giữ dữ liệu sự kiện trong kiểm định (FR-27); bộ lọc tin theo lịch là tham số chiến thuật (FR-26, phụ thuộc nguồn lịch tin lịch sử); RK-10 nhập tay làm lớp bảo vệ |
| Q11 | ~~Lưu mã nguồn~~ | | **Đã chốt: Git trong D:\Work\Forex + GitHub private** |
| Q12 | ~~Phân phối app~~ | | **Đã chốt: PyInstaller + bộ cài Inno Setup (Setup.exe, cài/gỡ, shortcut)** |
| Q13 | ~~Ngôn ngữ giao diện~~ | | **Đã chốt: tiếng Anh** |
| Q14 | ~~Đồng tiền tài khoản~~ | | **USD** (sẽ xác minh bằng `account_info()` ở M1) |

---

## 15. Rủi ro dự án

| Rủi ro | Mức | Giảm thiểu |
|---|---|---|
| Vốn 100 USD buộc rủi ro 2,5%/lệnh và SL chặt trên H1; xác suất chạm DD 30% vẫn đáng kể; có thể không đủ tín hiệu khả thi (mục 3.1, 3.2) | Cao | RK-01 = 2,5%, RK-04 = 1 vị thế; G-2 có tiêu chí Monte Carlo; FR-16 đo tín hiệu khả thi; loại cặp thay vì nới trần; thiết kế độc lập mức vốn |
| Logic Python và MQL5 lệch nhau, backtest không phản ánh EA thật | Cao | Thư viện luật cố định, parity chỉ báo (M2), spike parity sớm (M4), cổng G-4 bắt buộc |
| Overfitting, chiến thuật đẹp trên backtest nhưng lỗ thật | Cao | Holdout khoá, walk-forward, đếm số cấu hình thử, kiểm tra chịu chi phí, demo forward, theo dõi suy giảm |
| **Không tìm được chiến thuật nào qua đủ cổng duyệt** | Trung bình–Cao | Đây là kết quả hợp lệ của một hệ thống trung thực, không phải lỗi. Hệ thống phải báo cáo rõ điều này thay vì nới ngưỡng |
| Lịch sử dữ liệu từ broker không đủ dài | Trung bình | Đo ở M1. Nếu thiếu, cân nhắc nguồn dữ liệu bổ sung (cần đánh giá độ khớp với giá IC Markets) |
| Chi phí thực (slippage, spread giờ tin tức) cao hơn mô hình | Trung bình | Mô hình chi phí bảo thủ, đối soát journal để hiệu chỉnh |
| Thư viện `MetaTrader5` thay đổi API hoặc ngừng hỗ trợ phiên bản Python | Thấp–Trung bình | Cô lập trong MT5 Gateway, pin phiên bản |
| Lỗi vận hành (mất điện, mất mạng) khi đang có lệnh | Trung bình | EA luôn đặt SL phía server, VPS cho live, StateStore |

---

## 16. Giai đoạn 2 (định hướng, không thuộc MVP)
- Lớp lọc ML: huấn luyện trên đặc trưng tại thời điểm tín hiệu, xuất ONNX, EA nạp bằng `OnnxCreate`. Áp dụng cùng quy trình walk-forward và cổng duyệt, cộng thêm parity đầu ra mô hình Python–ONNX–MQL5.
- Thông báo ngoài (Telegram/email).
- Lọc tin tức tự động (tải lịch tin trực tiếp khi chạy live).
- Danh mục nhiều chiến thuật, phân bổ rủi ro theo tương quan.
- Kiểm định thống kê nâng cao (Deflated Sharpe, Reality Check) cho toàn bộ pipeline.

### 16.1 Bộ máy tìm kiếm chiến thuật mới (sau MVP, đã được chủ dự án đồng ý)
Mục tiêu: dùng toàn bộ ≈ 16 năm dữ liệu H1 để tìm tổ hợp luật mới. **Mục tiêu là chiến thuật bền vững, không phải chiến thuật "chưa ai dùng".** Chỉ bắt đầu khi pipeline kiểm định MVP (G-1 → G-5) đã chạy ổn định.

Rủi ro chính: quét hàng nghìn tổ hợp trên cùng dữ liệu chắc chắn tìm ra tổ hợp lãi đẹp chỉ do ngẫu nhiên (data snooping). Biện pháp kiểm soát bắt buộc:

| Mã | Biện pháp |
|---|---|
| SR-01 | **Holdout cuối khoá cứng**, tách riêng cho bộ máy tìm kiếm, chỉ dùng **một lần** cho mỗi chiến thuật ứng viên cuối cùng (mở rộng FR-44). |
| SR-02 | **Ghi và phạt theo tổng số tổ hợp đã thử** trên toàn bộ lịch sử tìm kiếm (không chỉ từng lần chạy): Deflated Sharpe Ratio, hoặc White's Reality Check / SPA test. Ứng viên phải vượt ngưỡng đã hiệu chỉnh. |
| SR-03 | **Yêu cầu lý giải kinh tế/hành vi thị trường** cho mỗi quy tắc (ví dụ: động lượng phiên London, đảo chiều sau quá mua). Quy tắc không giải thích được bị loại dù số liệu đẹp. Lý giải được người duyệt ghi vào registry. |
| SR-04 | Không gian tìm kiếm giới hạn trong thư viện luật có parity MQL5 (FR-20), để mọi ứng viên xuất được sang EA khuôn mẫu. |
| SR-05 | **Giữ nguyên dữ liệu sự kiện lớn** (FR-27); bộ lọc tin theo lịch (FR-26) được phép là một thành phần của tổ hợp. |
| SR-06 | Ứng viên đi đủ cổng G-1 → G-6, bao gồm demo forward. Không có lối tắt. |
| SR-07 | Ưu tiên tổ hợp đơn giản (ít tham số); phạt độ phức tạp trong hàm xếp hạng. |

---

## 17. Lịch sử thay đổi
| Phiên bản | Ngày | Nội dung |
|---|---|---|
| 0.1 | 2026-11-30 | Bản nháp đầu tiên |
| 0.2 | 2026-11-30 | Chốt Raw Spread, vốn 100 USD, DD 30%, 4 cặp. Thêm mục 3.1 (ràng buộc vốn), FR-15, FR-16, FR-33a; cập nhật FR-31, FR-33, RK-01→RK-05, G-2, G-3; thêm Q15, Q16 |
| 0.3 | 2026-11-30 | Chốt đòn bẩy 1:100, phương án A, giữ DD 30%. Thêm mục 3.2 (trần SL và đánh đổi); RK-01 3% → 2%, RK-02 6% → 4% |
| 0.4 | 2026-11-30 | Chốt rủi ro 2,5%/lệnh: RK-01 → 2,5%, RK-02 → 5%, trần SL 25 pip (≈ 37–40 pip (theo tỷ giá USDJPY) USDJPY), bổ sung xác suất DD ở 2,5% |
| 0.5 | 2026-11-30 | Commission mặc định theo mức công bố IC Markets (3,5 USD/lot/chiều), chờ đối chiếu sao kê |
| 0.8 | 2026-11-30 | Đính chính spread mục 3.3 (Raw demo 0,0–0,2 pip). Thêm FR-26 (bộ lọc tin theo lịch), FR-27 (giữ dữ liệu sự kiện lớn), mục 16.1 bộ máy tìm kiếm chiến thuật sau MVP (SR-01 → SR-07). Chốt hướng Q10 |
| 0.7 | 2026-11-30 | Bổ sung mục 3.3 kết quả kiểm tra môi trường thực tế (MT5 demo); cập nhật các mục [CẦN XÁC MINH] đã kiểm chứng |
| 0.9 | 2026-12-01 | Chốt Q12 (PyInstaller + Inno Setup) và Q13/FR-98 (UI tiếng Anh) |
| 0.6 | 2026-11-30 | Demo 200 USD; thêm FR-33b vốn ảo 100 USD. Python 3.12 (máy có cả 2.7, dự án pin 3.12). Git + GitHub riêng tư |
