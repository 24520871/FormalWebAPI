# Differential test: bản dịch Lean so với app VAmPI thật

Mỗi input nạp cùng một DB vào SQLite (app Python) và vào `State` (Lean), gửi cùng một request, rồi so
**status, body và DB sau request**. Đây là kiểm thử: PASS không chứng minh bản dịch đúng với mọi input.

```
inputs/frozen/*.jsonl ──> oracle.py (app thật)            ─┐
  (+ MANIFEST.json)   ──> lean_side.py (#eval Impl.lean)  ─┴─> run.py so sánh ──> report.json
                              ▲
                    routes.py: manifest.json + task T1 (một nguồn duy nhất cho route ↔ hàm Python ↔ hàm Lean)
```

| File | Vai trò |
|---|---|
| `inputs.py` | Định dạng input chung (JSONL), dựng header `Authorization` lúc chạy, `freeze` (ghi sha256) |
| `routes.py` | Suy endpoint từ method + path; lấy hàm Lean và chữ ký từ task T1. Chỉ bảng 6 kiểu request là viết tay |
| `oracle.py` | Chạy app Python thật, đọc DB, ghi kết quả thư viện (JWT, regex, SQL, jsonschema, binding) |
| `lean_side.py` | Dựng `State`/`Environment` và `#eval` hàm Lean |
| `run.py` | Ghép, so sánh, nhóm lỗi theo mẫu. Mặc định chỉ chạy `inputs/frozen` và kiểm hash |
| `coverage_check.py` | Chỉ chạy app Python: bao nhiêu input tới được hàm xử lý, coverage dòng/nhánh |
| `handoff/` | `BRIEF.md` và `package.py`: gói zip cho phiên độc lập viết bộ sinh input được chấm |
| `cases.py`, `fuzz.py`, `inputs/dev/` | **Bộ dev**: viết sau khi đã đọc bản dịch, thiên về lỗi của nó. Chỉ để phát triển verifier, không dùng để chấm |

## Chống thiên lệch

1. **Entry point khóa lúc dịch:** `harness.translate` chỉ chấp nhận bản dịch có đúng tên hàm và chữ ký trong
   task T1 (kiểm bằng Lean). Verifier đọc cùng task đó, nên không thể lệch.
2. **Input chấm điểm viết mù:** bộ sinh cho `inputs/frozen/` do một phiên độc lập viết, chỉ từ gói zip
   (app, OpenAPI, manifest, schema, định dạng input, công cụ chạy app thật). Không có bản dịch, Lean, lịch sử git.
3. **Đóng băng:** `python inputs.py freeze inputs/frozen` ghi `MANIFEST.json`; commit nó **trước** khi chấm bản
   dịch nào. `run.py` từ chối file bị sửa sau đó và ghi hash vào báo cáo.

## Cài và chạy (từ root repo)

```powershell
py -3.11 -m venv benchmarks/vampi/.venv
benchmarks/vampi/.venv/Scripts/python -m pip install -r benchmarks/vampi/verification/differential/requirements.txt
lake build
$env:PYTHONUTF8=1
python benchmarks/vampi/verification/differential/handoff/package.py      # tạo zip cho phiên độc lập
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/coverage_check.py <file.jsonl>
benchmarks/vampi/.venv/Scripts/python benchmarks/vampi/verification/differential/run.py   # chấm bằng inputs/frozen
```

### Sandbox không cài Python/Flask (tách oracle và Lean)

Giữ nguyên `sbx`. **Ngoài sandbox**, trên máy có Python 3.11 với
`requirements.txt` đã cài và cùng phiên bản raw VAmPI, chạy app thật để
xuất kết quả oracle (không biên dịch hay chạy Lean ở bước này):

```bash
python3.11 benchmarks/vampi/verification/differential/run.py \
  --inputs benchmarks/vampi/verification/differential/inputs/dev/handwritten.jsonl \
  --only home --export-oracle results/raw_outputs/vampi_diff/oracle-home.json
```

Chép `oracle-home.json` vào repo được mount trong `sbx` (thư mục
`results/raw_outputs/` đã Git ignore). **Trong `sbx`**, so với Lean:

```bash
/home/agent/formalwebapi-venv/bin/python \
  benchmarks/vampi/verification/differential/run.py \
  --inputs benchmarks/vampi/verification/differential/inputs/dev/handwritten.jsonl \
  --only home --oracle-records results/raw_outputs/vampi_diff/oracle-home.json \
  --impl-dir results/raw_outputs/vampi_translate/backend-reopened \
  --out results/raw_outputs/vampi_diff/home.json
```

Verifier kiểm tra hash của case và raw source, từ chối record không khớp.
Chỉ dùng record **tin cậy được tạo bởi app thật**: hash không phải chữ ký số
và không chứng minh ai đã tạo record. Không thể chấm độc lập nếu chưa có
oracle record; không tạo response giả từ bản Lean.

`run.py`: `--inputs <file.jsonl>` (lặp được; mặc định các file frozen), `--impl-dir <thư mục <endpoint>/Impl.lean>`,
`--only a,b`, `--out report.json`. Exit code 0 khi mọi endpoint PASS. Bộ dev dùng `--inputs inputs/dev/<file>.jsonl`.

## Định dạng đầu vào

Mỗi dòng một case; xem docstring của `inputs.py`. Tóm tắt:
`name, method, path (theo OpenAPI), params, auth (null | {"raw"} | {"jwt": claim tương đối theo
giờ chạy}), body (không có = không gửi body), fixture ({bảng: [dòng theo tên cột thật]}), choices (giá trị
cho các lần random của app)`.

## Quy ước "thư viện ngoài" (Environment)

| Trường | Đầu vào mà `Impl.lean` phải truyền |
|---|---|
| `decodeJwt` | chuỗi token thô |
| `regexSearch` | **chuỗi được kiểm** (email), không phải pattern |
| `sqlLookup` | **cả câu SQL** `SELECT * FROM users WHERE username = '<username>'` |
| `validationError` | tên schema và body |
| `bindPassword` | giá trị JSON không phải chuỗi; kết quả `CAST(? AS TEXT)` của SQLite, lỗi nếu không bind được |

Quy ước của `regexSearch` và `sqlLookup` được ghi ngay tại khai báo trong `Common/State.lean`, file này nằm trong prompt dịch.
Các bản dịch sinh trước khi có chú thích đó phải đoán quy ước, nên cần dịch lại trước khi chấm.

## Giới hạn

- connexion tự trả lời một số request trước hàm xử lý; các case đó được đếm là "stopped by connexion", không chấm.
- Body của lỗi 500 và của 204 không được so. Token đăng nhập được so theo claim.
- Coverage không thấy exception trong biểu thức (vd. đọc thuộc tính của dòng không tồn tại): bộ dev đạt đủ
  coverage các nhánh tới được mà vẫn cần suy luận riêng cho những đường đó.
- Lean `#eval` chạy code do model sinh ngay trên máy, chưa có sandbox.
