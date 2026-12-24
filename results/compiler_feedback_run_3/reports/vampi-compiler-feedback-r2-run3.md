# VAmPI — Compiler Feedback Run 3 (`--repairs 2`, ngày 24/12/2026)

- **Run:** `results/raw_outputs/vampi_translate/compiler-feedback-r2-run3-20261224T164611Z-fedafe/`
- **Cấu hình:** `harness/config.qwen4.yaml`, model `qwen4-35b-a3b-agx`, temperature `0.2`, `max_tokens=16384`
- **Phương pháp:** Compiler Feedback, `--repairs 2` (tối đa 2 vòng sửa sau lần sinh đầu, tối đa 3 lần gọi/endpoint).
- **Thời gian:** bắt đầu `16:46:18 UTC`, hoàn tất khoảng `17:06:46 UTC` (khoảng 20 phút 28 giây).
- **Phạm vi:** compile Lean + kiểm tra chữ ký/từ khóa cấm; **chưa** kiểm chứng hành vi, chưa có bộ frozen, không phải chứng minh hình thức.

## Tổng hợp

| Chỉ số | Giá trị |
| --- | ---: |
| Endpoint hoàn tất | 14/14 |
| PASS (compile + chữ ký) | 14 |
| FAIL | 0 |
| Prompt tokens | 167.644 |
| Completion tokens | 6.823 |
| Tổng tokens | 174.467 |
| Model calls | 17 |
| Tổng `llm_seconds` | 1.156 |

## Kết quả từng endpoint

| Endpoint | Kết quả | Rounds | Prompt tokens | Completion tokens | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: |
| `user_update_email` | PASS | 2 | 22.648 | 2.915 | 206 |
| `auth_login` | PASS | 2 | 20.825 | 1.364 | 132 |
| `auth_register` | PASS | 1 | 9.701 | 277 | 74 |
| `book_create` | PASS | 1 | 9.825 | 346 | 78 |
| `book_get_details` | PASS | 1 | 9.837 | 230 | 70 |
| `book_list` | PASS | 1 | 9.373 | 170 | 64 |
| `database_populate` | PASS | 1 | 9.303 | 152 | 63 |
| `home` | PASS | 1 | 9.454 | 158 | 64 |
| `user_debug` | PASS | 1 | 9.358 | 138 | 63 |
| `user_delete` | PASS | 1 | 9.686 | 204 | 68 |
| `user_get_details` | PASS | 1 | 9.459 | 178 | 65 |
| `user_list` | PASS | 2 | 18.879 | 214 | 69 |
| `user_me` | PASS | 1 | 9.555 | 209 | 68 |
| `user_update_password` | PASS | 1 | 9.741 | 268 | 72 |

