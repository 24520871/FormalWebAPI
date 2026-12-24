# WFD — Direct Generation (ngày 23/12/2026)

- **Run:** `results/raw_outputs/wfd_direct/run-20261223T084708Z-0215a8/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, `max_tokens=4096`
- **Phương pháp:** Direct Generation (`--repairs 0`): mỗi handler chỉ **1 lần sinh ban đầu**, không gửi lỗi lại để sửa.
- **Phạm vi đánh giá:** compile Lean + kiểm tra chữ ký/từ khóa cấm. **Chưa** chạy behavioral oracle, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Handler hoàn tất | 51/51 |
| PASS (compile + chữ ký) | 11 |
| FAIL | 40 |
| Prompt tokens | 392.201 |
| Completion tokens | 38.849 |
| Tổng tokens | 431.050 |
| Model calls | 51 |
| Tổng `llm_seconds` | 4.040,531 |

## Theo sample

| Sample | Handler | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `spring-rest-example` | 9 | 1 | 8 | 52.079 | 7.722 | 59.801 | 9 | 650,753 |
| `blogapi-AlbumController` | 5 | 3 | 2 | 41.455 | 4.200 | 45.655 | 5 | 441,075 |
| `blogapi-CategoryController` | 4 | 1 | 3 | 26.099 | 2.124 | 28.223 | 4 | 240,5 |
| `blogapi-CommentController` | 4 | 1 | 3 | 33.495 | 3.229 | 36.724 | 4 | 344,875 |
| `blogapi-PhotoController` | 4 | 1 | 3 | 32.175 | 2.711 | 34.886 | 4 | 307,468 |
| `blogapi-PostController` | 6 | 1 | 5 | 51.206 | 5.901 | 57.107 | 6 | 570,517 |
| `blogapi-TagController` | 4 | 1 | 3 | 26.342 | 2.562 | 28.904 | 4 | 263,401 |
| `blogapi-TodoController` | 7 | 0 | 7 | 56.943 | 4.846 | 61.789 | 7 | 546,638 |
| `blogapi-UserController` | 8 | 2 | 6 | 72.407 | 5.554 | 77.961 | 8 | 675,304 |

## Phân loại FAIL

- **39** handler: Lean compile thất bại.
- **1** handler: không tìm thấy khối Lean — `blogapi-PostController/getAllPosts`.
- **0** lượt có từ khóa cấm (`forbidden`).

Danh sách PASS/FAIL từng handler và token chi tiết nằm trong `results/direct_generation_run_1/reports/wfd-direct-generation.json` và `summary.jsonl` của từng sample.
