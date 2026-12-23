# VAmPI — Direct Generation (ngày 23/12/2026)

- **Run:** `results/raw_outputs/vampi_direct/run-20261223T082553Z-5b40fc/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, `max_tokens=16384`
- **Phương pháp:** Direct Generation (`--repairs 0`): mỗi endpoint chỉ **1 lần sinh ban đầu**, không gửi lỗi lại để sửa.
- **Phạm vi đánh giá:** compile Lean + kiểm tra chữ ký/từ khóa cấm. **Chưa** chạy behavioral oracle, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Endpoint hoàn tất | 14/14 |
| PASS (compile + chữ ký) | 11 |
| FAIL | 3 |
| Prompt tokens | 134.499 |
| Completion tokens | 3.551 |
| Tổng tokens | 138.050 |
| Model calls | 14 |
| Tổng `llm_seconds` | 985 |

## Kết quả từng endpoint

| Endpoint | Kết quả | Rounds | Prompt tokens | Completion tokens | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: |
| `user_update_email` | FAIL | 1 | 9.977 | 412 | 82 |
| `auth_login` | FAIL | 1 | 9.902 | 549 | 88 |
| `auth_register` | PASS | 1 | 9.701 | 282 | 74 |
| `book_create` | PASS | 1 | 9.825 | 346 | 77 |
| `book_get_details` | PASS | 1 | 9.837 | 203 | 69 |
| `book_list` | PASS | 1 | 9.373 | 170 | 64 |
| `database_populate` | PASS | 1 | 9.303 | 318 | 71 |
| `home` | PASS | 1 | 9.454 | 157 | 64 |
| `user_debug` | PASS | 1 | 9.358 | 138 | 62 |
| `user_delete` | PASS | 1 | 9.686 | 204 | 68 |
| `user_get_details` | PASS | 1 | 9.459 | 173 | 65 |
| `user_list` | FAIL | 1 | 9.328 | 107 | 61 |
| `user_me` | PASS | 1 | 9.555 | 209 | 68 |
| `user_update_password` | PASS | 1 | 9.741 | 283 | 72 |

## Chi tiết các endpoint FAIL

Cả 3 endpoint đều chỉ có 1 lần gọi (`rounds=1`), `finish_reason=stop`, không có từ khóa cấm:

| Endpoint | `finish_reason` | `lake_ok` | `interface_ok` | `forbidden` | Loại lỗi |
| --- | --- | --- | --- | --- | --- |
| `user_update_email` | `stop` | `false` | `false` | `[]` | Lean compile thất bại |
| `auth_login` | `stop` | `false` | `false` | `[]` | Lean compile thất bại |
| `user_list` | `stop` | `false` | `false` | `[]` | Lean compile thất bại |

Ứng với mỗi endpoint có `Impl.lean` và log chi tiết trong `log.json`.
