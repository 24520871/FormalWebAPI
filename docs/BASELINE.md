# Baseline chung cho các Web API

## Môi trường Lean

- **Compiler:** `leanprover/lean4:v4.15.0`, khóa tại `lean-toolchain` ở root.
- **Workspace:** một `lakefile.lean` và một `lake-manifest.json` ở root.
- **Dependency:** core/Std/Lean đi cùng toolchain; hiện không có package Lean ngoài.
- **Thư viện:** `WebApiBench` và `VampiFormal` cùng là default target. Namespace
  riêng giúp tổ chức mô hình; chúng không tạo môi trường compiler khác nhau.
- **Lệnh:** chạy `lake build` và `lake env lean ...` tại root `FormalWebAPI`.

Baseline compiler/dependency áp dụng cho tất cả API trong cùng đợt đánh giá.
Nếu cần Mathlib hoặc nâng Lean, phải cập nhật baseline chung, build/audit lại
mọi ground truth và ghi phiên bản mới vào metadata/báo cáo. Không thêm toolchain
hoặc Lake project độc lập vào `benchmarks/<api_id>/`.

## Tổ chức theo API

Mỗi API giữ source, dữ liệu processed, metadata, mô hình, công cụ và báo cáo trong
`benchmarks/<api_id>/`. Model/domain types riêng vẫn phải phản ánh nguồn thật;
không ép mọi API dùng cùng User, JWT hay chính sách phân quyền. Chỉ dùng chung
abstraction khi semantics thực sự giống nhau.

VAmPI hiện giữ module `VampiFormal` dưới
`benchmarks/vampi/formal_ground_truth/`; Lake đăng ký `srcDir` này ở root.
`benchmarks/wfd/lean/WebApiBench/Common/` là thư viện dùng chung cho các API WFD. Hai namespace cùng dùng một
compiler/lockfile, không cần đổi tên declaration hay sửa provenance nguồn để
đạt tính công bằng của môi trường Lean.

Dependency chạy API nguồn có thể khác nhau: mỗi API khóa runtime/thư viện nguồn
riêng. Ví dụ VAmPI dùng Python 3.10 và stack Flask/SQLAlchemy được pin; Spring API
có thể dùng JVM. Đây là phần tái lập nguồn, tách khỏi baseline chứng minh Lean.

## Thêm benchmark

1. Tạo `benchmarks/<api_id>/` với README, source/license/provenance, task metadata,
   ground truth, verification tools và báo cáo.
2. Đăng ký `lean_lib` và `srcDir` tại root `lakefile.lean`, đánh dấu default target
   để CI/root build kiểm tra toàn bộ mô hình, property và proof.
3. Dùng `lake env lean` từ root cho compiler evaluator và verification scripts.
4. Metadata đọc toolchain từ root; xác định rõ artifact path base và working dir.
5. Thêm audit/đối chiếu vào CI cùng policy dependency; giữ positive cases để
   tránh bản vá từ chối mọi request. Candidate proof/exercise có thể khác trạng
   thái hoàn thiện, còn audit ground truth phải được chỉ định rõ phạm vi.

## Quy ước metadata VAmPI

- `path_base: "benchmarks/vampi"`: đường dẫn input/ground truth/provenance được
  giải tương đối từ thư mục này.
- `evaluation.working_directory: "."`: lệnh `lake build` chạy tại workspace root.
- `lean_toolchain` được generator đọc từ root, không hardcode baseline cũ.
- Verifier kiểm tra toolchain metadata, lockfile core-only và không có config
  Lean riêng trong các thư mục benchmark trực tiếp.

## Ranh giới property và mô hình VAmPI

`Properties/Invariants.lean` chỉ import `Common.Views` và các common dependency
bắc cầu. Response projections (`userSummary`, `bookDetail`) được định nghĩa ở
`Common`, không chứa handler hoặc logic vá. Model V1 giữ tên cũ qua alias tương
đương; `Properties/Proofs.lean` import V1/V2 tường minh ở phía ground truth.

`tools/check_property_boundary.lean` kiểm tra module/constant thực sự được nạp,
từ chối V1/V2, fixtures và reference proofs trong property input. CI và verifier
chạy kiểm tra này. Audit hiện tại là **696 declarations / 175 theorem declarations**.

Đây là tách dependency của property (bước A1). Để đánh giá LLM chính thức, cần
cách ly candidate workspace/allowlist imports riêng: module gốc `VampiFormal`
vẫn tổng hợp toàn bộ ground truth cho evaluator.

## Candidate proof checker

`benchmarks/vampi/verification/evaluators/proof_checker.py` của VAmPI chạy một Lean frontend riêng để
elaborate source và audit các declaration/dependency mới. Checker không dựa vào
regex tìm `sorry`; `sorryAx` và axiom ngoài policy bị từ chối, kể cả qua helper
hoặc import. CLI trả `0` khi PASS, `1` khi proof/tool thất bại, `2` khi sai usage.
24 integration tests gọi Lean thực tế và được CI chạy. Xem
[hướng dẫn evaluator](../benchmarks/vampi/verification/evaluators/README.md).

Việc so sánh theorem type với property cố định, hạn chế import/reference answers
và sandbox candidate là trách nhiệm của task runner, tách khỏi dependency audit.

## Migration VAmPI
Sau migration: root build, audit, **43 ca handler**, **13 ca header** và **7 ca
splitter** đều PASS. Parser được đối chiếu với Python `split` thực tế; mô hình
không thêm giả định xác thực hoặc dùng `native_decide` để vượt qua lỗi port.

Chi tiết phạm vi và cách tái lập:
[VAmPI VERIFICATION.md](../benchmarks/vampi/VERIFICATION.md).
