# Verification Guide — baseline chung Lean 4.15.0

Tái lập toàn bộ kiểm tra VAmPI: **root build**, **audit**, **43 ca handler** và
**20 ca parser** đối chiếu Python–Lean. Không gọi LLM hoặc cần API key/server API.

## 1. Clone và chọn workspace

```bash
git clone https://github.com/24520871/FormalWebAPI.git
cd FormalWebAPI

# Khi bản tích hợp còn ở branch riêng; bỏ qua nếu đã merge vào nhánh đang dùng:
git switch benchmark/vampi-lean4
```

**Toàn bộ lệnh bên dưới chạy tại root `FormalWebAPI/`.** Một `lean-toolchain`,
`lakefile.lean` và `lake-manifest.json` tại root phục vụ cả `WebApiBench` và
`VampiFormal`. Các thư mục benchmark chỉ tách source/metadata/tools/báo cáo,
không chọn phiên bản Lean riêng. Quy tắc chi tiết: [BASELINE.md](../../BASELINE.md).

## 2. Cài Elan và Lean 4.15.0

Ví dụ Linux/macOS hoặc Windows qua WSL, cần Git và `curl`:

```bash
curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
  | sh -s -- -y --default-toolchain none
source "$HOME/.elan/env"

elan toolchain install leanprover/lean4:v4.15.0
lean --version
lake --version
```

`lean --version` phải báo **4.15.0**. Elan chọn theo file ở root; không cần thay
global default. Dependency Lean hiện chỉ dùng core/Std/Lean trong toolchain,
không có Mathlib hay package ngoài. Mọi API trong cùng đợt đánh giá dùng cùng
compiler và lockfile này.

## 3. Build toàn bộ thư viện

```bash
lake build
```

Kỳ vọng exit code `0`, `Build completed successfully.`, cả `WebApiBench` và
`VampiFormal` được build. Lake đăng ký source VAmPI tại
`benchmarks/vampi/formal_ground_truth/`; module gốc import models, properties,
proofs và adapter đối chiếu. Các submodule cũng được glob để không bỏ sót file.

Cache root `.lake/` được tạo tự động và không commit. Nếu cần build sạch:

```bash
lake clean
lake build
```

## 4. Audit ground truth

```bash
lake env lean benchmarks/vampi/tools/audit_vampi.lean
```

Dòng kỳ vọng trên baseline hiện tại:

```text
PASS: audited 679 kernel-safe project declarations (170 theorem declarations); only standard Lean axioms allowed.
```

Audit duyệt khai báo kernel-safe trong namespace `VampiFormal`, từ chối project
axiom và phụ thuộc ngoài `propext`, `Classical.choice`, `Quot.sound`. Vì vậy
phụ thuộc `sorryAx` do proof chưa hoàn chỉnh làm lệnh thất bại. Ground truth
không chứa `sorry`/`admit`. Unsafe compiler IR không phải bằng chứng kernel và
được loại khỏi audit. Các dòng in axiom chuẩn bên dưới dòng PASS là bình thường.

170 gồm cả theorem/equation do Lean sinh; không phải 170 security theorems viết
tay. Baseline cũ 4.8.0 có 649/162, đã được thay thế bởi 4.15.0 và helper parser
có thể rút gọn trong kernel. Thay compiler/mã nguồn có thể thay số lượng; phải
audit/review và cập nhật báo cáo, không dùng số lượng làm thước đo độ an toàn.

Audit này dành cho VAmPI ground truth; candidate/exercise của pipeline hoặc API
khác cần audit theo phạm vi và chính sách được khai báo cho chúng.

## 5. Python 3.10 và dependency nguồn

VAmPI giữ stack thư viện gốc cũ. Dùng **Python 3.10**, không tự thay bằng Python
mới nhất. Tạo môi trường riêng cho runtime nguồn nhưng vẫn đứng tại root:

```bash
python3.10 -m venv benchmarks/vampi/.venv
source benchmarks/vampi/.venv/bin/activate
python --version
python -m pip install -r benchmarks/vampi/tools/verification-requirements.txt
```

Nếu chưa có Python 3.10, một lựa chọn là `uv` (xem
[cài đặt chính thức](https://docs.astral.sh/uv/getting-started/installation/)):

```bash
uv python install 3.10
uv venv --python 3.10 benchmarks/vampi/.venv
source benchmarks/vampi/.venv/bin/activate
uv pip install -r benchmarks/vampi/tools/verification-requirements.txt
```

Chọn một cách. `python --version` phải là `3.10.x`, báo cáo tham chiếu dùng
3.10.22. Requirements pin Flask 2.2.2, Flask-SQLAlchemy 3.0.3, SQLAlchemy 2.0.2,
PyJWT 2.6.0, jsonschema 4.17.3 và Werkzeug 2.2.3 tương thích. Không cần dependency
harness LLM hoặc cài upstream Connexion để đối chiếu handler.

## 6. Đối chiếu source và Lean

Sau build và kích hoạt Python environment, chạy tại root:

```bash
python benchmarks/vampi/tools/verify_vampi.py \
  --report benchmarks/vampi/results/reports/vampi_validation.json
```

Kết quả JSON phải có các giá trị:

```json
{
  "artifacts": {
    "endpoint_slices": 14,
    "tasks": 5,
    "references": "valid"
  },
  "handler_differential_cases": 43,
  "header_parser_cases": 13,
  "single_character_split_cases": 7,
  "result": "PASS",
  "lean_toolchain": "leanprover/lean4:v4.15.0"
}
```

Output thực tế còn có dependency baseline, commit nguồn, runtime versions và
danh sách ca. Script trả exit code khác `0` khi có sai khác. Nó kiểm tra:

1. Shared lockfile không có package ngoài và các benchmark không có config Lean
   riêng; toolchain trong metadata phải khớp root.
2. 14 source/spec slices, source nguyên văn, schema, JSON/YAML và các references.
3. Contract Lean đầu vào task T5 có biên dịch được trong workspace chung.
4. 43 ca handler: so sánh **status, normalized wire body và toàn bộ bảng
   users/books sau commit** với controller/model Python gốc, SQLite in-memory.
5. 13 header và 7 delimiter edge cases: so sánh parser Lean với Python `split`,
   gồm empty segments, repeated/trailing spaces, tab và Unicode.

43 ca handler gốc giữ nguyên, gồm BOLA password/sách, mass assignment/truthiness,
enumeration, SQL injection, email bỏ qua URL, token lỗi, thứ tự schema–auth,
unique constraint, orphan book, ID reuse và populate collision.

Báo cáo ở `results/reports/` được version control. Chạy lại có thể đổi thông tin
runtime; review diff và kết quả trước khi cập nhật artifact tham chiếu.

## 7. Tái tạo processed data và kiểm tra compiler evaluator

Tùy chọn, chạy từ root với Python environment đã kích hoạt:

```bash
python benchmarks/vampi/tools/prepare_vampi.py
python benchmarks/vampi/tools/verify_vampi.py
```

Generator đọc toolchain ở root, tái tạo slices/schema/metadata/delta từ source
vendored, commit `f16052dce83f05847133ec98f01c5193a41de7d8`. Không cần `.git`
lồng hoặc clone VAmPI thêm. Artifact paths trong task tương đối với
`path_base: benchmarks/vampi`, còn `evaluation.working_directory: .` là root.

Compiler evaluator cũng gọi `lake env lean` trong workspace chung:

```bash
python benchmarks/vampi/harness/evaluators/lean_compiler.py \
  benchmarks/vampi/formal_ground_truth/VampiFormal/Properties/Invariants.lean
```

CI tại `.github/workflows/ci.yml` thực hiện root build, VAmPI audit và source
replay bằng Python 3.10 khi branch được công bố và workflow chạy trên GitHub.

## 8. Phạm vi và xử lý lỗi

Build/audit là kiểm tra Lean cho model và proof; 43+20 ca là bằng chứng đối chiếu
hữu hạn, không phải chứng minh tương đương mọi Python execution. Mô hình quan sát
parsed-request handler + persistent state, không chứng minh routing Connexion
hoặc thời gian regex/ReDoS. V1 giữ lỗi nguồn, V2 vá các policy được chỉ định.
Xem [MODELING.md](formal_ground_truth/MODELING.md) và
[báo cáo](results/reports/vampi_ground_truth.md).

| Lỗi | Cách xử lý |
|---|---|
| Lean khác 4.15.0 | Về root, kiểm tra `lean-toolchain` và executable Elan trong `$HOME/.elan/bin` |
| Không có `lake`/`lean` | `source "$HOME/.elan/env"` hoặc mở lại shell |
| Không tìm thấy module `VampiFormal` | Chạy `lake build` tại root, dùng `lake env lean` |
| Phát hiện config Lean riêng dưới benchmark | Loại cấu hình riêng qua review và đăng ký thư viện trong root Lake |
| Lỗi SQLAlchemy/typing | Dùng Python 3.10 và đúng requirements verification |
| Python thiếu module | Kích hoạt environment VAmPI rồi cài requirements |
| Audit/mismatch thất bại | Giữ output lỗi; kiểm tra baseline/branch và diff, không sửa expected để ép PASS |

Branch làm việc: `benchmark/vampi-lean4`. Review/commit rồi merge theo quy trình
nhóm; nếu cần hoàn tác commit đã merge, dùng `git revert <commit>`. Branch không
tự lưu thay đổi chưa commit. Cache, venv, secrets và log nháp được ignore.
