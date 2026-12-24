# VAmPI — Compiler Feedback Run 2 (`--repairs 2`, ngày 24/12/2026)

- **Run:** `results/raw_outputs/vampi_translate/compiler-feedback-r2-run2-20261224T141728Z-998a68/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, `max_tokens=16384`
- **Phương pháp:** Compiler Feedback, `--repairs 2` (tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/endpoint).
- **Thời gian:** bắt đầu `14:17:33 UTC`, hoàn tất khoảng `14:35:35 UTC` (khoảng 18 phút).
- **Phạm vi:** compile Lean + kiểm tra chữ ký/từ khóa cấm; **chưa** kiểm chứng hành vi, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Endpoint hoàn tất | 14/14 |
| PASS (compile + chữ ký) | 14 |
| FAIL | 0 |
| Prompt tokens | 155.468 |
| Completion tokens | 4.027 |
| Tổng tokens | 159.495 |
| Model calls | 16 |
| Tổng `llm_seconds` | 1.014 |

## Kết quả từng endpoint

| Endpoint | Kết quả | Rounds | Prompt tokens | Completion tokens | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: |
| `user_update_email` | PASS | 2 | 20.495 | 891 | 107 |
| `auth_login` | PASS | 2 | 20.353 | 892 | 106 |
| `auth_register` | PASS | 1 | 9.701 | 286 | 74 |
| `book_create` | PASS | 1 | 9.825 | 298 | 76 |
| `book_get_details` | PASS | 1 | 9.837 | 194 | 69 |
| `book_list` | PASS | 1 | 9.373 | 170 | 64 |
| `database_populate` | PASS | 1 | 9.303 | 75 | 59 |
| `home` | PASS | 1 | 9.454 | 158 | 64 |
| `user_debug` | PASS | 1 | 9.358 | 147 | 63 |
| `user_delete` | PASS | 1 | 9.686 | 208 | 69 |
| `user_get_details` | PASS | 1 | 9.459 | 157 | 64 |
| `user_list` | PASS | 1 | 9.328 | 107 | 61 |
| `user_me` | PASS | 1 | 9.555 | 209 | 68 |
| `user_update_password` | PASS | 1 | 9.741 | 235 | 70 |

Chỉ `user_update_email` và `auth_login` cần 2 lần gọi; 12 endpoint còn lại PASS sau 1 lần.
