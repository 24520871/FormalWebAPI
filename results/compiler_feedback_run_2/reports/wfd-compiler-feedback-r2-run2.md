# WFD — Compiler Feedback Run 2 (`--repairs 2`, ngày 24/12/2026)

- **Run:** `results/raw_outputs/wfd_translate/compiler-feedback-r2-run2-20261224T141728Z-998a68/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, prompt compact, `max_tokens=4096`
- **Phương pháp:** Compiler Feedback, `--repairs 2` (tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/handler).
- **Thời gian:** driver bắt đầu `14:21:02 UTC` chờ VAmPI; WFD hoàn tất `16:29:57 UTC`.
- **Phạm vi:** compile Lean + kiểm tra chữ ký/từ khóa cấm; **chưa** kiểm chứng hành vi, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Handler hoàn tất | 51/51 |
| PASS (compile + chữ ký) | 36 |
| FAIL | 15 |
| Prompt tokens | 949.127 |
| Completion tokens | 84.349 |
| Tổng tokens | 1.033.476 |
| Model calls | 115 |
| Tổng `llm_seconds` | 6.611,993 |

## Theo sample

| Sample | Handler | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `spring-rest-example` | 9 | 5 | 4 | 136.865 | 8.195 | 145.060 | 22 | 732,385 |
| `blogapi-AlbumController` | 5 | 4 | 1 | 69.825 | 7.000 | 76.825 | 8 | 594,587 |
| `blogapi-CategoryController` | 4 | 3 | 1 | 62.795 | 9.387 | 72.182 | 9 | 616,636 |
| `blogapi-CommentController` | 4 | 2 | 2 | 82.831 | 8.287 | 91.118 | 9 | 627,924 |
| `blogapi-PhotoController` | 4 | 4 | 0 | 50.753 | 5.185 | 55.938 | 6 | 435,065 |
| `blogapi-PostController` | 6 | 4 | 2 | 137.729 | 12.708 | 150.437 | 15 | 946,063 |
| `blogapi-TagController` | 4 | 3 | 1 | 71.039 | 6.123 | 77.162 | 10 | 461,485 |
| `blogapi-TodoController` | 7 | 4 | 3 | 159.252 | 12.849 | 172.101 | 18 | 1.004,358 |
| `blogapi-UserController` | 8 | 7 | 1 | 178.038 | 14.615 | 192.653 | 18 | 1.193,49 |

## FAIL (15 handler)

Tất cả 15 handler đều thử hết 2 vòng sửa (3 lần gọi) và Lean compile thất bại; không có forbidden keyword.

- **spring-rest-example:** `getProblemByCode`, `saveProblem`, `deleteAllProblem`, `deleteProject`
- **blogapi-AlbumController:** `getAllAlbums`
- **blogapi-CategoryController:** `getAllCategories`
- **blogapi-CommentController:** `getAllComments`, `deleteComment`
- **blogapi-PostController:** `getAllPosts`, `addPost`
- **blogapi-TagController:** `getAllTags`
- **blogapi-TodoController:** `getAllTodos`, `updateTodo`, `completeTodo`
- **blogapi-UserController:** `getPostsCreatedBy`

Chi tiết từng handler: xem `wfd-compiler-feedback-r2-run2.json` và `<sample>/summary.jsonl` trong run.
