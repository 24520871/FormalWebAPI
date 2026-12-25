# Direct Generation — Run 2 (25/12/2026)

Bản tổng hợp kết quả lượt dịch **Direct Generation** (`--repairs 0`: mỗi endpoint/handler chỉ 1 lần sinh ban đầu, không sửa) cho VAmPI và WFD. Run 2 là lượt độc lập, không thay đổi Direct Run 1; các run gốc vẫn giữ nguyên dưới `results/raw_outputs/`.

## Kết quả tổng hợp

| Hệ thống | Endpoint | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 14 | 10 | 4 | 134.499 | 6.746 | 141.245 | 14 | 1.217 |
| WFD spring-rest-example | 9 | 0 | 9 | 52.079 | 6.186 | 58.265 | 9 | 616,505 |
| WFD blogapi | 42 | 8 | 34 | 340.122 | 30.851 | 370.973 | 42 | 3.517,79 |
| **Tổng** | **65** | **18** | **47** | **526.700** | **43.783** | **570.483** | **65** | **5.351,295** |

## WFD theo sample

| Sample | Handler | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `spring-rest-example` | 9 | 0 | 9 | 52.079 | 6.186 | 58.265 | 9 | 616,505 |
| `blogapi-AlbumController` | 5 | 3 | 2 | 41.455 | 4.124 | 45.579 | 5 | 452,601 |
| `blogapi-CategoryController` | 4 | 1 | 3 | 26.099 | 2.433 | 28.532 | 4 | 255,793 |
| `blogapi-CommentController` | 4 | 0 | 4 | 33.495 | 2.897 | 36.392 | 4 | 356,446 |
| `blogapi-PhotoController` | 4 | 2 | 2 | 32.175 | 3.126 | 35.301 | 4 | 327,768 |
| `blogapi-PostController` | 6 | 1 | 5 | 51.206 | 5.501 | 56.707 | 6 | 584,089 |
| `blogapi-TagController` | 4 | 0 | 4 | 26.342 | 2.382 | 28.724 | 4 | 254,887 |
| `blogapi-TodoController` | 7 | 0 | 7 | 56.943 | 4.587 | 61.530 | 7 | 570,654 |
| `blogapi-UserController` | 8 | 1 | 7 | 72.407 | 5.801 | 78.208 | 8 | 715,552 |

## Chi tiết FAIL

- **VAmPI (4 FAIL):** `user_update_email`, `book_create`, `user_list`, `user_update_password` — mỗi endpoint 1 lần gọi, `lake_ok=false`, `interface_ok=false`, `finish_reason=stop`, `forbidden=[]`.
- **WFD (43 FAIL):** toàn bộ đều 1 lần gọi, 1 vòng, Lean compile thất bại, không có forbidden keyword.
  - `spring-rest-example` (9): toàn bộ handler — `getProblemByCode`, `saveProblem`, `deleteProblem`, `deleteAllProblem`, `getProject`, `createProject`, `deleteProject`, `updateProject`, `saveSubProblem`.
  - `blogapi-AlbumController` (2): `getAllAlbums`, `updateAlbum`; `blogapi-CategoryController` (3): `getAllCategories`, `updateCategory`, `deleteCategory`; `blogapi-CommentController` (4): toàn bộ; `blogapi-PhotoController` (2): `getAllPhotos`, `updatePhoto`; `blogapi-PostController` (5): `getAllPosts`, `getPostsByCategory`, `getPostsByTag`, `updatePost`, `deletePost`; `blogapi-TagController` (4): toàn bộ; `blogapi-TodoController` (7): toàn bộ; `blogapi-UserController` (7): `addUser`, `getCurrentUser`, `setAddress`, `deleteUser`, `giveAdmin`, `getPostsCreatedBy`, `takeAdmin`.

Lưu ý: kết quả chỉ là **compile + chữ ký/từ khóa cấm**, chưa phải kiểm chứng hành vi hay frozen proof.

## Nội dung thư mục

```text
vampi/direct-r0-run2-20261225T014332Z-bcf46b/   # 14 endpoint: Impl.lean, log.json, summary.jsonl
wfd/direct-r0-run2-20261225T014332Z-bcf46b/     # 51 handler: spring-rest-example + 8 controller blogapi
reports/                                        # báo cáo chi tiết dạng markdown + JSON
summary.json                                    # tổng hợp máy đọc theo hệ thống/sample
```
