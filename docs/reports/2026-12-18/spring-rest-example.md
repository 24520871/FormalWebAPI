# Pilot dịch WFD `spring-rest-example` sang Lean

Ngày chạy: 18/12/2026

## Tóm tắt

Đã thử dịch **9/9 endpoint** của mẫu WFD `spring-rest-example` (Java Spring) sang Lean 4 bằng Qwen4 AGX trong `sbx`, mỗi endpoint một workspace riêng, chạy tuần tự theo 3 đợt.

- **9/9 endpoint PASS:** sinh Lean, `lake build` thành công, đúng chữ ký handler, không có từ khóa bị cấm.
- Không có lỗi HTTP 503/502, không có lỗi cắt token (`finish_reason=length`).
- Cấu hình: `max_output_tokens=16384`, `reasoning_effort=off`, streaming bật cho AGX.
- Đây là kiểm tra **sinh mã + biên dịch + hợp đồng handler**, chưa phải kiểm chứng hành vi đầy đủ: chưa chạy P3 hidden behavior, spec checker hay differential oracle cho WFD.

## Cấu hình và phạm vi

| Thành phần | Giá trị |
| --- | --- |
| Mẫu | `spring-rest-example` (Java Spring) |
| Model | `qwen4-35b-a3b-agx` |
| Gateway | `https://llm.uithacking.club/v1` |
| Streaming | `stream: true` |
| Giới hạn đầu ra | `16384` token |
| Reasoning | `reasoning_effort: off` |
| Workspace | Mỗi endpoint một workspace riêng trong `sbx` |
| Kiểm tra | `lake build`, kiểm tra từ khóa cấm, kiểm tra chữ ký handler |
| Không chạy | Spec.lean, Theorem.lean, hidden behavior P3, differential oracle |

Prompt được tách theo từng endpoint: gồm facts/OpenAPI của endpoint, slice Java liên quan (controller đầy đủ + các file dependency/slice), `Types.lean`, một phần `WebApiBench.Common` và ghi chú framework từ source. Kích thước prompt khoảng **29.5k–38.8k ký tự** tùy endpoint.

## Kết quả tổng hợp

| Endpoint | Handler Lean | Kết quả | Vòng | Thời gian | Ghi chú |
| --- | --- | --- | ---: | ---: | --- |
| `GET /api/problem/{code}` | `getProblemByCode` | PASS | 2 | 87s + 34s | Vòng 0 lỗi biên dịch, vòng 1 sửa và qua |
| `POST /api/problem/{code}` | `saveProblem` | PASS | 1 | 92s | `lake_ok`, `contract_ok`, không forbidden |
| `DELETE /api/problem/{code}` | `deleteProblem` | PASS | 1 | 54s | `lake_ok`, `contract_ok` |
| `DELETE /api/problem/{code}/all` | `deleteAllProblem` | PASS | 1 | 73s | `lake_ok`, `contract_ok` |
| `GET /api/project/{code}` | `getProject` | PASS | 1 | 72s | `lake_ok`, `contract_ok` |
| `POST /api/project` | `createProject` | PASS | 3 | 114s + 60s + 57s | 2 vòng lỗi biên dịch, vòng 3 qua |
| `DELETE /api/project/{code}` | `deleteProject` | PASS | 1 | 61s | `lake_ok`, `contract_ok` |
| `PUT /api/project/{code}` | `updateProject` | PASS | 1 | 106s | `lake_ok`, `contract_ok` |
| `POST /api/subproblem` | `saveSubProblem` | PASS | 1 | 116s | `lake_ok`, `contract_ok` |

Tổng: **9 PASS / 0 FAIL**.

## Đợt chạy

- **Đợt 1:** `getProblemByCode`, `saveProblem`, `deleteProblem` — PASS cả 3.
- **Đợt 2:** `deleteAllProblem`, `getProject`, `createProject` — PASS cả 3.
- **Đợt 3:** `deleteProject`, `updateProject`, `saveSubProblem` — PASS cả 3.

Hai endpoint cần sửa lỗi biên dịch:

- `getProblemByCode`: vòng 0 lỗi Lean, vòng 1 model sửa và biên dịch qua.
- `createProject`: hai vòng đầu lỗi Lean, vòng 3 qua.

Không endpoint nào bị cắt token ở cấu hình 16k, khác với hai endpoint `POST`/`PUT` của `http-patch-spring` ở lần chạy 8k trước đó.

## Ghi chú về ghi chú framework trong prompt

Các endpoint dùng chung bộ ghi chú suy ra từ source:

- Không có authentication/role check trong controller.
- Router đã kiểm tra method, path template và media type.
- Các bảng State: `problemTable`, `projectTable`, `subProblemTable`.
- Mapping exception theo source: `DataFormatException` → 400, `ResourceNotFoundException`/`NotDefineException` → 404, `ElementNullException` → 501, `InternerServerError` → 500; lỗi `@Valid` body → 400 trước handler.
- Dùng `s.oracle.now` cho timestamp nếu cần; giữ nguyên side effect lên state.

## Hạn chế

- Chưa chứng minh đúng hành vi: 9 PASS chỉ xác nhận biên dịch và đúng chữ ký handler; chưa có test đối chiếu response/state với app Spring thật.
- Chưa chạy P3 hidden behavior/spec checker cho mẫu WFD.
- Chưa có verifier differential dùng chung cho WFD/Java Spring; bộ verifier hiện tại là riêng cho VAmPI.

## Nguồn kết quả

- Run: `results/raw_outputs/wfd_spring_rest_qwen/run-20261218T072326Z-345ebe/`
- Log từng đợt: `driver-batch1.log`, `driver-batch2.log`, `driver-batch3.log`
- Kết quả từng handler: `handlers/<handler>/result.json`
- Snapshot Lean từng vòng: `handlers/<handler>/<handler>.round-<n>.lean`
- File Lean cuối trong workspace:
  `handlers/<handler>/workspace/WebApiBench/SpringRestExample/Impl/Endpoint_<handler>.lean`
