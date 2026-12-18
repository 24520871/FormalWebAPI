# Tổng hợp kết quả thử nghiệm WFD → Lean ngày 18/12/2026

Ngày tổng hợp: 18/12/2026

## Phạm vi

Báo cáo gom **4 bản result** chạy ngày 18/12/2026 bằng Qwen4 AGX trong `sbx`:

| # | Result root | Nội dung | Số endpoint |
| --- | --- | --- | ---: |
| 1 | `results/raw_outputs/wfd_all_endpoints_qwen/run-20261218T053036Z-b44c36/` | `http-patch-spring`, lần đầu với `max_tokens=8192` (6 endpoint; `findContact` chạy riêng ở `wfd_endpoint_qwen/run-20261218T052012Z-a90101/`) | 6 (+1 riêng) |
| 2 | `results/raw_outputs/wfd_retry16k_qwen/run-20261218T065522Z-aa3b45/` | Retry 4 endpoint `http-patch-spring` với `max_tokens=16384`, `reasoning_effort=off` | 4 |
| 3 | `results/raw_outputs/wfd_spring_rest_qwen/run-20261218T072326Z-345ebe/` | `spring-rest-example`, 16k + reasoning off | 9 |
| 4 | `results/raw_outputs/wfd_blogapi_qwen/run-20261218T074933Z-205aff/` | `blogapi-AlbumController`, 16k + reasoning off | 5 |

Tất cả chỉ kiểm tra **sinh mã Lean + `lake build` + đúng chữ ký handler + không dùng từ khóa cấm**. Chưa chạy P3 hidden behavior, spec checker hay differential oracle cho WFD.

## Cập nhật đối chiếu VAmPI (17/12/2026)

Đối chiếu trực tiếp hai report JSON VAmPI:

- `results/raw_outputs/vampi_diff/report-handwritten-20261217.json`
- `results/raw_outputs/vampi_diff/report-fuzz-seed0-20261217.json`

cho thấy **11/14 endpoint không có FAIL trên cả hai bộ dev**, không phải 6/14 như bảng cũ trong weekly report 15/12 (bảng đó không khớp với report JSON hiện tại).

| Bộ | PASS | FAIL | Connexion chặn |
| --- | ---: | ---: | ---: |
| Handwritten | 72 | 9 | 17 |
| Fuzz | 954 | 79 | 202 |
| **Tổng** | **1.026** | **88** | **219** |

Trong **1.114 case được chấm**, có **1.026 PASS (92,1%)**; 219 case bị Connexion chặn trước handler không được tính.

11 endpoint sạch: `home`, `user_list`, `user_debug`, `book_list`, `auth_register`, `auth_login`, `user_me`, `user_get_details`, `user_delete`, `user_update_password`, `book_get_details`.

3 endpoint còn FAIL:

| Endpoint | Handwritten (PASS/FAIL) | Fuzz (PASS/FAIL) | Lỗi chính |
| --- | ---: | ---: | --- |
| `database_populate` | 2/2 | 28/71 | Python 500 → Lean 200, DB khác |
| `user_update_email` | 1/6 | 39/8 | Lean trả `external`, Python trả 204/400/500 |
| `book_create` | 5/1 | 47/0 | Python 500 → Lean 200, DB khác |

### Cảnh báo false positive của verifier

Chưa thấy false positive rõ ràng trong cách đếm endpoint, nhưng verifier vẫn có các điểm có thể che khác biệt:

1. Body của response **500** không được so — chỉ so status và state.
2. Body của response **204** không được so.
3. Không so response **headers** (ví dụ `Location`, `Content-Type`).
4. Token login được chuẩn hóa thành claims (`sub`, `exp-iat`, thuật toán, secret), không so chuỗi token thô.
5. Bộ test hiện tại là **dev**, chưa phải frozen; PASS trên dev chưa đảm bảo đúng trên input mới.
6. **219 case bị Connexion chặn** chưa được kiểm tra (nhiều ở `book_create` 39, `user_update_email` 38, `user_delete` 34).

Vì vậy **11/14 là đúng theo report hiện tại**, nhưng nên hiểu là 11/14 endpoint không có FAIL trên bộ dev hiện có, không phải chứng minh không có false positive tuyệt đối.

## Tổng hợp trạng thái cuối

Sau khi lấy kết quả retry 16k cho 4 endpoint `http-patch-spring` từng FAIL ở lần 8k:

| Mẫu | Tổng endpoint | PASS | FAIL | Tỉ lệ PASS |
| --- | ---: | ---: | ---: | ---: |
| `http-patch-spring` | 7 | 5 | 2 | 71,4% |
| `spring-rest-example` | 9 | 9 | 0 | 100% |
| `blogapi-AlbumController` | 5 | 4 | 1 | 80,0% |
| **Tổng** | **21** | **18** | **3** | **85,7%** |

3 endpoint còn FAIL:

- `http-patch-spring` — `PATCH /contacts/{id}` JSON Patch (`updateContact_patch`): lỗi biên dịch Lean sau 3 vòng (không bị cắt token).
- `http-patch-spring` — `PATCH /contacts/{id}` Merge Patch (`updateContact_patch2`): lỗi biên dịch Lean (`List.assocOf?` không tồn tại, `function expected at`).
- `blogapi-AlbumController` — `PUT /api/albums/{id}` (`updateAlbum`): lỗi biên dịch Lean (`application type mismatch` / lỗi cú pháp).

## Thống kê thời gian

Thời gian dưới đây là tổng `seconds` của các vòng trong `result.json` (chủ yếu là thời gian gọi model; không gồm thời gian biên dịch/overhead workspace). Với các vòng lỗi có retry, `seconds` đã gồm thời gian chờ giữa các lần thử.

### Theo từng bản result

| Result | Endpoint | PASS | FAIL | Tổng thời gian | TB / endpoint | Min | Max |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `wfd_all_endpoints_qwen` (8k) | 6 | 2 | 4 | 2.430s (40m30s) | 405,0s | 105s (`deleteContact`) | 746s (`updateContact_patch`) |
| `wfd_retry16k_qwen` | 4 | 2 | 2 | 1.214s (20m14s) | 303,5s | 116s (`updateContact_put`) | 510s (`updateContact_patch`) |
| `wfd_spring_rest_qwen` | 9 | 9 | 0 | 926s (15m26s) | 102,9s | 54s (`deleteProblem`) | 231s (`createProject`) |
| `wfd_blogapi_qwen` | 5 | 4 | 1 | 803s (13m23s) | 160,6s | 97s (`deleteAlbum`) | 251s (`updateAlbum`) |
| `findContact` riêng | 1 | 1 | 0 | 256s (4m16s) | 256,0s | — | — |

Nếu cộng **tất cả các lần thử**, kể cả các endpoint đã FAIL ở lần 8k rồi retry thành công:

- Tổng 4 result + `findContact`: **5.629s ≈ 1h33m49s**.
- Riêng các kết quả cuối cùng (không tính các lần FAIL cũ của `http-patch-spring`): **3.416s ≈ 56m56s**.

### Theo mẫu sau khi chốt kết quả cuối

| Mẫu | Endpoint | PASS | FAIL | Tổng thời gian cuối | TB / endpoint |
| --- | ---: | ---: | ---: | ---: | ---: |
| `http-patch-spring` | 7 | 5 | 2 | 1.687s (28m07s) | 241,0s |
| `spring-rest-example` | 9 | 9 | 0 | 926s (15m26s) | 102,9s |
| `blogapi-AlbumController` | 5 | 4 | 1 | 803s (13m23s) | 160,6s |
| **Tổng** | **21** | **18** | **3** | **3.416s (56m56s)** | **162,7s** |

- Thời gian trung bình endpoint **PASS**: 125,4s.
- Thời gian trung bình endpoint **FAIL**: 386,3s.
- Phân bố số vòng: 14 endpoint xong ở vòng 1; 2 endpoint cần 2 vòng; 5 endpoint cần 3 vòng.

## Chi tiết endpoint cuối cùng

| Mẫu | Endpoint | Handler | Kết quả | Vòng | Thời gian | Prompt |
| --- | --- | --- | --- | ---: | ---: | ---: |
| `http-patch-spring` | `GET /contacts/{id}` | `findContact` | PASS | 1 | 256s | 27.349 |
| `http-patch-spring` | `GET /contacts` | `findContacts` | PASS | 1 | 112s | 30.693 |
| `http-patch-spring` | `POST /contacts` | `updateContact` | PASS | 2 | 190s | 31.759 |
| `http-patch-spring` | `PUT /contacts/{id}` | `updateContact_put` | PASS | 1 | 116s | 32.131 |
| `http-patch-spring` | `DELETE /contacts/{id}` | `deleteContact` | PASS | 1 | 105s | 28.917 |
| `http-patch-spring` | `PATCH /contacts/{id}` (JSON Patch) | `updateContact_patch` | FAIL | 3 | 510s | 35.085 |
| `http-patch-spring` | `PATCH /contacts/{id}` (Merge Patch) | `updateContact_patch2` | FAIL | 3 | 398s | 35.189 |
| `spring-rest-example` | `GET /api/problem/{code}` | `getProblemByCode` | PASS | 2 | 121s | 36.411 |
| `spring-rest-example` | `POST /api/problem/{code}` | `saveProblem` | PASS | 1 | 92s | 38.824 |
| `spring-rest-example` | `DELETE /api/problem/{code}` | `deleteProblem` | PASS | 1 | 54s | 29.820 |
| `spring-rest-example` | `DELETE /api/problem/{code}/all` | `deleteAllProblem` | PASS | 1 | 73s | 30.914 |
| `spring-rest-example` | `GET /api/project/{code}` | `getProject` | PASS | 1 | 72s | 34.935 |
| `spring-rest-example` | `POST /api/project` | `createProject` | PASS | 3 | 231s | 36.019 |
| `spring-rest-example` | `DELETE /api/project/{code}` | `deleteProject` | PASS | 1 | 61s | 29.523 |
| `spring-rest-example` | `PUT /api/project/{code}` | `updateProject` | PASS | 1 | 106s | 37.162 |
| `spring-rest-example` | `POST /api/subproblem` | `saveSubProblem` | PASS | 1 | 116s | 36.304 |
| `blogapi-AlbumController` | `GET /api/albums` | `getAllAlbums` | PASS | 1 | 114s | 40.788 |
| `blogapi-AlbumController` | `POST /api/albums` | `addAlbum` | PASS | 3 | 205s | 42.717 |
| `blogapi-AlbumController` | `PUT /api/albums/{id}` | `updateAlbum` | FAIL | 3 | 251s | 43.508 |
| `blogapi-AlbumController` | `DELETE /api/albums/{id}` | `deleteAlbum` | PASS | 1 | 97s | 43.193 |
| `blogapi-AlbumController` | `GET /api/albums/{id}/photos` | `getAllPhotosByAlbum` | PASS | 1 | 136s | 40.668 |

## Ghi chú về lần chạy 8k và retry 16k

- Ở lần chạy 8k, 4 endpoint `http-patch-spring` bị `EmptyContentError: finish_reason=length` (chạm giới hạn 8192 token đầu ra): `updateContact` (456s), `updateContact_put` (545s), `updateContact_patch` (746s, qua 3 lần thử stream/HTTP 502/length), `updateContact_patch2` (466s).
- Sau khi tăng `max_output_tokens=16384` và truyền `reasoning_effort=off`:
  - `updateContact` PASS sau 2 vòng (190s).
  - `updateContact_put` PASS sau 1 vòng (116s).
  - Hai endpoint PATCH không còn bị cắt token nhưng vẫn FAIL do lỗi biên dịch Lean sau 3 vòng.
- `spring-rest-example` và `blogapi-AlbumController` chạy hoàn toàn với cấu hình 16k + reasoning off.

## Nguồn dữ liệu

- `results/raw_outputs/wfd_all_endpoints_qwen/run-20261218T053036Z-b44c36/`
- `results/raw_outputs/wfd_retry16k_qwen/run-20261218T065522Z-aa3b45/`
- `results/raw_outputs/wfd_spring_rest_qwen/run-20261218T072326Z-345ebe/`
- `results/raw_outputs/wfd_blogapi_qwen/run-20261218T074933Z-205aff/`
- `results/raw_outputs/wfd_endpoint_qwen/run-20261218T052012Z-a90101/` (riêng `findContact`)

Báo cáo chi tiết từng mẫu:

- `docs/reports/2026-12-18/http-patch-spring.md`
- `docs/reports/2026-12-18/spring-rest-example.md`
- `docs/reports/2026-12-18/blogapi-AlbumController.md`
