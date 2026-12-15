# Differential test: bản dịch Lean so với app VAmPI thật

Mỗi case nạp cùng một DB vào SQLite (app Python) và vào `State` (Lean), gửi cùng một request, rồi so
**status, body và DB sau request**. Đây là kiểm thử: PASS không chứng minh bản dịch đúng với mọi input.

```
inputs/*.jsonl  ──>  oracle.py (app thật, qua Flask test_client)  ─┐
(định dạng chung)──>  lean_side.py (#eval Impl.lean)               ─┴─> run.py so sánh ──> report.json
```

| File | Vai trò | Riêng cho |
|---|---|---|
| `inputs.py` | Định dạng file đầu vào chung (JSONL), dựng header `Authorization` lúc chạy | dùng chung |
| `fuzz.py` | Sinh đầu vào bằng Hypothesis, seed cố định → `inputs/fuzz.jsonl` | VAmPI (chiến lược sinh) |
| `cases.py` | Case viết tay làm bộ cơ bản → `inputs/handwritten.jsonl` | VAmPI |
| `oracle.py` | Chạy app Python thật, đọc DB, ghi lại kết quả thư viện (JWT, regex, SQL, jsonschema) | Python/Flask |
| `lean_side.py` | Dựng `State`/`Environment` và `#eval` handler | thư viện `Common` của VAmPI |
| `run.py` | Ghép các phần, so sánh, nhóm lỗi theo mẫu | dùng chung |

Thêm app Java/Kotlin sau này: giữ định dạng file đầu vào, viết oracle riêng (vd. `MockMvc`) và phía Lean riêng.

## Cài và chạy (từ root repo)

```powershell
py -3.11 -m venv benchmarks/vampi/.venv
benchmarks/vampi/.venv/Scripts/python -m pip install -r benchmarks/vampi/verification/differential/requirements.txt
lake build
$env:PYTHONUTF8=1
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/cases.py   # tạo lại case tay
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/fuzz.py --per-endpoint 100 --seed 0
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/run.py
```

`run.py`: `--inputs <file.jsonl>` (lặp được; mặc định cả hai file), `--impl-dir <thư mục <endpoint>/Impl.lean>`,
`--only a,b`, `--out report.json`. Exit code 0 khi mọi endpoint PASS. Bộ fuzz mất khoảng 6–7 phút.

## Định dạng đầu vào

Mỗi dòng một case; xem docstring của `inputs.py`. Tóm tắt:
`endpoint, name, method, path ("/users/v1/{}"), params, auth (null | {"raw"} | {"jwt": claim tương đối theo
giờ chạy}), body (không có = không gửi body), fixture ({bảng: [dòng theo tên cột thật]}), choices (giá trị
cho các lần random của app)`.

## Quy ước "thư viện ngoài" (Environment)

Verifier lấy kết quả từ chính thư viện Python rồi đưa vào Lean dưới dạng bảng tra:

| Trường | Đầu vào mà `Impl.lean` phải truyền |
|---|---|
| `decodeJwt` | chuỗi token thô |
| `regexSearch` | **chuỗi được kiểm** (email), không phải pattern |
| `sqlLookup` | **cả câu SQL** `SELECT * FROM users WHERE username = '<username>'` |
| `validationError` | tên schema và body |
| `bindPassword` | giá trị JSON không phải chuỗi; kết quả là `CAST(? AS TEXT)` của SQLite, lỗi nếu SQLite không bind được |

`Common/State.lean` hiện chưa ghi quy ước cho `regexSearch` và `sqlLookup`, nên model dịch phải đoán.

## Giới hạn

- `connexion` tự từ chối một số request trước handler (thiếu/sai header Bearer, trường không phải chuỗi);
  các case đó được đếm là "stopped by connexion", không chấm. Bản Lean không mô hình lớp này.
- Body của lỗi 500 và của 204 không được so. Token đăng nhập được so theo claim, không so chuỗi.
- Fuzz chỉ sinh số nguyên, không sinh số thực.
- Biến thể `even/odd clock` và `commit fails` không đổi hành vi app thật; bản dịch phụ thuộc vào chúng sẽ FAIL.
