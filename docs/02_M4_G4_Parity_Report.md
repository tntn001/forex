# Biên bản M4: spike parity (cổng G-4)

**Ngày:** 2026-11-30 · **Commit:** 8a079ad, 99e7cf9 · **Quyết định của chủ dự án:** chấp nhận G-4 kèm hai hạn chế đã biết của Strategy Tester (mục 3).

## 1. Cấu hình chạy

- Chiến thuật: cắt EMA 21/89, lọc ADX(14) ≥ 20, SL = 1,5 × ATR(14), TP = 3 × ATR(14). Mỗi lần cắt ngược chiều đóng lệnh.
- Rủi ro: 2,5%/lệnh, DD tối đa 30%, lỗ ngày 5%, chặn vào lệnh 2 giờ cuối thứ Sáu (giờ server).
- Tài khoản: vốn 100 USD, đòn bẩy 1:100, phí hoa hồng 3,5 USD/lot/chiều.
- Dữ liệu: H1, 2024-01-01 → 2026-11-01. Tester ở chế độ "1 minute OHLC".
- Lệnh chạy: `uv run fxlab parity strategy -s <SYM> --from 2024-01-01 --to 2026-11-01` (đóng MT5 trước khi chạy).
- Phía Python dùng lại giá của các tick mà tester giao dịch được, do EA xuất ra.

## 2. Kết quả

| Cặp | Lệnh Python / EA | Entry khớp | Exit khớp | Chênh PnL | Theo ngưỡng G-4 |
|---|---|---|---|---|---|
| EURUSD | 125 / 125 | 100% | 99,2% | 0,3% | Đạt |
| GBPUSD | 108 / 109 | 99,1% | 99,1% | 18,0% | Không đạt PnL |
| USDJPY | 86 / 89 | 96,6% | 96,6% | 47,8% | Không đạt PnL |
| AUDUSD | 89 / 130 | 68,5% | 68,5% | 2,0% | Không đạt khớp lệnh |

Mục tiêu M4 ("đạt ngưỡng G-4 cho 1 chiến thuật") đạt trên EURUSD.

## 3. Hạn chế đã biết của Strategy Tester

Đã soát từng lệnh lệch trên ba cặp còn lại. Mọi chênh lệch đều bắt nguồn từ hai hành vi sau của tester. Ở cả hai, Python cố ý thận trọng hơn và gần với khi chạy thật hơn, nên engine giữ nguyên cách xử lý.

| # | Tình huống | Tester | Python | Ví dụ |
|---|---|---|---|---|
| L-1 | Giá mở cửa đầu tuần nhảy qua SL (gap) | Khớp đúng tại giá SL | Khớp tại giá mở cửa sau gap (`sl_gap`) | GBPUSD 2026-05-10: tester lỗ 2,53, Python lỗ 5,88 |
| L-2 | Cùng một nến H1 chạm cả SL lẫn TP | Theo đường giá M1, có khi ra TP | Mặc định SL trước (`ambiguous`) | AUDUSD 2025-04-02, USDJPY 2026-01-21 |

**Lệch dây chuyền.** Sau L-1 hoặc L-2, số dư hai bên khác nhau. Vì khối lượng lệnh tính theo số dư, tín hiệu gần ngưỡng có thể bị từ chối `risk_too_high` ở một bên mà không ở bên kia. Ngưỡng DD 30% cũng có thể bị chạm ở một bên. Ví dụ AUDUSD: Python dừng ngày 2025-06-16, còn tester chạy tiếp, nên tester có thêm 41 lệnh.

Ngoài L-1, L-2 và các lệch dây chuyền này, mọi lệnh đều khớp theo từng nến H1.

## 4. Đề xuất cho tài liệu yêu cầu (v0.9)

1. Ghi L-1 và L-2 vào mục 9 (G-4) như những khác biệt được phép.
2. Tiêu chí "chênh lệch tổng PnL ≤ 5%" tính trên tổng PnL nên rất nhạy khi tổng gần 0. Ví dụ GBPUSD có tổng khoảng -3 USD: chỉ lệch 0,68 USD đã thành 18%. Có thể đổi mẫu số sang tổng giá trị tuyệt đối PnL của các lệnh, hoặc sang vốn ban đầu.
