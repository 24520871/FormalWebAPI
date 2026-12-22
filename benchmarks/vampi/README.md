# VAmPI → Lean 4 benchmark

Benchmark mô hình hóa 14 operation VAmPI, cung cấp thuộc tính bảo mật, chứng minh,
phản ví dụ và bản vá có chủ đích. Dùng **Lean 4.15.0 từ workspace chung tại root**
và **Python 3.10** cho đối chiếu với controller Python gốc.

**Bắt đầu tại [VERIFICATION.md](VERIFICATION.md)** để cài môi trường và chạy toàn
bộ kiểm chứng: root build, audit **696 khai báo / 175 theorem declarations**,
**43/43 ca handler**, **13 ca header** và **7 ca splitter** Python–Lean.
Hướng dẫn cũng có review source–model, lưu log độc lập và mẫu báo cáo bằng chứng.

## Cấu trúc

```text
# lean-toolchain, lakefile.lean, lake-manifest.json dùng chung tại ../../
formal_ground_truth/
  MODELING.md                   phạm vi, giả định và ranh giới ngữ nghĩa
  VampiFormal.lean               module gốc import toàn bộ thư viện
  VampiFormal/
    Common/                     request, response, JWT, role, state, response views
    V1_Vulnerable/               mô hình giữ hành vi/lỗ hổng của nguồn
    V2_Patched/                  bản vá do benchmark thiết kế
    Properties/                 invariants, proof, fixtures và phản ví dụ
    Validation.lean             adapter đối chiếu thực thi
data/raw/vampi/                  nguồn vendored + license, không phải submodule
data/processed/vampi/            schema, 14 source/spec slices, provenance, delta V2
benchmark_tasks/                 5 task seed T1–T5
tools/                          extraction, audit và đối chiếu Python–Lean
results/reports/                 báo cáo tham chiếu và báo cáo chạy lại
harness/                        khung prompts, runners, evaluators và metrics
requirements.txt                dependency cho harness LLM (tách khỏi verification)
```

## Task T1–T5

| Task | Mục tiêu |
|---|---|
| T1 | OpenAPI + Python → mô hình Lean trung thực, giữ cả lỗi nguồn |
| T2 | Yêu cầu tự nhiên → thuộc tính bảo mật |
| T3 | Chứng minh thuộc tính cho sẵn |
| T4 | Phản ví dụ cho thuộc tính sai, bản vá và chứng minh |
| T5 | Cập nhật contract/spec khi API tiến hóa rồi chứng minh lại |

V1 email sửa tài khoản theo token subject và bỏ qua username trên URL; BOLA
thay đổi chéo tài khoản nằm ở password update và đọc secret sách. Delete đã có
kiểm tra admin; mass assignment khi đăng ký tạo chuỗi leo thang đặc quyền.
V2 là bản vá cho các policy được chỉ định, không phải upstream release VAmPI.

Trường `ground_truth` trong metadata dành cho evaluator. Khi sinh đề cho LLM,
chỉ cung cấp input/yêu cầu của task. Runner LLM end-to-end nằm ở `harness/` tại
root; `verification/` chỉ chứa evaluator/proof checker độc lập.

Compiler/proof evaluator dùng workspace chung. Proof checker đã có Lean frontend,
dependency audit và exit code phù hợp evaluator; xem
[hướng dẫn evaluator](verification/evaluators/README.md). Bộ 24 integration tests
được CI chạy để kiểm tra proof hợp lệ, trường hợp chưa hoàn chỉnh và axiom ngoài policy.

Các artifact path trong metadata tương đối với `path_base: benchmarks/vampi`;
lệnh compile chạy tại root theo `evaluation.working_directory`. Xem
[baseline chung](../../docs/BASELINE.md) trước khi thêm API hoặc đổi dependency Lean.

`Properties/Invariants.lean` chỉ import `Common.Views`, không nạp mô hình V1/V2
hoặc proof tham chiếu. `tools/check_property_boundary.lean` kiểm tra dependency
bắc cầu này trong Lean; CI và verifier đều chạy kiểm tra đó.

## Tài liệu và bằng chứng

- [Verification Guide — xác minh phép dịch và tái lập kết quả](VERIFICATION.md)
- [Hợp đồng mô hình hóa](formal_ground_truth/MODELING.md)
- [Báo cáo ground truth](results/reports/vampi_ground_truth.md)
- [Kết quả 43 ca và phiên bản runtime](results/reports/vampi_validation.json)

Nguồn VAmPI: commit `f16052dce83f05847133ec98f01c5193a41de7d8`, với license gốc
trong [data/raw/vampi/VAmPI/LICENSE](data/raw/vampi/VAmPI/LICENSE). Dữ liệu nguồn
đã có sẵn trong checkout; không cần clone thêm VAmPI hoặc chạy API server.
