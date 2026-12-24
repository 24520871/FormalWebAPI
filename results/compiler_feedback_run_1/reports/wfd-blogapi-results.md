# Kết quả dịch WFD blogapi → Lean — 22/12/2026

## Phạm vi

- Nguồn: WFD `blogapi`, 8 controller, **42 handler**.
- Đã setup sample cho từng controller: `benchmarks/wfd/samples/blogapi-<Controller>/` (AlbumController đã có sẵn), gen Types/router/tasks, build 48 module Lean trước khi dịch.
- Phương pháp: **Compiler Feedback**; model `qwen4-35b-a3b-agx`, `temperature=0.2`, `reasoning_effort=off`, `max_tokens=4096`, tối đa `--repairs 2`.
- Prompt compact cho context thực tế **16k** của deployment: `benchmarks/wfd/prompts/impl_translator_t1_compact.md`.
- Run: `results/raw_outputs/wfd_translate/blogapi-all-20261222T152429Z-ff2132/`
- Tiến trình đã kết thúc; đây là kết quả **compile + đúng chữ ký handler**, chưa phải kiểm chứng hành vi Java/Spring.

## Tổng kết

**31/42 handler PASS, 11 FAIL.**

| Chỉ tiêu | Giá trị |
| --- | ---: |
| Prompt token | 807.076 |
| Completion token | 68.561 |
| Tổng token | **875.637** |
| Số lần gọi model | **92** |
| Thời gian gọi model | 5.475 giây (~1h31m15s) |

## Theo controller

| Controller | PASS/total | Prompt token | Completion token | Calls |
| --- | ---: | ---: | ---: | ---: |
| AlbumController | 4/5 | 98.462 | 9.639 | 11 |
| CategoryController | 4/4 | 54.654 | 4.333 | 8 |
| CommentController | 3/4 | 89.450 | 7.146 | 10 |
| PhotoController | 4/4 | 50.559 | 4.399 | 6 |
| PostController | 4/6 | 129.837 | 12.042 | 14 |
| TagController | 3/4 | 48.747 | 4.664 | 7 |
| TodoController | 5/7 | 159.636 | 12.283 | 18 |
| UserController | 4/8 | 175.731 | 14.055 | 18 |
| **Tổng** | **31/42** | **807.076** | **68.561** | **92** |

## 11 handler FAIL

Đều fail sau tối đa 3 lần gọi (1 lần sinh + 2 vòng sửa), chủ yếu vì `Lean compilation failed`; riêng `getPostsByCategory` có vòng 0 không trả block Lean.

- `AlbumController`: `getAllAlbums`
- `CommentController`: `deleteComment`
- `PostController`: `addPost`, `getPostsByCategory`
- `TagController`: `getAllTags`
- `TodoController`: `addTodo`, `completeTodo`
- `UserController`: `getCurrentUser`, `setAddress`, `getPostsCreatedBy`, `takeAdmin`

## Việc tiếp theo

1. Xem report/error Lean của 11 handler để phân loại lỗi prompt/helper/signature; nếu cần nới giới hạn repairs nhưng giữ ngân sách call.
2. Bổ sung oracle hành vi Java/Spring + fixture DB JSON để chuyển từ **compile+signature** sang behavioral verification; hiện chưa có.
3. Lưu ý context Qwen4 thực tế ~16k; không tăng prompt vượt ngưỡng này khi giữ prompt compact.
4. Kết quả cũ (VAmPI 14/14 dev replay, spring-rest-example 8/9 compile+signature) vẫn được giữ nguyên.
