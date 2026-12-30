# Compiler Feedback Run 1 rerun trên held-out (VAmPI, 30/12/2026)

Chấm hành vi bản **Compiler Feedback Run 1 chạy lại** trên bộ dev và bộ held-out đã đóng băng
(`9edaf39`), bằng cùng differential verifier và cùng bộ dev tham chiếu
`results/compiler_fuzz_run_1/inputs`. Không gọi model trong bước chấm này. PASS không phải chứng minh
hình thức.

Bản dịch được tạo từ:

- `results/compiler_feedback_run_1_rerun/vampi/compiler-feedback-r2-rerun1-20261230T080350Z/`
- Config: `harness/config.qwen4.yaml` (`qwen4-35b-a3b-agx`, temperature 0.2, max_tokens 16384,
  `reasoning_effort="off"`), `--repairs 2` giống Compiler Run 2–3.
- Prompt: protocol v1, `prompt_sha256` ghi trong `manifest.json` của run; không viết lại prompt.
- `book_create` bị lỗi DNS tạm thời ở lần chạy đầu nên được chạy bù; bản ghép giữ nguyên 13 endpoint
  còn lại và ghi `retried_endpoints: ["book_create"]` trong manifest.

```bash
python -m harness.heldout score --only compiler-1-rerun --out results/heldout_compiler_rerun1
```

## Kết quả

| Run | Phương pháp | Compile + chữ ký | Đúng hết dev | Đúng hết held-out | Pass rate dev | Pass rate held-out | Gap (điểm %) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| compiler-1-rerun | Compiler Feedback | 14/14 | 9/14 | 8/14 | 91.1% | 87.6% | +3.5 |

Ghi chú: `compiler-1` cũ vẫn được giữ nguyên trong `results/heldout_compiler/` (12/14 dev, 11/14
held-out, 90.2% held-out) vì đó là lần chạy có cấu hình reasoning khác. Ba lượt nay cùng cấu hình
Compiler là `compiler-2`, `compiler-3` và `compiler-1-rerun`:

- Trung bình 3 lượt: pass rate dev **88.8%**, held-out **85.9%**, gap **+2.9 điểm**.

## Từng endpoint (số case đúng / số case tới được handler)

| Endpoint | dev | held-out |
| --- | ---: | ---: |
| `user_update_email` | 116/116 | 147/200 |
| `auth_login` | 129/129 | 188/188 |
| `auth_register` | 115/115 | 194/194 |
| `book_create` | 101/141 | 147/200 |
| `book_get_details` | 110/122 | 163/189 |
| `book_list` | 74/139 | 85/119 |
| `database_populate` | 94/146 | 48/112 |
| `home` | 143/143 | 23/23 |
| `user_debug` | 142/142 | 105/105 |
| `user_delete` | 125/130 | 154/196 |
| `user_get_details` | 143/143 | 198/198 |
| `user_list` | 138/138 | 105/105 |
| `user_me` | 132/132 | 163/163 |
| `user_update_password` | 121/121 | 185/185 |

## Nhận xét

- **`user_update_email`** vẫn đúng hết 116/116 case dev nhưng sai trên held-out (147/200); các loại lỗi
  `27 × 500 -> 401`, `15 × same status, other body`, `11 × 400 -> 401` trùng với mẫu của Compiler Run 2.
- **`user_delete`** là khác biệt mới của lượt rerun: dev 125/130, held-out 154/196 (`42 × same status,
  other body`), trong khi các lượt cũ đúng hết endpoint này — cho thấy có biến thiên giữa các lượt.
- `book_create`, `book_get_details`, `book_list`, `database_populate` vẫn sai ở cả hai bộ; riêng
  `database_populate` cải thiện so với Run 2 cũ (0/112 → 48/112 held-out).
- Đã xem điểm held-out của bộ này: không chỉnh prompt/phương pháp/bản dịch rồi chấm lại trên cùng bộ.
  Nếu đổi protocol, cần tạo bộ held-out mới trước khi chấm chính thức.

## File

`report.md`: bảng do công cụ sinh. `results.json`: số liệu và loại mismatch từng endpoint, không chứa
request/giá trị response.
