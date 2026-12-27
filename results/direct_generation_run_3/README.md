# Direct Generation — Run 3 (26/12/2026)

Bản tổng hợp kết quả lượt dịch **Direct Generation** (`--repairs 0`: mỗi endpoint/handler chỉ 1 lần sinh ban đầu, không sửa) cho VAmPI và WFD. Run 3 là **fresh restart** sau khi sandbox reset; thư mục dở dang cũ `results/raw_outputs/vampi_direct/direct-r0-run3-20261225T014332Z-7adc8a/` được giữ nguyên làm archive và không ghi đè; các run gốc vẫn được giữ nguyên dưới `results/raw_outputs/`.

## Kết quả tổng hợp

| Hệ thống | Endpoint | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 14 | 11 | 3 | 134.499 | 3.200 | 137.699 | 14 | 971 |
| WFD spring-rest-example | 9 | 2 | 7 | 52.079 | 3.868 | 55.947 | 9 | 464,407 |
| WFD blogapi | 42 | 10 | 32 | 340.122 | 31.092 | 371.214 | 42 | 3.384,636 |
| **Tổng** | **65** | **23** | **42** | **526.700** | **38.160** | **564.860** | **65** | **4.820,043** |

## WFD theo sample

| Sample | Handler | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `spring-rest-example` | 9 | 2 | 7 | 52.079 | 3.868 | 55.947 | 9 | 464,407 |
| `blogapi-AlbumController` | 5 | 2 | 3 | 41.455 | 4.074 | 45.529 | 5 | 435,092 |
| `blogapi-CategoryController` | 4 | 1 | 3 | 26.099 | 2.457 | 28.556 | 4 | 256,647 |
| `blogapi-CommentController` | 4 | 0 | 4 | 33.495 | 2.919 | 36.414 | 4 | 326,865 |
| `blogapi-PhotoController` | 4 | 1 | 3 | 32.175 | 3.006 | 35.181 | 4 | 321,631 |
| `blogapi-PostController` | 6 | 1 | 5 | 51.206 | 5.284 | 56.490 | 6 | 540,722 |
| `blogapi-TagController` | 4 | 2 | 2 | 26.342 | 2.427 | 28.769 | 4 | 257,067 |
| `blogapi-TodoController` | 7 | 2 | 5 | 56.943 | 5.134 | 62.077 | 7 | 560,04 |
| `blogapi-UserController` | 8 | 1 | 7 | 72.407 | 5.791 | 78.198 | 8 | 686,572 |

## Chi tiết FAIL

- **VAmPI (3 FAIL):** `user_update_email`, `book_create`, `user_list` — mỗi endpoint 1 lần gọi, `lake_ok=false`, `interface_ok=false`, `finish_reason=stop`, `forbidden=[]`.
- **WFD (39 FAIL):** toàn bộ đều 1 lần gọi, 1 vòng, Lean compile thất bại, không có forbidden keyword.
  - `spring-rest-example` (7): `getProblemByCode`, `saveProblem`, `deleteProblem`, `createProject`, `deleteProject`, `updateProject`, `saveSubProblem`.
  - `blogapi-AlbumController` (3): `getAllAlbums`, `addAlbum`, `updateAlbum`; `blogapi-CategoryController` (3): `getAllCategories`, `updateCategory`, `deleteCategory`; `blogapi-CommentController` (4): toàn bộ; `blogapi-PhotoController` (3): `getAllPhotos`, `addPhoto`, `updatePhoto`; `blogapi-PostController` (5): `getAllPosts`, `addPost`, `getPostsByCategory`, `getPostsByTag`, `updatePost`; `blogapi-TagController` (2): `getAllTags`, `addTag`; `blogapi-TodoController` (5): `addTodo`, `getTodo`, `updateTodo`, `completeTodo`, `unCompleteTodo`; `blogapi-UserController` (7): `addUser`, `getCurrentUser`, `setAddress`, `updateUser`, `deleteUser`, `getPostsCreatedBy`, `takeAdmin`.

Lưu ý: kết quả chỉ là **compile + chữ ký/từ khóa cấm**, chưa phải kiểm chứng hành vi hay frozen proof.

## Nội dung thư mục

```text
vampi/direct-r0-run3-20261227T030907Z-56d90a/   # 14 endpoint: Impl.lean, log.json, summary.jsonl
wfd/direct-r0-run3-20261227T030907Z-7fba5a/     # 51 handler: spring-rest-example + 8 controller blogapi
reports/                                        # báo cáo chi tiết dạng markdown + JSON
summary.json                                    # tổng hợp máy đọc theo hệ thống/sample
```
