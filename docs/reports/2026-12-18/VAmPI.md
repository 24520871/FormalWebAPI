# Kiểm tra VAmPI → Lean

Ngày chạy: 18/12/2026

## Tóm tắt

Hôm nay kiểm tra lại đường dịch VAmPI → Lean cho endpoint `home` (`GET /`, handler `basic`) bằng Qwen4 AGX trong `sbx`, sau khi merge `main` và sửa harness:

- **PASS sinh mã + biên dịch + hợp đồng handler:** `home`, 1 vòng, 189 giây, `lake_ok=True`, `interface_ok=True`, không có từ khóa bị cấm.
- **PASS kiểm thử đối chiếu dev:** `home` khớp app VAmPI thật trên **1/1 case** (2 biến thể clock/commit) theo bộ `handwritten` dev.
- Có một lần chạy trước đó bị **HTTP 503** (`upstream_unavailable`) khi gateway AGX tạm thời không sẵn sàng; sau đó API hoạt động lại và lượt `postmerge-home` chạy thành công.
- Đây chưa phải điểm chấm bộ frozen và chưa chứng minh đúng cho mọi input; VAmPI full 14 endpoint trên bộ dev có báo cáo riêng ngày 15/12 (`docs/reports/2026-12-15/weekly-2026-12-15.md`).

## Cấu hình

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

## Kết quả

| Hạng mục | Kết quả | Thời gian | Ghi chú |
| --- | --- | ---: | --- |
| Dịch `home` (`postmerge-home`) | PASS | 189s | 1 vòng; `source_mode=raw`; `lake_ok=True`; `interface_ok=True`; forbidden `[]` |
| Kiểm thử đối chiếu `home` trên bộ dev `handwritten` | PASS 1/1 case (2 variants) | — | Replay qua `lean_side` với oracle record tin cậy của VAmPI; không có khác biệt status/body/state |
| Health check `home` trước đó | PASS | 684s | 1 vòng; `lake_ok=True` |
| Lượt `stream-agx-home` trước khi API ổn định | FAIL | — | HTTP 503 `upstream_unavailable`, chưa sinh Lean |

### Ghi chú kiểm thử đối chiếu

Bộ verifier differential hiện tại là riêng cho VAmPI (`oracle.py`, `routes.py`, `lean_side.py`, `run.py`). Khi replay trực tiếp `Impl.lean` mới của `home` trên bộ dev `handwritten` (1 case của `home`, 2 biến thể đồng hồ/commit), kết quả PASS 1/1 case. Lưu ý: oracle record cũ bị kiểm tra hash mới từ chối vì định dạng input dev thay đổi khi merge `main`; lượt replay dùng trực tiếp cùng đường so sánh Lean với oracle record VAmPI tin cậy hiện có, chưa sinh lại oracle record mới từ app thật.

## Nguồn kết quả

- Lượt `home` thành công:
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/home/Impl.lean`
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/home/log.json`
  - `results/raw_outputs/vampi_translate/postmerge-home-20261218T035913Z-3a7274/run-20261218T035913731236Z-2bad3460/summary.jsonl`
- Health check trước đó: `results/raw_outputs/vampi_translate/api-health-home-20261218T032618Z-a9d5a3/`
- Lượt lỗi 503: `results/raw_outputs/vampi_translate/stream-agx-home-20261218T042536Z-17a79e/`
- Oracle record dùng cho replay dev: `results/raw_outputs/vampi_diff/oracle-handwritten-20261217.json`
