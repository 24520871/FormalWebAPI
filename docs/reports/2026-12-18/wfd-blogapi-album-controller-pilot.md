# Pilot dịch WFD `blogapi-AlbumController` sang Lean

Ngày chạy: 18/12/2026

## Tóm tắt

Đã thử dịch **5/5 endpoint** của mẫu WFD `blogapi-AlbumController` (Java Spring) sang Lean 4 bằng Qwen4 AGX trong `sbx`, mỗi endpoint một workspace riêng, chạy tuần tự theo 2 đợt.

- **4/5 endpoint PASS:** sinh Lean, `lake build` thành công, đúng chữ ký handler, không có từ khóa bị cấm.
- **1/5 endpoint FAIL:** `PUT /api/albums/{id}` (`updateAlbum`) lỗi biên dịch Lean sau 3 vòng sửa.
- Không có lỗi HTTP 503/502, không có lỗi cắt token (`finish_reason=length`).
- Cấu hình: `max_output_tokens=16384`, `reasoning_effort=off`, streaming bật cho AGX.
- Đây là kiểm tra **sinh mã + biên dịch + hợp đồng handler**, chưa phải kiểm chứng hành vi đầy đủ: chưa chạy P3 hidden behavior, spec checker hay differential oracle cho WFD.

## Cấu hình và phạm vi

| Thành phần | Giá trị |
| --- | --- |
| Mẫu | `blogapi-AlbumController` (Java Spring) |
| Model | `qwen4-35b-a3b-agx` |
| Gateway | `https://llm.uithacking.club/v1` |
| Streaming | `stream: true` |
| Giới hạn đầu ra | `16384` token |
| Reasoning | `reasoning_effort: off` |
| Workspace | Mỗi endpoint một workspace riêng trong `sbx` |
| Kiểm tra | `lake build`, kiểm tra từ khóa cấm, kiểm tra chữ ký handler |
| Không chạy | Spec.lean, Theorem.lean, hidden behavior P3, differential oracle |

Prompt tách theo endpoint, khoảng **40.7k–43.5k ký tự**: gồm controller đầy đủ, slice Java liên quan (service/repository/utils), `Types.lean`, `WebApiBench.Common` (có Auth/Oracle) và ghi chú framework từ source. Các file model entity được lược khỏi prompt vì `Types.lean` đã định nghĩa sẵn shape.

## Kết quả tổng hợp

| Endpoint | Handler Lean | Kết quả | Vòng | Thời gian | Ghi chú |
| --- | --- | --- | ---: | ---: | --- |
| `GET /api/albums` | `getAllAlbums` | PASS | 1 | 114s | `lake_ok`, `contract_ok`, không forbidden |
| `POST /api/albums` | `addAlbum` | PASS | 3 | 110s + 47s + 48s | 2 vòng lỗi biên dịch, vòng 3 qua |
| `PUT /api/albums/{id}` | `updateAlbum` | FAIL | 3 | 125s + 65s + 61s | Lỗi cú pháp Lean và `application type mismatch` |
| `DELETE /api/albums/{id}` | `deleteAlbum` | PASS | 1 | 97s | `lake_ok`, `contract_ok` |
| `GET /api/albums/{id}/photos` | `getAllPhotosByAlbum` | PASS | 1 | 136s | `lake_ok`, `contract_ok` |

Tổng: **4 PASS / 1 FAIL**.

## Đợt chạy

- **Đợt 1:** `getAllAlbums`, `addAlbum`, `updateAlbum` — 2 PASS, 1 FAIL.
- **Đợt 2:** `deleteAlbum`, `getAllPhotosByAlbum` — PASS cả 2.

Chi tiết lỗi `updateAlbum`:

- Vòng 0: lỗi cú pháp Lean (`expected alternative right-hand-side to start in a column ...`).
- Vòng 1–2: lỗi `application type mismatch` tại cùng vị trí; model chưa sửa được qua 3 vòng.
- Không phải lỗi cắt token hay lỗi gateway.

## Ghi chú framework trong prompt

- `SecutiryConfig`: `GET /api/**` được `permitAll`; các request khác cần xác thực (401 nếu chưa đăng nhập).
- `POST /api/albums` yêu cầu `ROLE_USER`; `PUT`/`DELETE /api/albums/{id}` yêu cầu `ROLE_USER` hoặc `ROLE_ADMIN` (403 nếu sai role).
- Ownership check trong service: chủ album hoặc `ROLE_ADMIN`; nếu không thì ném `BlogapiException(UNAUTHORIZED)` → 401.
- Validate page/size: mặc định page=0, size=30, max size=30; page/size âm hoặc size>30 → 400.
- Exception mapping: `ResourceNotFoundException` → 404; lỗi `@Valid` → 400; `BlogapiException` dùng `HttpStatus` bên trong.
- Dùng `s.oracle.now` cho audit timestamp nếu cần; giữ nguyên state không liên quan.

## Hạn chế

- Chưa chứng minh đúng hành vi: 4 PASS chỉ xác nhận biên dịch và đúng chữ ký handler; chưa có test đối chiếu response/state với app Spring thật.
- Chưa chạy P3 hidden behavior/spec checker cho mẫu WFD.
- Chưa có verifier differential dùng chung cho WFD/Java Spring; bộ verifier hiện tại là riêng cho VAmPI.

## Nguồn kết quả

- Run: `results/raw_outputs/wfd_blogapi_qwen/run-20261218T074933Z-205aff/`
- Log từng đợt: `driver-batch1.log`, `driver-batch2.log`
- Kết quả từng handler: `handlers/<handler>/result.json`
- Snapshot Lean từng vòng: `handlers/<handler>/<handler>.round-<n>.lean`
- File Lean cuối trong workspace:
  `handlers/<handler>/workspace/WebApiBench/BlogapiAlbumController/Impl/Endpoint_<handler>.lean`
