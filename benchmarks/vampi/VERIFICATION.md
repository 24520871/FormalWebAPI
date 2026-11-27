# Verification Guide — xác minh phép dịch VAmPI → Lean 4

Hướng dẫn chính dành cho người nhận repository: kiểm tra source/provenance, cài
môi trường, build, audit, đối chiếu Python–Lean và ghi nhận bằng chứng review.
Quy trình không gọi LLM, không cần API key, server API hoặc database bên ngoài.

| Kiểm tra | Xác nhận được | Chưa đủ để kết luận |
|---|---|---|
| `lake build` | Lean chấp nhận model/property/proof | Dịch đúng mọi hành vi Python |
| Audit | Proof dùng dependency theo policy | Property đúng toàn bộ yêu cầu tự nhiên |
| Đối chiếu | Output/state khớp các ca đã chạy | Tương đương tất cả execution |

V1 giữ lỗi nguồn; V2 là bản vá do benchmark thiết kế. Property sai trên V1 có
thể cần phản ví dụ thay vì proof khẳng định nó đúng. Chi tiết abstraction và
phạm vi tại [MODELING.md](formal_ground_truth/MODELING.md).

## 1. Clone đúng bản và chọn workspace

Ví dụ dùng Bash trên Linux/macOS hoặc Windows qua WSL:

```bash
git clone --branch benchmark/vampi-lean4 \
  https://github.com/24520871/FormalWebAPI.git
cd FormalWebAPI
git rev-parse HEAD
git status --short
```

Nếu bản tích hợp đã merge, checkout đúng nhánh/commit được nhóm cung cấp. Ghi
SHA commit vào báo cáo; checkout sạch giúp kết quả gắn với commit. Nếu có thay
đổi local, ghi rõ và review chúng trước khi so với baseline.

**Mọi lệnh sau chạy tại root `FormalWebAPI/`.** Cả `WebApiBench` và `VampiFormal`
dùng chung `lean-toolchain`, `lakefile.lean`, `lake-manifest.json` tại root;
benchmark con không có cấu hình Lean riêng. Xem [BASELINE.md](../../BASELINE.md).

## 2. Cài Lean 4.15.0 và Python 3.10

### Lean

Nếu chưa có Elan, cần Git và `curl`:

```bash
curl -sSfL https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh \
  | sh -s -- -y --default-toolchain none
source "$HOME/.elan/env"
```

Sau đó:

```bash
elan toolchain install leanprover/lean4:v4.15.0
lean --version
lake --version
```

Lean phải báo **4.15.0**. Elan chọn theo file ở root, không cần đổi global
default. Baseline chỉ dùng core/Std/Lean, không có Mathlib/package Lean ngoài.

### Python

Với Python 3.10 đã cài:

```bash
python3.10 -m venv benchmarks/vampi/.venv
source benchmarks/vampi/.venv/bin/activate
python -m pip install -r benchmarks/vampi/tools/verification-requirements.txt
python --version
```

Nếu chưa có Python 3.10, có thể dùng `uv` sau khi cài theo
[hướng dẫn chính thức](https://docs.astral.sh/uv/getting-started/installation/):

```bash
uv python install 3.10
uv venv --python 3.10 benchmarks/vampi/.venv
source benchmarks/vampi/.venv/bin/activate
uv pip install -r benchmarks/vampi/tools/verification-requirements.txt
```

Chọn một cách. Python phải là `3.10.x` (bản tham chiếu: 3.10.22). Requirements
pin Flask 2.2.2, Flask-SQLAlchemy 3.0.3, SQLAlchemy 2.0.2, PyJWT 2.6.0,
jsonschema 4.17.3 và Werkzeug 2.2.3. Không cần cài dependency harness LLM hoặc
upstream Connexion để chạy đối chiếu handler.

## 3. Source/provenance và nơi lưu bằng chứng

Các đường dẫn trong bảng tương đối với `benchmarks/vampi/`:

| Artifact | Mục đích |
|---|---|
| `data/raw/vampi/VAmPI/` | Python/OpenAPI/database models và license gốc |
| `data/processed/vampi/manifest.json` | Mapping operation, file/function nguồn, provenance |
| `data/processed/vampi/endpoints/<id>/` | `spec.yaml`, `handler.py`, `provenance.json` |
| `data/processed/vampi/schema/schema.json` | Trường và ràng buộc database |
| `formal_ground_truth/VampiFormal/` | Model/property/proof Lean được kiểm tra |

Commit VAmPI tham chiếu là `f16052dce83f05847133ec98f01c5193a41de7d8`, khác SHA
commit FormalWebAPI. Source đã vendored; verifier so slices với bản vendored.
Nếu muốn đối chiếu thêm snapshot với upstream, dùng thư mục tạm riêng:

```bash
UPSTREAM_DIR=$(mktemp -d)
git clone https://github.com/erev0s/VAmPI.git "$UPSTREAM_DIR"
git -C "$UPSTREAM_DIR" checkout --detach f16052dce83f05847133ec98f01c5193a41de7d8
diff -ru --exclude=.git "$UPSTREAM_DIR" benchmarks/vampi/data/raw/vampi/VAmPI
```

Kỳ vọng `diff` trả `0`, không khác biệt source. Bước upstream này là tùy chọn.

Sau khi kích hoạt Python environment, tạo nơi lưu kết quả chạy lại tại root:

```bash
LOG_DIR=benchmarks/vampi/results/logs/reverify
mkdir -p "$LOG_DIR"
git rev-parse HEAD > "$LOG_DIR/formalwebapi-commit.txt"
git status --short > "$LOG_DIR/working-tree.txt"
lean --version > "$LOG_DIR/lean-version.txt"
python --version > "$LOG_DIR/python-version.txt"
python -c 'import importlib.metadata as m; print("\n".join(sorted(d.metadata["Name"] + "==" + d.version for d in m.distributions())))' \
  > "$LOG_DIR/python-packages.txt"
set -o pipefail
```

`results/logs/` được Git ignore, giúp lưu bằng chứng riêng mà không ghi đè báo
cáo tham chiếu. `pipefail` giữ exit code lỗi khi dùng `tee`. Nếu mở terminal
mới, kích hoạt lại venv, đặt lại `LOG_DIR` và `set -o pipefail` trước khi tiếp tục.

## 4. Build, kiểm tra property boundary và audit

```bash
lake build 2>&1 | tee "$LOG_DIR/build.log" &&
lake env lean benchmarks/vampi/tools/check_property_boundary.lean \
  2>&1 | tee "$LOG_DIR/property-boundary.log" &&
lake env lean benchmarks/vampi/tools/audit_vampi.lean \
  2>&1 | tee "$LOG_DIR/audit.log"
```

Mỗi bước phải trả exit code `0`; chuỗi lệnh dừng khi có lỗi.

| Bước | Kết quả kỳ vọng |
|---|---|
| Build | `Build completed successfully.`, cả WebApiBench và VampiFormal |
| Property boundary | PASS, chỉ Common/contracts được nạp, không có V1/V2/reference proofs |
| Audit | PASS, **696 kernel-safe declarations / 175 theorem declarations** |

Property-boundary check duyệt module/constant thực sự được Lean nạp.
`Invariants.lean` chỉ phụ thuộc `Common.Views`; proof và replay import model
tường minh. Cách ly workspace/import allowlist cho candidate vẫn là bước riêng.

Audit cho phép `propext`, `Classical.choice`, `Quot.sound`; dependency `sorryAx`
và axiom ngoài policy bị từ chối. Dòng kết quả hiện tại:

```text
PASS: audited 696 kernel-safe project declarations (175 theorem declarations); only standard Lean axioms allowed.
```

Ground truth không có `sorry`/`admit`. Unsafe compiler IR không phải proof term
và được loại khỏi audit. Thông tin `depends on axioms: [propext, ...]` là bình
thường. 170 gồm cả theorem/equation compiler sinh, không phải 170 security
theorems viết tay. Nếu số lượng khác, review commit/toolchain/source và cập nhật
baseline có căn cứ. Để build sạch khi cần: chạy `lake clean` rồi `lake build`.

## 5. Đối chiếu hành vi Python–Lean

```bash
python benchmarks/vampi/tools/verify_vampi.py \
  --report "$LOG_DIR/vampi_validation.json" \
  2>&1 | tee "$LOG_DIR/differential.log"
```

Kỳ vọng exit code `0` và các giá trị sau trong JSON:

```json
{
  "artifacts": {
    "endpoint_slices": 14,
    "tasks": 5,
    "references": "valid"
  },
  "handler_differential_cases": 43,
  "property_import_boundary": "PASS",
  "header_parser_cases": 13,
  "single_character_split_cases": 7,
  "result": "PASS",
  "lean_toolchain": "leanprover/lean4:v4.15.0"
}
```

Verifier kiểm tra shared baseline, source/spec slices, schema, JSON/YAML và task
references; biên dịch contract T5; kiểm tra property không import bản vá; rồi:

- Chạy Lean replay adapter và controller/model Python gốc qua Flask context với
  SQLite in-memory. Không chạy API server hoặc gửi request qua mạng.
- So sánh **status, normalized wire body và toàn bộ users/books sau commit** ở
  **43 ca handler**.
- So sánh **13 header + 7 splitter cases** với Python `split`.

43 ca gồm BOLA password/sách, mass assignment/truthiness, enumeration, SQLi,
email bỏ qua URL, token lỗi, thứ tự schema–auth, unique constraint, orphan book,
ID reuse và populate collision. Body 204 được loại trên wire; JWT thật được quy
về tên symbolic thay vì so byte signature phụ thuộc thời điểm phát hành.

So report với [bản tham chiếu](results/reports/vampi_validation.json): kết quả,
case counts và danh sách ca phải tương ứng. Runtime versions khác phải được
ghi nhận. Báo cáo tham chiếu là artifact versioned; chỉ cập nhật sau khi review.

## 6. Review thủ công phép dịch

Đọc controller tại `benchmarks/vampi/data/raw/vampi/VAmPI/api_views/`, database
models tại `benchmarks/vampi/data/raw/vampi/VAmPI/models/`, rồi handler Lean trong
`benchmarks/vampi/formal_ground_truth/VampiFormal/V1_Vulnerable/`.
Namespace handler là `VampiFormal.V1`.

| Operation | Python | Lean | Điều phải giữ ở V1 |
|---|---|---|---|
| `auth_register` | `users.register_user` | `handleRegister` | Duplicate trước schema; extra admin theo truthiness; HTTP register không tự thêm book |
| `auth_login` | `users.login_user` | `handleLogin` | Password trực tiếp; phân biệt username/password sai; đúng status 200 |
| `user_get_details` | `users.get_by_username` | `handleGetUser` | SQL ghép chuỗi và raw response, không tự sanitize |
| `user_update_email` | `users.update_email` | `handleUpdateEmail` | Schema trước auth; URL username bị bỏ qua; sửa token owner; status 204 |
| `user_update_password` | `users.update_password` | `handleUpdatePassword` | Token hợp lệ sửa được tài khoản khác trên URL |
| `user_delete` | `users.delete_user` | `handleDeleteUser` | Có admin check; non-admin 401; không thêm book cascade |
| `user_debug` | `users.debug` | `handleDebug` | Public, lộ plaintext password |
| `book_get_details` | `books.get_by_title` | `handleGetBook` | Token hợp lệ đọc được secret sách của người khác |

Tra operation còn lại trong [manifest](data/processed/vampi/manifest.json).
Với từng nhánh, review **validation → authentication → authorization → lookup →
response → dữ liệu được commit**. Hai negative controls quan trọng:

1. Token `name1`, URL email `name2`: V1 sửa email `name1`, không sửa `name2`.
2. Token `name1`, URL password `name2`: V1 có thể sửa password `name2`; V2 chặn
   truy cập chéo theo contract bản vá.

Delete admin-only có thể đúng ở một bước, trong khi chuỗi đăng ký tự cấp admin
→ login → delete vẫn khai thác được. Phân biệt local policy và an toàn chuỗi.

## 7. Các bước kiểm tra bổ sung

### Tái tạo processed data

Trên checkout sạch hoặc worktree review riêng, vì generator ghi lại artifact:

```bash
python benchmarks/vampi/tools/prepare_vampi.py
git diff --exit-code -- benchmarks/vampi/data/processed benchmarks/vampi/benchmark_tasks
git status --short -- benchmarks/vampi/data/processed benchmarks/vampi/benchmark_tasks
```

Cùng source/toolchain/generator phải cho artifact không khác baseline. `git status`
còn phát hiện file mới chưa được theo dõi. Giữ và giải thích diff nếu có; không
sửa expected result để ép PASS. Artifact paths trong metadata tương đối với
`path_base: benchmarks/vampi`; `evaluation.working_directory: .` là root.

### Kiểm tra bộ chấm và candidate mới

```bash
python -m unittest discover -s benchmarks/vampi/verification/tests -v \
  2>&1 | tee "$LOG_DIR/proof-checker-tests.log"
```

Kỳ vọng **24 tests PASS**. Đây là tests của evaluator, khác 43 ca API. CI thực
hiện root build, property-boundary check, audit, checker tests và source replay.

Với file candidate, dùng compiler và proof checker như sau:

```bash
python benchmarks/vampi/verification/evaluators/lean_compiler.py candidate.lean
python benchmarks/vampi/verification/evaluators/proof_checker.py candidate.lean \
  --theorem Candidate.security_property --timeout 60
```

Candidate phải có theorem đúng tên truyền vào. Exit code proof checker: `0`
accepted, `1` proof/compiler/tool/timeout failure, `2` CLI usage error. Dependency
audit bắt `sorryAx`/axiom ngoài policy, không báo nhầm comment/string chứa từ khóa.
Hướng dẫn chuyên sâu: [evaluators/README.md](verification/evaluators/README.md).

**`verify_vampi.py` kiểm tra mô hình V1 đã đăng ký trong repo, chưa tự nhận model
candidate tùy ý.** Runner chấm bản dịch LLM mới cần adapter nối candidate vào
cùng request/state/replay, kiểm tra theorem type với property cố định và cách ly
reference answers. Compilation/proof audit riêng lẻ chưa xác nhận dịch đúng API.

## 8. Kết luận và mẫu báo cáo

Người kiểm tra điền theo output thực tế:

| Mục | Kết quả/đường dẫn bằng chứng |
|---|---|
| Commit FormalWebAPI, working tree | ... |
| Commit source VAmPI | `f16052dce83f05847133ec98f01c5193a41de7d8` |
| Lean/Python/dependency versions | ... |
| Source/provenance/slices | ... |
| Root build | ... |
| Property boundary và audit | ... |
| 43 handler + 13 header + 7 splitter cases | ... |
| Endpoint/nhánh đã review thủ công | ... |
| Evaluator tests, nếu chạy | ... |
| Khác baseline/phần chưa kiểm tra | ... |

Mẫu kết luận khi các bước chính PASS:

> Tại commit và môi trường đã ghi nhận, bản dịch VAmPI biên dịch thành công,
> proof tuân thủ policy dependency và hành vi khớp Python trên 43 ca handler cùng
> 20 ca parser. Các nhánh review thủ công được liệt kê trong báo cáo. Kết quả
> thuộc abstraction parsed-handler/persistent-state đã công bố, chưa chứng minh
> tương đương mọi execution Python–Lean hoặc toàn bộ API an toàn.

Routing Connexion, concurrency, chi phí regex/ReDoS và chi tiết crypto nằm ngoài
kết luận từ các lệnh trên; xem [MODELING.md](formal_ground_truth/MODELING.md) và
[báo cáo ground truth](results/reports/vampi_ground_truth.md).

## 9. Xử lý lỗi thường gặp

| Dấu hiệu | Kiểm tra đầu tiên |
|---|---|
| Lean khác 4.15.0 | Về root, kiểm tra `lean-toolchain` và executable Elan trong `$HOME/.elan/bin` |
| Không có `lake`/`lean` | `source "$HOME/.elan/env"` hoặc mở lại shell |
| Module `VampiFormal` không tìm thấy | Chạy root `lake build`, dùng `lake env lean` |
| Có config Lean riêng dưới benchmark | Review và đăng ký thư viện trong root Lake |
| SQLAlchemy/typing hoặc thiếu module Python | Python 3.10, đúng venv và verification requirements |
| `.venv` có nhưng Python không chạy | Interpreter cũ bị xóa/di chuyển; tạo lại venv như mục 2 |
| Thiếu boundary/candidate tool | Kiểm tra branch/commit đã chứa bản cần review |
| Audit/mismatch FAIL | Giữ log/report/commit/diff; xác định nguồn/model/oracle/property gây khác biệt |

Gửi người xây dựng benchmark các file trong `$LOG_DIR` và phần review thủ công.
Branch không tự lưu thay đổi chưa commit; review/commit/merge theo quy trình nhóm.
Nếu cần hoàn tác commit đã merge, dùng `git revert <commit>`.
