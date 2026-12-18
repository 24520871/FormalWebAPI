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
