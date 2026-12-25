# Báo cáo 25/12/2026: dịch Web API sang Lean (T1)

Ba phương pháp đã chạy, cùng model `qwen4-35b-a3b-agx`, temperature 0.2:

| Phương pháp | Số lượt | Endpoint | Đã kiểm tra |
| --- | ---: | --- | --- |
| 1. Direct Generation | 2 | 65 (VAmPI 14, `spring-rest-example` 9, `blogapi` 42) | Compile + chữ ký; riêng VAmPI run 1 có thêm fuzz (mục 3) |
| 2. Compiler Feedback | 3 | 65 | Compile + chữ ký |
| 3. Compiler + Fuzz Feedback | 1 | 14 (VAmPI) | Compile + chữ ký, fuzz |

Trong mục 1 và 2, **PASS chỉ có nghĩa là bản Lean compile được, đúng chữ ký và không có từ khóa cấm** (`sorry`, `axiom`...).
Nó chưa cho biết bản dịch có hành vi giống API thật không, nên không so trực tiếp với PASS của mục 3.

## 1. Direct Generation — Run 1, 2 (23–25/12/2026)

Mỗi endpoint chỉ gọi model một lần, không gửi lỗi lại để sửa (`--repairs 0`). Hai lượt độc lập, cùng cấu hình.

| Lượt | Hệ thống | PASS | Prompt tokens | Completion tokens | Tổng token | Lần gọi | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Run 1 | VAmPI | 11/14 | 134.499 | 3.551 | 138.050 | 14 | 985 |
| | `spring-rest-example` | 1/9 | 52.079 | 7.722 | 59.801 | 9 | 651 |
| | `blogapi` | 10/42 | 340.122 | 31.127 | 371.249 | 42 | 3.390 |
| | **Tổng** | **22/65 (33,8%)** | **526.700** | **42.400** | **569.100** | **65** | **5.026** |
| Run 2 | VAmPI | 10/14 | 134.499 | 6.746 | 141.245 | 14 | 1.217 |
| | `spring-rest-example` | 0/9 | 52.079 | 6.186 | 58.265 | 9 | 617 |
| | `blogapi` | 8/42 | 340.122 | 30.851 | 370.973 | 42 | 3.518 |
| | **Tổng** | **18/65 (27,7%)** | **526.700** | **43.783** | **570.483** | **65** | **5.351** |

- VAmPI FAIL ở run 1: `user_update_email`, `auth_login`, `user_list`; ở run 2: `user_update_email`, `book_create`,
  `user_list`, `user_update_password`.
- Mọi lần FAIL đều do Lean không compile, trừ `blogapi-PostController/getAllPosts` ở run 1: câu trả lời không có khối Lean.
- Vòng lặp fuzz ở mục 3 bắt đầu từ bản dịch của run 1.

## 2. Compiler Feedback — Run 1, 2, 3 (22–24/12/2026)

Dịch từ đầu, nếu không đạt thì gửi lỗi compiler lại cho model sửa. Run 2 và 3 cho sửa tối đa 2 lần, tức tối đa 3 lần gọi
mỗi endpoint.

Số endpoint PASS:

| Hệ thống | Direct run 1 | Direct run 2 | Compiler run 1 | Compiler run 2 | Compiler run 3 |
| --- | ---: | ---: | ---: | ---: | ---: |
| VAmPI | 11/14 | 10/14 | 14/14 | 14/14 | 14/14 |
| `spring-rest-example` | 1/9 | 0/9 | 8/9 | 5/9 | 8/9 |
| `blogapi` | 10/42 | 8/42 | 31/42 | 31/42 | 33/42 |
| **Tổng** | **22/65 (33,8%)** | **18/65 (27,7%)** | **53/65 (81,5%)** | **50/65 (76,9%)** | **55/65 (84,6%)** |

Chi phí:

| Lượt | Hệ thống | Prompt tokens | Completion tokens | Tổng token | Lần gọi | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Run 1 | VAmPI | 164.857 | 38.680 | 203.537 | 22 | 4.321 |
| | `spring-rest-example` | 124.458 | 5.915 | 130.373 | 10 | 1.006 |
| | `blogapi` | 807.076 | 68.561 | 875.637 | 92 | 5.475 |
| | **Tổng** | **1.096.391** | **113.156** | **1.209.547** | **124** | **10.802** |
| Run 2 | VAmPI | 155.468 | 4.027 | 159.495 | 16 | 1.014 |
| | `spring-rest-example` | 136.865 | 8.195 | 145.060 | 22 | 732 |
| | `blogapi` | 812.262 | 76.154 | 888.416 | 93 | 5.880 |
| | **Tổng** | **1.104.595** | **88.376** | **1.192.971** | **131** | **7.626** |
| Run 3 | VAmPI | 167.644 | 6.823 | 174.467 | 17 | 1.156 |
| | `spring-rest-example` | 119.445 | 9.871 | 129.316 | 19 | 791 |
| | `blogapi` | 770.426 | 69.387 | 839.813 | 89 | 5.462 |
| | **Tổng** | **1.057.515** | **86.081** | **1.143.596** | **125** | **7.409** |

- **So với direct:** số endpoint PASS tăng từ 18–22 lên 50–55, tổng token gấp khoảng 2,0–2,1 lần.
- **Endpoint khó:** `blogapi-TagController/getAllTags` không PASS ở lượt nào, kể cả direct. `blogapi-PostController/addPost`
  chỉ PASS ở direct run 2, không PASS ở cả ba lượt compiler feedback.
- **Dao động giữa các lượt:** `spring-rest-example` đạt 5/9 ở run 2 nhưng 8/9 ở run 3 dù cùng cấu hình, nên một lượt chạy là chưa đủ.

Lưu ý khi dùng số của run 1:

- `spring-rest-example` ở run 1 dùng prompt khác (`impl_translator_v2.md`, các lượt còn lại dùng
  `impl_translator_t1_compact.md`). Vì vậy không lấy trung bình cả ba lượt như ba lần lặp của một cấu hình.
- Token của VAmPI ở run 1 thấp hơn thực tế: 5 lần gọi bị cắt vì hết độ dài và log không ghi token của chúng.

Danh sách FAIL và số liệu từng controller: `README.md` và `reports/` trong `results/direct_generation_run_1/`, `_2/` và
`results/compiler_feedback_run_1/`, `_2/`, `_3/`.

## 3. Compiler + Fuzz Feedback — Run 1 (24/12/2026), chỉ VAmPI

Vòng lặp sửa bản dịch VAmPI bằng lỗi compiler và kết quả fuzz (`harness/verify.py`). Không dịch lại: vòng 0 là bản
Direct Generation có sẵn (`results/direct_generation_run_1/vampi/run-20261223T082553Z-5b40fc`), Qwen chỉ sửa từ đó.

- **Model:** `qwen4-35b-a3b-agx` (server báo `qwen4-35b-a3b`), temperature 0.2, tối đa 16.384 token cho prompt và trả lời.
- **Ngân sách:** tối đa 5 vòng fuzz, mỗi vòng tối đa 3 lần gọi để ra bản compile được. Đúng hết case thì dừng.
- **Feedback:** lỗi compiler, hoặc loại sai lệch (status, tên trường, tên bảng). Không lộ request, fixture hay giá trị.

### Kết quả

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

### Coverage của bộ fuzz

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

### Vì sao chưa chạy fuzz cho endpoint Java/Spring

Lượt này chỉ có 14 endpoint VAmPI. 51 endpoint Java/Spring trong dataset (`spring-rest-example` 9, `blogapi` 42) **chưa có
bộ fuzz, chưa đo coverage và chưa chạy vòng lặp này**. Chúng vẫn nằm trong dataset 65 endpoint, không bị loại. Bản dịch
Java đã có ở mục 1 và 2, nhưng hạ tầng sinh fuzz và so hành vi hiện chỉ dùng được cho VAmPI:

| Phần | VAmPI đang có | Java/Spring còn thiếu |
| --- | --- | --- |
| Chạy app thật | `oracle.py` nạp app Flask ngay trong Python, dùng SQLite | Oracle cho Spring: build và khởi động app, nạp fixture, gửi HTTP, đọc lại MySQL. Repo mới có source đã cắt, chưa có file build |
| Sinh fuzz | `fuzzgen.py` gắn với route, schema và database của VAmPI | Prompt, định dạng fixture và cách đăng nhập cho từng app |
| Đo coverage | `coverage.py`, chỉ đo được Python | Công cụ cho JVM, dự kiến JaCoCo |
| So với bản dịch | `lean_side.py` và `State` cố định của VAmPI | Hàm nạp/xuất `State` ra JSON theo schema cố định để so database |

Phải có oracle trước: fuzz cần chạy trên app thật mới biết kết quả đúng và coverage. Vì vậy phần Java được để lại sau khi
xong VAmPI. Không có số liệu nào ở trên áp dụng cho Java/Spring.

### Giới hạn

- Các case này được dùng làm feedback (bộ dev), nên điểm ở đây **không phải điểm cuối** và không đo khả năng tổng quát
  hóa. Cần chấm trên bộ frozen riêng. PASS không phải chứng minh hình thức.
- Bộ fuzz do Qwen sinh và được giữ nguyên. Năm endpoint còn dòng tới được nhưng chưa có case nào chạy qua:
  `user_update_email`, `user_delete`, `user_me`, `book_get_details`, `book_create`.
- Fuzz của `auth_login` được sinh ở lượt thử: tối đa 5 lần gọi, prompt chứa toàn bộ source app. 13 endpoint kia tối đa
  8 lần gọi, prompt chỉ chứa phần code liên quan.
- Chi phí sinh bộ fuzz không nằm trong bảng.
- Mới một lượt chạy, một model.

### Các lượt chạy (`results/compiler_fuzz_run_1/vampi/`)

| Thư mục | Dùng cho | Ghi chú |
| --- | --- | --- |
| `run-20261224-140756` | 3 endpoint đầu | Bị ngắt khi `book_create` đang ở vòng 2, chưa có câu trả lời nào có code. Không tính phần dở này |
| `run-20261224-161310` | 10 endpoint | `database_populate` mất mạng từ vòng 2 nên không tính. File `results.json` gốc vẫn còn số của lần hỏng đó |
| `run-20261224-195529` | `database_populate` | Chạy lại từ bản direct, đủ 5 vòng |

`book_create` được chạy lại từ bản direct, đủ 5 vòng, trong `run-20261224-161310`. Một lượt khác (`20261224-161147`) dừng
ngay ở vòng 0, chưa gọi model nên không chép vào đây.

### Dữ liệu trong `results/compiler_fuzz_run_1/`

```text
summary.json    tổng hợp: cấu hình, chi phí, kết quả từng endpoint, sha256 của bộ fuzz
final/          bản Lean tốt nhất của từng endpoint
inputs/         bộ fuzz đã dùng
vampi/run-*/    log gốc: prompt, câu trả lời, bản Lean và report của từng vòng
```
