# Direct Generation — Run 1 (23/12/2026)

Bản tổng hợp kết quả lượt dịch **Direct Generation** (`--repairs 0`: mỗi endpoint/handler chỉ 1 lần sinh ban đầu, không gửi lỗi lại để sửa) cho VAmPI và WFD. Các run gốc vẫn được giữ nguyên dưới `results/raw_outputs/`.

## Kết quả tổng hợp

| Hệ thống | Endpoint | PASS | FAIL | Prompt tokens | Completion tokens | Tổng tokens | Model calls | `llm_seconds` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 14 | 11 | 3 | 134.499 | 3.551 | 138.050 | 14 | 985 |
| WFD spring-rest-example | 9 | 1 | 8 | 52.079 | 7.722 | 59.801 | 9 | 650,753 |
| WFD blogapi | 42 | 10 | 32 | 340.122 | 31.127 | 371.249 | 42 | 3.389,778 |
| **Tổng** | **65** | **22** | **43** | **526.700** | **42.400** | **569.100** | **65** | **5.025,531** |

## WFD theo sample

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

## Chi tiết FAIL

- **VAmPI (3 FAIL):** `user_update_email`, `auth_login`, `user_list` — Lean compile thất bại.
- **spring-rest-example (8 FAIL):** Lean compile thất bại.
- **blogapi (32 FAIL):** 31 Lean compile thất bại + 1 handler `blogapi-PostController/getAllPosts` không tìm thấy khối Lean.
- Không có lượt nào có từ khóa cấm (`forbidden`).

Lưu ý: kết quả chỉ là **compile + chữ ký/từ khóa cấm**, chưa phải kiểm chứng hành vi hay frozen proof.

## Nội dung thư mục

```text
vampi/run-20261223T082553Z-5b40fc/   # 14 endpoint: Impl.lean, log.json, summary.jsonl
wfd/run-20261223T084708Z-0215a8/     # 51 handler: spring-rest-example + 8 controller blogapi
reports/                              # báo cáo chi tiết VAmPI/WFD dạng markdown + JSON
summary.json                          # tổng hợp máy đọc theo hệ thống/sample
```
