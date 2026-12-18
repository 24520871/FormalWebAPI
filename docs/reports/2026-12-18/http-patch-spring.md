# Pilot dịch WFD `http-patch-spring` sang Lean

Ngày chạy: 18/12/2026

## Tóm tắt

Đã thử dịch **7/7 endpoint** của mẫu WFD `http-patch-spring` (Java Spring) sang Lean 4 bằng Qwen4 AGX, chạy trong `sbx` với workspace riêng cho từng endpoint.

- **5/7 endpoint PASS:** sinh Lean, biên dịch thành công, đúng chữ ký handler, không có từ khóa bị cấm.
- **2/7 endpoint FAIL:** hai biến thể `PATCH /contacts/{id}` (JSON Patch và Merge Patch) đều thất bại ở bước biên dịch Lean sau 3 vòng sửa.
- **Lỗi cắt token đã được khắc phục:** `POST /contacts` và `PUT /contacts/{id}` trước đó bị `finish_reason=length` với `max_tokens=8192`; sau khi tăng lên **16384** và bật `reasoning_effort: off` cả hai đều PASS.
- Đây là kiểm tra **sinh mã + biên dịch + hợp đồng handler**, chưa phải kiểm chứng hành vi đầy đủ: chưa chạy P3 hidden behavior, spec checker, hay differential oracle cho WFD.

## Cấu hình và phạm vi

| Thành phần | Giá trị |
| --- | --- |
| Mẫu | `http-patch-spring` (Java Spring) |
| Model | `qwen4-35b-a3b-agx` |
| Gateway | `https://llm.uithacking.club/v1` |
| Streaming | `stream: true` (bật tự động cho AGX trong `ChatClient`) |
| Giới hạn đầu ra | `16384` token (`harness/config.qwen4.yaml`) |
| Reasoning | `reasoning_effort: off` |
| Workspace | Mỗi endpoint một workspace riêng trong `sbx` |
| Kiểm tra | `lake build`, kiểm tra từ khóa cấm, kiểm tra chữ ký `findContact`/handler contract |
| Không chạy | Spec.lean, Theorem.lean, hidden behavior P3, differential oracle |

Prompt được tách theo từng endpoint: chỉ gồm OpenAPI/facts của endpoint, slice Java liên quan, `Types.lean`, một phần `WebApiBench.Common` và ghi chú framework từ source. Kích thước prompt khoảng **28.9k–35.2k ký tự** tùy endpoint.

## Kết quả tổng hợp

| Endpoint | Handler Lean | Kết quả | Vòng | Thời gian | Ghi chú |
| --- | --- | --- | ---: | ---: | --- |
| `GET /contacts/{id}` | `findContact` | PASS | 1 | 256s | Chạy riêng trước đó, prompt 27.3k ký tự |
| `GET /contacts` | `findContacts` | PASS | 1 | 112s | `lake_ok`, `contract_ok`, không forbidden |
| `POST /contacts` | `updateContact` | PASS | 2 | 122s + 68s | Vòng 0 lỗi biên dịch, vòng 1 sửa và qua; trước đó FAIL do cắt token ở 8k |
| `PUT /contacts/{id}` | `updateContact_put` | PASS | 1 | 116s | Trước đó FAIL do cắt token ở 8k |
| `DELETE /contacts/{id}` | `deleteContact` | PASS | 1 | 105s | `lake_ok`, `contract_ok` |
| `PATCH /contacts/{id}` JSON Patch | `updateContact_patch` | FAIL | 3 | 194s + 154s + 162s | Lỗi Lean syntax/pattern/type; vòng 0 có `partial` |
| `PATCH /contacts/{id}` Merge Patch | `updateContact_patch2` | FAIL | 3 | 156s + 121s + 121s | `List.assocOf?` không tồn tại, `function expected at` |

Tổng: **5 PASS / 2 FAIL**.

## Diễn biến đáng chú ý

### 1. Lỗi `finish_reason=length` ở lần chạy đầu (8192 token)

Ở lần chạy đầu tiên với `max_tokens=8192`:

- `POST /contacts` dừng sau 456s với `EmptyContentError: Model output truncated (finish_reason=length)`.
- `PUT /contacts/{id}` dừng sau 545s với cùng lỗi.
- `PATCH /contacts/{id}` (JSON Patch) qua 3 lần thử: stream kết thúc trước `[DONE]`, HTTP 502, rồi `finish_reason=length`.
- `PATCH /contacts/{id}` (Merge Patch) dừng sau 466s với `finish_reason=length`.

Đây là lỗi chạm giới hạn **đầu ra** của client/harness, không phải gateway chết hay lỗi biên dịch Lean. Nguyên nhân phụ đáng nghi là `reasoning_effort: off` trong config chưa được truyền vào `ChatClient` ở đường dịch.

Sau khi:

- tăng `max_output_tokens` từ `8192` lên `16384`,
- truyền `reasoning_effort: off` vào `ChatClient`,

`POST` và `PUT` đã sinh xong và PASS; hai endpoint PATCH cũng không còn bị cắt token mà chuyển sang lỗi biên dịch Lean thực sự.

### 2. Hai endpoint PATCH vẫn FAIL ở bước biên dịch

- `updateContact_patch` (JSON Patch):
  - Vòng 0: dùng `partial` (bị kiểm tra từ khóa cấm bắt) và lỗi Lean `invalid dotted identifier notation`, `invalid patterns`, `unknown identifier`.
  - Vòng 1–2: đã bỏ `partial` nhưng vẫn còn lỗi pattern/type mismatch và `unknown identifier`.
- `updateContact_patch2` (Merge Patch):
  - Lỗi `invalid field 'assocOf?'` — model gọi `List.assocOf?` không có trong môi trường Lean 4.15/Common hiện tại.
  - Lỗi `function expected at` ở cùng vị trí sau các vòng sửa.

Đây là lỗi sinh mã Lean của model (helper không tồn tại, sai cú pháp/kiểu), không phải lỗi API, key hay giới hạn token.

## Verifier hiện tại có dùng chung không?

**Không.** Bộ verifier differential hiện tại là riêng cho VAmPI:

- `benchmarks/vampi/verification/differential/oracle.py` hardcode raw VAmPI và chạy app Flask VAmPI.
- `routes.py` đọc manifest và task T1 của VAmPI; `REQUEST_TYPES` gắn với các kiểu request VAmPI.
- `lean_side.py` hardcode namespace `VampiFormal.Common`, `State` với `users`/`books`, fixture và oracle JWT/regex/SQL/schema/bind của VAmPI.
- `run.py` mặc định dùng input/thư mục kết quả VAmPI và fingerprint raw VAmPI.

Chỉ định dạng JSONL trong `inputs.py` là tương đối tổng quát. Với WFD hiện mới có kiểm tra biên dịch + hợp đồng handler; muốn chấm hành vi WFD cần viết adapter oracle/Lean-side riêng cho Java Spring/WFD.

## Nguồn kết quả

- Lần chạy đủ 7 endpoint (8192 token):
  - `results/raw_outputs/wfd_all_endpoints_qwen/run-20261218T053036Z-b44c36/`
  - Riêng `findContact`: `results/raw_outputs/wfd_endpoint_qwen/run-20261218T052012Z-a90101/`
- Lần retry với 16384 token + `reasoning_effort: off`:
  - `results/raw_outputs/wfd_retry16k_qwen/run-20261218T065522Z-aa3b45/`
  - `handlers/updateContact/result.json`
  - `handlers/updateContact_put/result.json`
  - `handlers/updateContact_patch/result.json`
  - `handlers/updateContact_patch2/result.json`
- File Lean sinh ra nằm trong workspace riêng của từng endpoint:
  - `results/raw_outputs/wfd_retry16k_qwen/run-20261218T065522Z-aa3b45/handlers/<handler>/workspace/WebApiBench/HttpPatchSpring/Impl/Endpoint_<handler>.lean`
  - Snapshot từng vòng: `handlers/<handler>/<handler>.round-<n>.lean`

## Hạn chế và việc tiếp theo

- **Chưa chứng minh đúng hành vi:** 5 endpoint PASS chỉ xác nhận biên dịch và đúng chữ ký; chưa có test đối chiếu response/state với app Spring thật.
- **Hai endpoint PATCH cần sửa:** cần cung cấp helper phù hợp hoặc điều chỉnh prompt để model không dùng API Lean không tồn tại (`List.assocOf?`), rồi chạy lại.
- **Chưa chạy P3 hidden behavior/spec checker** cho mẫu WFD; nếu muốn đưa vào dataset cần làm đủ các bước pipeline P3/P4/P6 và kiểm chứng độc lập.
- **Chưa có verifier differential dùng chung:** cần thiết kế adapter cho WFD/Java Spring nếu muốn chấm điểm hành vi tự động.
