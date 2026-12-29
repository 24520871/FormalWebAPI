# Differential test: bản dịch Lean so với app VAmPI thật

Mỗi input nạp cùng một DB vào SQLite (app Python) và vào `State` (Lean), gửi cùng một request, rồi so
**status, header `Content-Type`, body và DB sau request**. Đây là kiểm thử: PASS không chứng minh bản dịch đúng với mọi input.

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
| `coverage_check.py` | Chỉ chạy app Python: bao nhiêu input tới được hàm xử lý, coverage dòng/nhánh của hàm xử lý và các hàm app nó gọi |
| `scope.py` | Hàm nào thuộc phạm vi một endpoint (dùng cho coverage và `benchmarks/complexity.py`) |
| `handoff/` | `BRIEF.md` và `package.py`: gói zip cho phiên độc lập viết bộ sinh input được chấm |
| `fuzz.py`, `inputs/dev/` | **Bộ dev**: viết sau khi đã đọc bản dịch, thiên về lỗi của nó. Chỉ để phát triển verifier, không dùng để chấm |

Bộ held-out (`inputs/frozen/`) và generalization gap: xem [docs/heldout.md](../../../../docs/heldout.md).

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

`run.py`: `--inputs <file.jsonl>` (lặp được, vd. bộ dev), `--impl-dir <thư mục <endpoint>/Impl.lean>`,
`--only a,b`, `--out report.json`. Exit code 0 khi mọi endpoint PASS.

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
- Lỗi 500 do framework trả lời nên chỉ so status; 204 không so body. Header chỉ so `Content-Type`:
  handler VAmPI không đặt header nào khác, còn `Content-Length` phụ thuộc cách viết JSON. Token đăng nhập được so theo claim.
- Coverage không thấy exception trong biểu thức (vd. đọc thuộc tính của dòng không tồn tại): đủ
  coverage vẫn cần suy luận riêng cho những đường đó.
- Bộ dev (`fuzz.jsonl`) chưa có case đăng nhập thành công, admin xóa user, hay xem sách thành công. Quy ước cho bộ sinh mới:
  mục "Generation rules" trong `handoff/BRIEF.md`.
- Lean `#eval` chạy code do model sinh ngay trên máy, chưa có sandbox.
