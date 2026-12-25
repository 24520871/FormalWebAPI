# Compiler + Fuzz Feedback — Run 1 (24/12/2026)

Vòng lặp sửa bản dịch VAmPI bằng lỗi compiler và kết quả fuzz (`harness/verify.py`). Không dịch lại: vòng 0 là bản
Direct Generation có sẵn (`results/direct_generation_run_1/vampi/run-20261223T082553Z-5b40fc`), Qwen chỉ sửa từ đó.

- **Model:** `qwen4-35b-a3b-agx` (server báo `qwen4-35b-a3b`), temperature 0.2, tối đa 16.384 token cho prompt và trả lời.
- **Ngân sách:** tối đa 5 vòng fuzz, mỗi vòng tối đa 3 lần gọi để ra bản compile được. Đúng hết case thì dừng.
- **Feedback:** lỗi compiler, hoặc loại sai lệch (status, tên trường, tên bảng). Không lộ request, fixture hay giá trị.

## Kết quả

| | Direct | Sau vòng lặp |
| --- | ---: | ---: |
| Compile + đúng chữ ký | 11/14 | 14/14 |
| Đúng hết case fuzz | 6/14 | 13/14 |
| Tổng token | 138.050 | 647.196 |
| Số lần gọi model | 14 | 48 |
| `llm_seconds` | 985 | 9.928 |

Chi phí sau vòng lặp đã gồm chi phí của lượt direct. Cách tính giống `results/direct_generation_run_1`.

| Endpoint | Direct | Sau vòng lặp | Kết quả | Vòng sửa | Lần gọi sửa | Trong đó rỗng | Prompt tokens | Completion tokens | `llm_seconds` |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `user_update_email` | không compile | 116/116 | PASS | 2 | 3 | 1 | 41.627 | 12.699 | 969 |
| `auth_login` | không compile | 129/129 | PASS | 1 | 2 | 1 | 31.967 | 7.136 | 777 |
| `auth_register` | 115/115 | 115/115 | PASS | 0 | 0 | 0 | 9.701 | 282 | 74 |
| `book_create` | 96/141 | 96/141 | FAIL | 5 | 15 | 15 | 165.775 | 90.156 | 4.526 |
| `book_get_details` | 110/122 | 122/122 | PASS | 1 | 1 | 0 | 20.000 | 2.159 | 230 |
| `book_list` | 74/139 | 139/139 | PASS | 1 | 3 | 1 | 38.761 | 9.097 | 565 |
| `database_populate` | 94/146 | 146/146 | PASS | 3 | 7 | 3 | 78.121 | 35.411 | 1.852 |
| `home` | 143/143 | 143/143 | PASS | 0 | 0 | 0 | 9.454 | 157 | 64 |
| `user_debug` | 142/142 | 142/142 | PASS | 0 | 0 | 0 | 9.358 | 138 | 62 |
| `user_delete` | 130/130 | 130/130 | PASS | 0 | 0 | 0 | 9.686 | 204 | 68 |
| `user_get_details` | 81/143 | 143/143 | PASS | 1 | 2 | 1 | 29.087 | 7.255 | 472 |
| `user_list` | không compile | 138/138 | PASS | 1 | 1 | 0 | 18.888 | 289 | 129 |
| `user_me` | 132/132 | 132/132 | PASS | 0 | 0 | 0 | 9.555 | 209 | 68 |
| `user_update_password` | 121/121 | 121/121 | PASS | 0 | 0 | 0 | 9.741 | 283 | 72 |

Trong 34 lần gọi sửa: 9 lần compile được, 2 lần lỗi compile, 1 lần không có khối Lean, 22 lần trả về rỗng vì hết token
khi suy nghĩ. `book_create` rỗng cả 15 lần, nên bản cuối của nó vẫn là bản direct.

## Coverage của bộ fuzz

Đo trên **app Python thật** (`coverage_check.py`, `coverage.py` có bật nhánh), không phải trên bản dịch Lean. Phạm vi mỗi
endpoint là hàm xử lý và các hàm của app mà nó gọi, chỉ tính request của chính endpoint đó. Nhánh `else` của `if vuln`
không tính, vì app chạy với `vulnerable=1`.

| Endpoint | Case sinh ra | Tới hàm xử lý | Dòng | Nhánh | Dòng/nhánh được miễn | Dòng/nhánh còn thiếu |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `user_update_email` | 129 | 116 | 32/36 | 10/11 | 1 / 1 | **3 / 0** |
| `auth_login` | 139 | 129 | 20/25 | 7/9 | 5 / 2 | 0 / 0 |
| `auth_register` | 120 | 115 | 24/25 | 7/8 | 1 / 1 | 0 / 0 |
| `book_create` | 148 | 141 | 35/39 | 8/10 | 1 / 1 | **3 / 1** |
| `book_get_details` | 131 | 122 | 25/28 | 10/11 | 1 / 1 | **2 / 0** |
| `book_list` | 139 | 139 | 4/4 | không có | 0 / 0 | 0 / 0 |
| `database_populate` | 146 | 146 | 21/21 | không có | 0 / 0 | 0 / 0 |
| `home` | 143 | 143 | 3/3 | không có | 0 / 0 | 0 / 0 |
| `user_debug` | 142 | 142 | 4/4 | không có | 0 / 0 | 0 / 0 |
| `user_delete` | 137 | 130 | 28/32 | 10/12 | 1 / 1 | **3 / 1** |
| `user_get_details` | 146 | 143 | 13/14 | 6/7 | 1 / 1 | 0 / 0 |
| `user_list` | 138 | 138 | 4/4 | không có | 0 / 0 | 0 / 0 |
| `user_me` | 132 | 132 | 20/25 | 5/8 | 2 / 2 | **3 / 1** |
| `user_update_password` | 140 | 121 | 32/33 | 12/13 | 1 / 1 | 0 / 0 |
| **Tổng** | **1.930** | **1.857** | **265/293 (90,4%)** | **75/89 (84,3%)** | **14 / 11** | **14 / 3** |

- Tổng cộng theo từng endpoint, nên hàm dùng chung (vd. `token_validator`) được đếm lại ở mỗi endpoint gọi nó.
- Case không tới hàm xử lý bị connexion trả lời trước. Verifier chỉ chấm case tới được, nên cột này là mẫu số của bảng kết quả.
- **Được miễn** là chỗ không thể tới, hoặc tới được nhưng định dạng input không biểu diễn được. Lý do từng chỗ ghi trong
  `benchmarks/vampi/verification/differential/excused.json`. Chúng vẫn nằm trong mẫu số ở trên. Nếu bỏ ra: 265/279 dòng
  (95,0%) và 75/78 nhánh (96,2%).
- 9/14 endpoint đủ mọi dòng và nhánh, trừ chỗ được miễn.

Chỗ còn thiếu đều tới được, nhưng Qwen không sinh ra case nào chạm tới:

| Chỗ thiếu | Cần input | Endpoint |
| --- | --- | --- |
| `token_validator:121-122` | header `Authorization` không có dấu cách | `user_delete`, `user_me`, `book_get_details`, `book_create` |
| `token_validator:129`, nhánh `125->129` | token rỗng sau khi tách header | `user_delete`, `user_me`, `book_create` |
| `update_email:136-137` | body sai schema | `user_update_email` |
| `User.decode_auth_token:51` | token đã hết hạn | `user_update_email` |

Hành vi của bản dịch ở những chỗ này chưa được kiểm tra, kể cả khi endpoint đạt PASS. Bộ fuzz được giữ nguyên, không bổ
sung case để lấp chỗ thiếu.

Chạy lại, tại root của repo:

```bash
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/coverage_check.py results/compiler_fuzz_run_1/inputs/*.jsonl
```

## Vì sao chưa có endpoint Java/Spring

Lượt này chỉ có 14 endpoint VAmPI. 51 endpoint Java/Spring trong dataset (`spring-rest-example` 9, `blogapi` 42) **chưa có
bộ fuzz, chưa đo coverage và chưa chạy vòng lặp này**. Chúng vẫn nằm trong dataset 65 endpoint, không bị loại. Lý do là hạ
tầng hiện tại chỉ dùng được cho VAmPI:

| Phần | VAmPI đang có | Java/Spring còn thiếu |
| --- | --- | --- |
| Chạy app thật | `oracle.py` nạp app Flask ngay trong Python, dùng SQLite | Oracle cho Spring: build và khởi động app, nạp fixture, gửi HTTP, đọc lại MySQL. Repo mới có source đã cắt, chưa có file build |
| Sinh fuzz | `fuzzgen.py` gắn với route, schema và database của VAmPI | Prompt, định dạng fixture và cách đăng nhập cho từng app |
| Đo coverage | `coverage.py`, chỉ đo được Python | Công cụ cho JVM, dự kiến JaCoCo |
| So với bản dịch | `lean_side.py` và `State` cố định của VAmPI | Hàm nạp/xuất `State` ra JSON theo schema cố định để so database |

Phải có oracle trước: fuzz cần chạy trên app thật mới biết kết quả đúng và coverage. Vì vậy phần Java được để lại sau khi
xong VAmPI. Không có số liệu nào ở trên áp dụng cho Java/Spring.

## Giới hạn

- Các case này được dùng làm feedback (bộ dev), nên điểm ở đây **không phải điểm cuối** và không đo khả năng tổng quát
  hóa. Cần chấm trên bộ frozen riêng. PASS không phải chứng minh hình thức.
- Bộ fuzz do Qwen sinh và được giữ nguyên. Năm endpoint còn dòng tới được nhưng chưa có case nào chạy qua:
  `user_update_email`, `user_delete`, `user_me`, `book_get_details`, `book_create`.
- Fuzz của `auth_login` được sinh ở lượt thử: tối đa 5 lần gọi, prompt chứa toàn bộ source app. 13 endpoint kia tối đa
  8 lần gọi, prompt chỉ chứa phần code liên quan.
- Chi phí sinh bộ fuzz không nằm trong bảng.
- Mới một lượt chạy, một model.

## Các lượt chạy (`results/compiler_fuzz_run_1/vampi/`)

| Thư mục | Dùng cho | Ghi chú |
| --- | --- | --- |
| `run-20261224-140756` | 3 endpoint đầu | Bị ngắt khi `book_create` đang ở vòng 2, chưa có câu trả lời nào có code. Không tính phần dở này |
| `run-20261224-161310` | 10 endpoint | `database_populate` mất mạng từ vòng 2 nên không tính. File `results.json` gốc vẫn còn số của lần hỏng đó |
| `run-20261224-195529` | `database_populate` | Chạy lại từ bản direct, đủ 5 vòng |

`book_create` được chạy lại từ bản direct, đủ 5 vòng, trong `run-20261224-161310`. Một lượt khác (`20261224-161147`) dừng
ngay ở vòng 0, chưa gọi model nên không chép vào đây.

## Dữ liệu trong `results/compiler_fuzz_run_1/`

```text
summary.json    tổng hợp: cấu hình, chi phí, kết quả từng endpoint, sha256 của bộ fuzz
final/          bản Lean tốt nhất của từng endpoint
inputs/         bộ fuzz đã dùng
vampi/run-*/    log gốc: prompt, câu trả lời, bản Lean và report của từng vòng
```
