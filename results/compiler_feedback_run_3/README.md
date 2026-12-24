# Compiler Feedback — Run 3 (24/12/2026)

Bản tổng hợp kết quả lượt dịch **Compiler Feedback** (`--repairs 2`: tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/endpoint hoặc handler) cho VAmPI và WFD. Đây là run độc lập với Run 2; các run gốc vẫn được giữ nguyên dưới `results/raw_outputs/`.

## Kết quả tổng hợp

| Hệ thống | Endpoint | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 14 | 14 | 0 | 167.644 | 6.823 | 174.467 | 17 | 1.156 |
| WFD spring-rest-example | 9 | 8 | 1 | 119.445 | 9.871 | 129.316 | 19 | 791,339 |
| WFD blogapi | 42 | 33 | 9 | 770.426 | 69.387 | 839.813 | 89 | 5.461,582 |
| **Tổng** | **65** | **55** | **10** | **1.057.515** | **86.081** | **1.143.596** | **125** | **7.408,921** |

## WFD theo sample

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

## Chi tiết FAIL

- **VAmPI:** 0 FAIL — 14/14 PASS.
- **WFD (10 FAIL):** tất cả đều dùng hết 2 vòng sửa (3 lần gọi), không có forbidden keyword; 29/30 lượt thử là Lean compile thất bại, 1 lượt của `blogapi-PostController/getAllPosts` không tìm thấy khối Lean.
  - `spring-rest-example`: `createProject`.
  - `blogapi-CategoryController`: `getAllCategories`; `blogapi-PostController`: `getAllPosts`, `addPost`, `updatePost`; `blogapi-TagController`: `getAllTags`; `blogapi-TodoController`: `addTodo`, `updateTodo`; `blogapi-UserController`: `setAddress`, `takeAdmin`.

Lưu ý: kết quả chỉ là **compile + chữ ký/từ khóa cấm**, chưa phải kiểm chứng hành vi hay frozen proof.

## Nội dung thư mục

```text
vampi/compiler-feedback-r2-run3-20261224T164611Z-fedafe/   # 14 endpoint: Impl.lean, log.json, summary.jsonl
wfd/compiler-feedback-r2-run3-20261224T164611Z-fedafe/     # 51 handler: spring-rest-example + 8 controller blogapi
reports/                              # báo cáo chi tiết VAmPI/WFD dạng markdown + JSON
summary.json                          # tổng hợp máy đọc theo hệ thống/sample
```
