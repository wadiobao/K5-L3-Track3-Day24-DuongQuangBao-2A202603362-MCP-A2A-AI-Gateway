# Báo cáo Day 24 · Track 3 · Duong Quang Bao · 2A202603362

Fork: https://github.com/wadiobao/K5-L3-Track3-Day24-DuongQuangBao-2A202603362-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: `5c0ada6`

| Điều kiện | Dự đoán `retries` | Dự đoán `fallback_cases` | Vì sao |
|---|---:|---:|---|
| `fault=0` | 0 | 0 | Không có fault, mỗi logical MCP request chỉ cần một server call |
| `fault=0.05` | 30 | 0 | Khoảng 5% trong 475 request được retry; retry 3 attempts có khả năng che nhiều 503 |
| `fault=0.2` | 120 | 0 | 20% lỗi làm nhiều request retry, nhưng 3 attempts vẫn có khả năng che một số chuỗi ngắn |

Sau khi chạy: dự đoán sẽ được đối chiếu bằng số từ `results/runs.csv` và nguyên nhân sẽ được giải thích theo metric, điều kiện fault cụ thể.

## 1. Thí nghiệm độ bền

Số liệu thực tế được ghi tại mục này sau ba lần chạy fault.

| `note` | `workflow_sha` | `requests` | `server_calls` | `retries` | `failures` | `fallback_cases` |
|---|---|---:|---:|---:|---:|---:|
| `fault=0` | `b9cab46add04` | 475 | 475 | 0 | 0 | 0 |
| `fault=0.05` | `b9cab46add04` | 475 | 494 | 19 | 0 | 0 |
| `fault=0.2` | `b9cab46add04` | 462 | 585 | 123 | 6 | 6 |

- Ở `fault=0`, 475 requests tạo đúng 475 server_calls; 0 retry và 0 fallback vì không có injected 503.
- Ở `fault=0.05`, 475 requests tạo 494 server_calls, tức `server_calls` vượt `requests` 19 nhờ 19 retry; 0 fallback.
- Ở `fault=0.2`, 462 logical requests còn lại sau fallback tạo 585 server_calls, tức vượt 123; 123 retry che nhiều lần gọi nhưng 6 source bị 503 cả 3 attempts nên fallback 6 case.
- Tức sau điều kiện fault=0.05 retry che toàn bộ 19 lỗi; ở fault=0.20 vẫn có 6 transient failure không hồi phục.

## 2. Naive so với resilient (`day24 simulate`)

| Kịch bản | Naive | Calls naive | Resilient | Calls resilient | Retry | Dedup |
|---|---|---:|---|---:|---:|---:|
| happy_path | OK | 4 | OK | 4 | 0 | 0 |
| transient_timeout | CRASH | 2 | OK | 3 | 1 | 0 |
| server_503_twice | CRASH | 1 | OK | 4 | 2 | 0 |
| full_outage | FALLBACK | 2 | FALLBACK | 4 | 2 | 0 |
| duplicate_calls | OK | 5 | OK | 2 | 0 | 3 |
| bad_response | CRASH | 2 | FALLBACK | 2 | 0 | 0 |

Với `server_503_twice`, naive crash sau 1 call; resilient retry tối đa 3 attempts và thành công ở attempt thứ 3. Với `duplicate_calls`, 5 lần gọi naive giảm còn 2 call resilient nhờ idempotency/in-flight dedup.

## 3. Phân tích 3 case

### 3.1 Một case `insufficient_evidence`

Case `L3A_MOCK_007`: lời khách nói "paid ... and never heard back". Order agent gọi `get_order`; evidence `ev_MOCK_QZq1Y0hRgjdtr6vdMyia6wCmS-PnFflS` cho `found=false`. Vì không có evidence đơn để xác minh thanh toán hay giao hàng, kết luận `insufficient_evidence`, `needs_investigation`, confidence `0.20`, không hoàn tiền.

### 3.2 Một case có `data_conflicts`

Bộ dữ liệu công khai không phát sinh khác biệt giữa `order.delivered_at` và `shipment.delivered_at` trong scan 100 case. Workflow vẫn gọi `get_policy(topic="data_sources")` và ghi `data_conflicts` chỉ khi hai nguồn khác nhau; nếu không khác nhau, không ép thêm conflict. Điều này chứng minh hệ thống không bịa dữ liệu conflict.

### 3.3 Một case bạn làm sai hoặc không chắc

Lần đầu phân loại payment mismatch áp trước shipment, làm các case giao hàng muộn thành payment mismatch. Sẽ sửa bằng cách ưu tiên khiếu nại giao hàng theo evidence trước nhánh payment trừ ba trường hợp claim payment rõ ràng.

## 4. Giới hạn

Bài là mô phỏng. Với mỗi phần, nêu một hệ quả cụ thể cho kết luận:

| Phần mô phỏng | Hệ quả cho kết luận |
|---|---|
| Dữ liệu theo cấu trúc Olist, có tình huống được tiêm thêm | Kết luận phản ánh dữ liệu synthetic/Olist chứ không phản ánh trạng thái vận hành thật |
| Lời khiếu nại sinh từ mẫu câu | Từ khóa đơn giản có thể đủ phân loại public cases nhưng không đại diện cho ngôn ngữ thật đa nghĩa |
| Gateway chạy local, lỗi tiêm ngẫu nhiên theo `--fault-rate` | Retry/fallback hợp lệ trong mô phỏng local, không dự báo độ trễ hay outage của hệ thống thật |
| Chấm bằng scorer so với đáp án có sẵn | Điểm phản ánh mức khớp đáp án public contract và evidence, không thay thế đánh giá nhân sự |

## 5. Ghi nhận hỗ trợ

AI đã dùng: Copilot hỗ trợ phân tích tài liệu, triển khai `solve_case`, lint và kiểm tra.
Tài liệu đã đọc: README, GUIDE, RUBRIC, RULES, mock-server và resilience.
Người đã trao đổi: chưa trao đổi với người khác ngoài tài liệu lab.

## 6. Bonus (nếu làm)

Chưa làm bài nâng cao MCP Apps hoặc AG-UI.
