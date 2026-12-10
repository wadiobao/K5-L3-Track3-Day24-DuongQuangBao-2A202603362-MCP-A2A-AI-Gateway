# Architecture Record · Day 24 · Track 3

Cập nhật tài liệu này cùng source; thay mọi ô `TODO` và mọi đoạn hướng dẫn bằng thiết kế của bạn. Mục tiêu là mô tả quyết định có thể kiểm chứng, không ghi prompt bí mật hoặc chain-of-thought.

## 1. System overview

Luồng xử lý của mỗi case là:

```text
inputs/<case_id>.json
  -> Coordinator đọc case_id và referenced_order_ids
  -> MCP Evidence Gateway qua ResilientGateway
  -> Order, Payment, Shipment, Refund, Policy specialists
  -> Verifier kiểm money/ref/evidence/confidence
  -> outputs/<case_id>.json + traces/trace.jsonl
```

Coordinator không tự đọc file dữ liệu của server. Mọi dữ liệu nghiệp vụ đều đến qua MCP. Trace ghi
nhận case_received và case_finalized ở CLI; workflow ghi các giao việc và bàn giao ở giữa.

## 2. Agent ownership

| Actor | Input | Trách nhiệm | Output/handoff |
| --- | --- | --- | --- |
| Coordinator | `case`, gateway, trace | Chọn thứ tự agent, ghép output | `task_assigned`, `handoff` |
| Order/item | `case_id`, `order_id` | Gọi `get_order`, `get_order_items` | Order found/not found, item/seller |
| Payment | `case_id`, `order_id` | Gọi `get_payments` | Capture, split, duplicate, mismatch |
| Shipment | `case_id`, `order_id` | Gọi `get_shipment` | Ngày giao, giao muộn, trách nhiệm hãng |
| Refund | `case_id`, `order_id` | Gọi `get_refunds` | Pending hoặc failed refund |
| Policy | `case_id`, `topic` | Gọi `get_policy` | Luật refund/payment/delivery/data source |
| Verifier | Output nháp và refs | Kiểm schema nghĩa vụ, tổng tiền, evidence | PASS hoặc hạ cấp |

Nêu rõ actor nào được quyền gọi tool nào. Tránh cho mọi agent quyền truy vấn tất cả tool nếu không cần thiết.

## 3. Giao tiếp giữa các agent

Coordinator tương tác bằng event envelope có `case_id`, `actor`, `target`, `decision_code` và refs.
Mỗi agent chỉ nhận case_id/entity đang thuộc case đó. Handoff xảy ra sau khi đã xử lý kết quả của
tool; không có vòng lặp hay gọi lại do thứ tự specialist cố định.

Task timeout, retry và idempotency thuộc `ResilientGateway`, không thuộc từng agent.
Agent không ghi prompt hoặc chain-of-thought vào trace.

## 4. Evidence lifecycle

MCP response được `EvidenceGateway` kiểm theo evidence contract trước khi đến gateway resilient.
Mỗi evidence_ref chỉ lưu trong phạm vi case hiện tại, được emit bằng `tool_result_consumed` ngay
khi agent dùng evidence để suy luận và cuối cùng được đính kèm vào output.
Gateway có negative cache theo case/tool/args; `forget_case()` xóa cache sau khi case kết thúc,
nên ref không tái sử dụng sang case khác.

## 5. Failure policy

| Failure | Retry? | Fallback | Trace event/code |
| --- | --- | --- | --- |
| MCP timeout / 5xx / 429 | Có: tối đa 3 lần, exponential backoff + jitter, `call_timeout` 60s (`resilience.py`) | Hết lần retry thì `GatewayError(transient)`, case ra `insufficient_evidence` (`fallback.py`) | `verification_completed`, `FALLBACK_TOOL_TRANSIENT` |
| Not found | Không: cache âm theo idempotency key | `try_call` để agent hạ cấp kết luận, hoặc fallback của CLI | `FALLBACK_TOOL_NOT_FOUND` |
| Response sai evidence contract | Không | Fallback, không dùng dữ liệu đó | `FALLBACK_TOOL_INVALID_RESPONSE` |
| LLM lỗi / timeout / JSON hỏng | Failover qua provider kế tiếp, circuit breaker (`llm_gateway.py`) | Rule fallback bắt buộc | Không trace prompt; ghi `provider` vào attributes nếu cần |
| Source conflict | Không retry | Dùng shipment làm nguồn authoritative cho delivered_at, ghi `data_conflicts` | `policy_decided`/handoff |
| Invalid specialist result | Không retry | Verifier hạ cấp thành insufficient_evidence | `verification_completed`, `DOWNGRADED_INSUFFICIENT_EVIDENCE` |

Kiểm thử offline: `day24 simulate` và `pytest` (xem `docs/resilience.md`).

Retry phải có giới hạn và idempotent. Không chuyển missing evidence thành dữ liệu phỏng đoán.

## 6. Verification invariants

Trước finalize, verifier kiểm:

- Tổng `refund_lines` bằng `recommended_refund_brl`, làm tròn BRL 2 chữ số.
- `no_action` không có refund; `action_required` có action phù hợp.
- Mọi evidence_ref là ref trong case và đã xuất hiện ở `tool_result_consumed`.
- Entity IDs thuộc evidence và không chứa seller khi items rỗng.
- `insufficient_evidence` dùng confidence thấp, không hoàn tiền.
- Confidence nằm trong [0,1] và phản ánh mức chắc chắn.

Nếu không thỏa bất kỳ invariant nào, kết luận bị hạ cấp thay vì đoán dữ liệu.

## 7. Reproducibility

Lab chạy với Python 3.12, dependency pinning trong `pyproject.toml` và `poetry.lock`.
Gateway MCP local chạy tại `MCP_ENDPOINT`; retry và jitter dùng `RetryPolicy` mặc định:
3 attempts, 0.5 giây base delay, tối đa 8 giây. Bộ chạy là CPU-only.

Lệnh reproducibility:

```sh
pytest -q
day24 mock-server
day24 run --note "dev"
day24 run --note "final"
day24 package
day24 verify --mssv 2A202603362
```
