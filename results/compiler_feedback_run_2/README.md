# Compiler Feedback — Run 2 (24/12/2026)

Bản tổng hợp kết quả lượt dịch **Compiler Feedback** (`--repairs 2`: tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/endpoint hoặc handler) cho VAmPI và WFD. Các run gốc vẫn được giữ nguyên dưới `results/raw_outputs/`.

## Kết quả tổng hợp

| Hệ thống | Endpoint | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 14 | 14 | 0 | 155.468 | 4.027 | 159.495 | 16 | 1.014 |
| WFD spring-rest-example | 9 | 5 | 4 | 136.865 | 8.195 | 145.060 | 22 | 732,385 |
| WFD blogapi | 42 | 31 | 11 | 812.262 | 76.154 | 888.416 | 93 | 5.879,608 |
| **Tổng** | **65** | **50** | **15** | **1.104.595** | **88.376** | **1.192.971** | **131** | **7.625,993** |

## WFD theo sample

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

## Chi tiết FAIL

- **VAmPI:** 0 FAIL — 14/14 PASS (chỉ `user_update_email` và `auth_login` cần 2 lần gọi).
- **WFD (15 FAIL):** tất cả đều dùng hết 2 vòng sửa (3 lần gọi), Lean compile thất bại, không có forbidden keyword.
  - `spring-rest-example`: `getProblemByCode`, `saveProblem`, `deleteAllProblem`, `deleteProject`.
  - `blogapi-AlbumController`: `getAllAlbums`; `blogapi-CategoryController`: `getAllCategories`; `blogapi-CommentController`: `getAllComments`, `deleteComment`; `blogapi-PostController`: `getAllPosts`, `addPost`; `blogapi-TagController`: `getAllTags`; `blogapi-TodoController`: `getAllTodos`, `updateTodo`, `completeTodo`; `blogapi-UserController`: `getPostsCreatedBy`.

Lưu ý: kết quả chỉ là **compile + chữ ký/từ khóa cấm**, chưa phải kiểm chứng hành vi hay frozen proof.

## Nội dung thư mục

```text
vampi/compiler-feedback-r2-run2-20261224T141728Z-998a68/   # 14 endpoint: Impl.lean, log.json, summary.jsonl
wfd/compiler-feedback-r2-run2-20261224T141728Z-998a68/     # 51 handler: spring-rest-example + 8 controller blogapi
reports/                              # báo cáo chi tiết VAmPI/WFD dạng markdown + JSON
summary.json                          # tổng hợp máy đọc theo hệ thống/sample
```
