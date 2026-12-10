# Báo cáo Day 24 · Track 3 · Duong Quang Bao · 2A202603362

Fork: https://github.com/wadiobao/K5-L3-Track3-Day24-DuongQuangBao-2A202603362-MCP-A2A-AI-Gateway

## 0. Dự đoán (viết và commit TRƯỚC khi chạy thí nghiệm)

Commit dự đoán: sẽ được ghi sau commit mục này.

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
| `fault=0` | chờ workflow_sha | chờ | chờ | chờ | chờ | chờ |
| `fault=0.05` | chờ workflow_sha | chờ | chờ | chờ | chờ | chờ |
| `fault=0.2` | chờ workflow_sha | chờ | chờ | chờ | chờ | chờ |

Giải thích bằng số sẽ được cập nhật sau khi chạy và so sánh các điều kiện.

## 2. Naive so với resilient (`day24 simulate`)

Được chờ kết quả `day24 simulate` để điền bảng.

Một kịch bản naive crash hoặc gọi trùng và cơ chế resilient được cập nhật sau khi chạy mô phỏng offline.

## 3. Phân tích 3 case

### 3.1 Một case `insufficient_evidence`

Case 7 dùng order agent gọi `get_order` cho đơn tham chiếu. Evidence ref và kết luận được kiểm tra sau lần chạy cuối.

### 3.2 Một case có `data_conflicts`

Bộ dữ liệu công khai không tạo khác biệt đáng kể giữa order và shipment trong lần quét hiện tại. Đây là mô phỏng data conflict nên cần ghi nhận giới hạn và kiểm tra policy.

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
