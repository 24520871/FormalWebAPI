# WFD — Compiler Feedback Run 3 (`--repairs 2`, ngày 24/12/2026)

- **Run:** `results/raw_outputs/wfd_translate/compiler-feedback-r2-run3-20261224T164611Z-fedafe/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, prompt compact, `max_tokens=4096`
- **Phương pháp:** Compiler Feedback, `--repairs 2` (tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/handler).
- **Thời gian:** driver bắt đầu `16:46:31 UTC` chờ VAmPI; WFD hoàn tất `18:54:23 UTC`.
- **Phạm vi:** compile Lean + kiểm tra chữ ký/từ khóa cấm; **chưa** kiểm chứng hành vi, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Handler hoàn tất | 51/51 |
| PASS (compile + chữ ký) | 41 |
| FAIL | 10 |
| Prompt tokens | 889.871 |
| Completion tokens | 79.258 |
| Tổng tokens | 969.129 |
| Model calls | 108 |
| Tổng `llm_seconds` | 6.252,921 |

## Theo sample

| Sample | Handler | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `spring-rest-example` | 9 | 8 | 1 | 119.445 | 9.871 | 129.316 | 19 | 791,339 |
| `blogapi-AlbumController` | 5 | 5 | 0 | 60.814 | 6.346 | 67.160 | 7 | 551,614 |
| `blogapi-CategoryController` | 4 | 3 | 1 | 63.106 | 5.699 | 68.805 | 9 | 432,682 |
| `blogapi-CommentController` | 4 | 4 | 0 | 61.825 | 5.875 | 67.700 | 7 | 485,352 |
| `blogapi-PhotoController` | 4 | 4 | 0 | 60.380 | 5.756 | 66.136 | 7 | 469,53 |
| `blogapi-PostController` | 6 | 3 | 3 | 139.532 | 14.118 | 153.650 | 15 | 1.020,679 |
| `blogapi-TagController` | 4 | 3 | 1 | 63.702 | 5.677 | 69.379 | 9 | 437,013 |
| `blogapi-TodoController` | 7 | 5 | 2 | 147.872 | 11.846 | 159.718 | 17 | 935,904 |
| `blogapi-UserController` | 8 | 6 | 2 | 173.195 | 14.070 | 187.265 | 18 | 1.128,808 |

## FAIL (10 handler)

Cả 10 handler đều dùng hết 2 vòng sửa (3 lần gọi) và không có forbidden keyword: 29/30 lượt thử là Lean compile thất bại; 1 lượt của `blogapi-PostController/getAllPosts` không tìm thấy khối Lean.

- **spring-rest-example:** `createProject`
- **blogapi-CategoryController:** `getAllCategories`
- **blogapi-PostController:** `getAllPosts`, `addPost`, `updatePost`
- **blogapi-TagController:** `getAllTags`
- **blogapi-TodoController:** `addTodo`, `updateTodo`
- **blogapi-UserController:** `setAddress`, `takeAdmin`

Chi tiết từng handler: xem `wfd-compiler-feedback-r2-run3.json` và `<sample>/summary.jsonl` trong run.
