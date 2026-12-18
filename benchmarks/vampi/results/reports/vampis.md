# Báo cáo lượt dịch VAmPI → Lean bằng Qwen4 AGX (17/12/2026)

## 1. Mục tiêu và phạm vi

Lượt chạy này thử dịch **14 endpoint** của VAmPI từ handler Python gốc sang các hàm Lean 4 thực thi được, giữ nguyên hành vi của source kể cả khi source có lỗi. Sau bước sinh mã và kiểm tra biên dịch, bản dịch được kiểm thử đối chiếu với ứng dụng VAmPI thật trên bộ case viết tay và bộ case fuzz. Đây là thử nghiệm **dịch implementation**, không phải lượt sinh spec hay chứng minh định lý.

Model được ghi trong `summary.jsonl` là `qwen4-35b-a3b-agx`. Lượt dịch dùng `source_mode: raw`; tất cả 14 endpoint có `ok: true` trong log dịch. Giá trị token usage trong summary đều bằng 0, nên **không dùng chúng để suy ra chi phí hoặc số token thực tế**.

## 2. Flow thực nghiệm

```text
Raw Python handler + dependencies + OpenAPI slice + DB schema + Lean Common
                           │
                           ▼
             Qwen4 AGX sinh từng `def` Lean
                           │
                           ▼
       Kiểm tra Lean + chữ ký entry point + cấu trúc cấm
                │ lỗi: phản hồi và sửa có giới hạn
                ▼
               Impl.lean theo từng endpoint
                           │
                ┌──────────┴──────────┐
                ▼                     ▼
       VAmPI Python thật         Chạy bản Lean
       (oracle độc lập)          trên cùng đầu vào
                └──────────┬──────────┘
                           ▼
         So status, body và trạng thái DB sau request
                           ▼
                 Báo cáo PASS / FAIL
```

1. `harness.translate` lấy mỗi handler từ raw Python, đối chiếu với slice đã xử lý và lập prompt gồm mã phụ thuộc, phần OpenAPI liên quan, lược đồ DB và thư viện Lean dùng chung.
2. Model sinh một định nghĩa Lean cho từng endpoint. Harness ghép phần import/namespace, chạy Lean kiểm tra biên dịch, kiểm chữ ký hàm và chặn các cấu trúc như `sorry`/`axiom`. Nếu có lỗi, harness trả phản hồi để model sửa trong số vòng hữu hạn. **`ok: true` ở bước này chỉ là đạt các kiểm tra máy nói trên.**
3. Verifier dùng cùng request và trạng thái ban đầu cho ứng dụng Python thật và `Impl.lean`; đối chiếu HTTP status, body được chuẩn hóa và trạng thái DB sau request. Mỗi case tới được handler còn được thử với biến thể clock/commit theo thiết kế verifier. Request bị Connexion từ chối **trước khi tới handler** được đếm riêng, không tính PASS hay FAIL của bản dịch handler.

Artefact của lượt dịch:
`results/raw_outputs/vampi_translate/batch-raw-stream-20261217T135008Z-e44079/run-20261217T135009197573Z-bb437522/summary.jsonl`
(cùng các thư mục `<endpoint>/Impl.lean` và `<endpoint>/log.json` trong run đó).

## 3. Kết quả

| Chỉ tiêu | Kết quả |
|---|---:|
| Endpoint sinh mã và qua kiểm tra Lean | **14/14** |
| Endpoint không có FAIL ở cả hai bộ case | **11/14** |
| Số lần model trả lời mỗi endpoint trước khi đạt `ok` | 1–4 |

| Bộ kiểm thử | PASS | FAIL | Connexion chặn trước handler |
|---|---:|---:|---:|
| Case viết tay | **72** | **9** | **17** |
| Fuzz | **954** | **79** | **202** |

Chi tiết ba endpoint còn sai khác:

| Endpoint | Viết tay (PASS/FAIL) | Fuzz (PASS/FAIL) | Triệu chứng ghi trong verifier |
|---|---:|---:|---|
| `database_populate` | 2/2 | 28/71 | Python trả 500, Lean trả 200; bảng `users`/`books` khác nhau. |
| `user_update_email` | 1/6 | 39/8 | Lean trả nhánh `external` ở các ca mà Python trả 204, 400 hoặc 500; một số ca còn khác bảng `users`. |
| `book_create` | 5/1 | 47/0 | Một case viết tay: Python trả 500, Lean trả 200 và bảng `books` khác nhau. |

Các mô tả trên là **nhãn sai khác quan sát được**, chưa phải kết luận về nguyên nhân gốc. 11 endpoint còn lại không có FAIL trong hai bộ case này; điều đó **không bảo đảm** chúng đúng trên mọi đầu vào.

## 4. Diễn giải và giới hạn

- Tỷ lệ biên dịch 14/14 cho thấy pipeline sinh được mã Lean hợp lệ cho các task đã chọn, **không chứng minh bản dịch tương đương hành vi**. Có 88 case FAIL khi cộng hai bộ kiểm thử.
- Chỉ các case tới được handler mới tham gia đối chiếu. Tổng 219 case bị Connexion chặn trước handler nằm ngoài phạm vi đánh giá bản dịch handler, không được tính như thành công.
- Kiểm thử đối chiếu chỉ bao phủ các request và trạng thái được cung cấp. PASS là bằng chứng thực nghiệm có giới hạn, **không phải chứng minh hình thức**.
- Báo cáo fuzz sử dụng file đầu vào của lượt chạy tại `results/raw_outputs/vampi_diff/fuzz-seed0-20261217.jsonl`; cần giữ nguyên đầu vào, bản dịch và oracle record tương ứng khi tái lập kết quả.

## 5. Hướng tiếp theo

1. Phân tích các case FAIL và trace của `database_populate`, `user_update_email`, `book_create`; xác định lỗi dịch, khác biệt thư viện/framework hay giới hạn của mô hình hóa trước khi sửa.
2. Chạy lại verifier trên **cùng hai bộ case** sau khi sửa, đồng thời bổ sung case phản ví dụ cho nhánh hành vi vừa phát hiện.
3. Chỉ sau khi đối chiếu và review đạt yêu cầu mới xem xét dùng bản dịch làm đầu vào benchmark; giữ tách biệt kết quả kiểm thử khỏi kết luận chứng minh.

## 6. Nguồn số liệu

- Case viết tay: `results/raw_outputs/vampi_diff/report-handwritten-20261217.json`.
- Fuzz: `results/raw_outputs/vampi_diff/report-fuzz-seed0-20261217.json`.
- Log sinh mã: `results/raw_outputs/vampi_translate/batch-raw-stream-20261217T135008Z-e44079/run-20261217T135009197573Z-bb437522/summary.jsonl`.
- Mô tả verifier: `benchmarks/vampi/verification/differential/README.md`.

## 7. Kiểm tra lại VAmPI `home` ngày 18/12/2026

Sau khi merge `main` và sửa harness, đường dịch VAmPI → Lean được kiểm tra lại với endpoint `home` (`GET /`, handler `basic`) bằng Qwen4 AGX trong `sbx`.

- **PASS sinh mã + biên dịch + hợp đồng handler:** `home`, 1 vòng, **189 giây**, `lake_ok=True`, `interface_ok=True`, không có từ khóa bị cấm.
- **PASS kiểm thử đối chiếu dev:** `home` khớp app VAmPI thật trên **1/1 case** (2 biến thể clock/commit) theo bộ `handwritten` dev.
- Có một lần chạy trước đó bị **HTTP 503** (`upstream_unavailable`) khi gateway AGX tạm thời không sẵn sàng; sau đó API hoạt động lại và lượt `postmerge-home` chạy thành công.
- Đây chưa phải điểm chấm bộ frozen và chưa chứng minh đúng cho mọi input.

### Cấu hình

| Thành phần | Giá trị |
| --- | --- |
| API | VAmPI (Flask/Python) |
| Endpoint | `GET /` — handler `basic` (`home`) |
| Model | `qwen4-35b-a3b-agx` |
| Gateway | `https://llm.uithacking.club/v1` |
| Streaming | `stream: true` |
| Giới hạn đầu ra lúc chạy | 8192 token (sau đó config được nâng lên 16384 cho các lượt sau) |
| Chế độ nguồn | `--raw-handler` (đọc raw Python và kiểm tra khớp processed handler) |
| Số vòng sửa tối đa | 2 |
| Kiểm tra | `lake env lean`, kiểm tra từ khóa cấm, kiểm tra chữ ký `VampiFormal.V1.handleHome` |

### Kết quả

| Hạng mục | Kết quả | Thời gian | Ghi chú |
| --- | --- | ---: | --- |
| Dịch `home` (`postmerge-home`) | PASS | 189s | 1 vòng; `source_mode=raw`; `lake_ok=True`; `interface_ok=True`; forbidden `[]` |
| Kiểm thử đối chiếu `home` trên bộ dev `handwritten` | PASS 1/1 case (2 variants) | — | Replay qua `lean_side` với oracle record tin cậy của VAmPI; không có khác biệt status/body/state |
| Health check `home` trước đó | PASS | 684s | 1 vòng; `lake_ok=True` |
| Lượt `stream-agx-home` trước khi API ổn định | FAIL | — | HTTP 503 `upstream_unavailable`, chưa sinh Lean |

Ghi chú kiểm thử đối chiếu: bộ verifier differential hiện tại là riêng cho VAmPI (`oracle.py`, `routes.py`, `lean_side.py`, `run.py`). Khi replay trực tiếp `Impl.lean` mới của `home` trên bộ dev `handwritten` (1 case của `home`, 2 biến thể đồng hồ/commit), kết quả PASS 1/1 case. Oracle record cũ bị kiểm tra hash mới từ chối vì định dạng input dev thay đổi khi merge `main`; lượt replay dùng trực tiếp cùng đường so sánh Lean với oracle record VAmPI tin cậy hiện có, chưa sinh lại oracle record mới từ app thật.

### Nguồn kết quả kiểm tra lại

- Lượt `home` thành công:
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/home/Impl.lean`
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/home/log.json`
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/summary.jsonl`
- Health check trước đó: `results/raw_outputs/vampi_translate/api-health-home-20261218T032618Z-a9d5a3/`
- Lượt lỗi 503: `results/raw_outputs/vampi_translate/stream-agx-home-20261218T042536Z-17a79e/`
- Oracle record dùng cho replay dev: `results/raw_outputs/vampi_diff/oracle-handwritten-20261217.json`

## 8. Đối chiếu lại kết quả VAmPI ngày 17/12/2026

Đối chiếu trực tiếp hai report JSON:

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
