# Candidate compiler và proof checker

Chạy từ root `FormalWebAPI`, sau `lake build`, dùng chung Lean 4.15.0.
Python evaluator chỉ dùng standard library, không cần API key/dependency LLM.

## Sử dụng

Compilation đơn thuần:

```bash
python benchmarks/vampi/verification/evaluators/lean_compiler.py candidate.lean
```

Kiểm tra proof và dependency, với tên theorem do candidate khai báo:

```bash
python benchmarks/vampi/verification/evaluators/proof_checker.py candidate.lean \
  --theorem Candidate.identity --timeout 60
```

Ví dụ `candidate.lean`:

```lean
namespace Candidate
-- Các từ sorry/admit trong comment không phải lỗi của proof.
theorem identity (P : Prop) (h : P) : P := h
end Candidate
```

`--theorem` là tên đầy đủ, có thể lặp. Target không được chỉ là theorem đã import.
Nếu không truyền target, file vẫn phải có ít nhất một theorem hoặc proof example.

| Exit code | Ý nghĩa |
|---|---|
| `0` | Lean elaboration/kernel checking và dependency audit đều PASS |
| `1` | Proof bị từ chối, file thiếu, lỗi tool/compiler hoặc timeout |
| `2` | CLI sai cú pháp/thiếu argument hoặc timeout không hữu hạn/dương |

API `verify_proof_file(Path(...), theorems=(...), timeout=60)` trả `bool`; CLI
chuyển kết quả thành exit code, không bỏ qua `False` như checker cũ.

## Cơ chế

`proof_checker.py` chạy frontend tin cậy `CandidateAudit.lean` qua root
`lake env lean --run`; không ghép audit text vào cuối source candidate.

1. Parse imports, nạp với trust level 0 và chụp environment ban đầu.
2. Parse/elaborate toàn bộ commands. Lỗi Lean, `#exit` sớm và tùy chọn
   `debug.skipKernelTC` làm check thất bại.
3. Typed proposition `example` được chuyển AST thành theorem tên nội bộ để giữ
   proof term cho audit. Không dùng regex sửa source và không đổi file.
4. Kiểm tra declaration mới ở mọi namespace, bao gồm private; axiom mới bị từ
   chối dù không dùng. Compiler-generated unsafe implementations không phải
   proof terms; các safe declarations và dependency của chúng được audit.
5. Dependency bắc cầu trong proof/type/helper chỉ được dùng `propext`,
   `Classical.choice`, `Quot.sound`. `sorry`, `admit`, `sorryAx` trực tiếp hoặc
   qua helper/import đều bị từ chối; native-reduction axioms cũng ngoài policy.
6. Yêu cầu receipt hoàn tất đúng invocation cùng exit code thành công. Timeout
   trên POSIX dừng process group của lượt kiểm tra.

Comments, nested comments và strings chứa `sorry` không bị báo nhầm. File rỗng,
import-only hoặc definition-only không được coi là submission chứng minh.
Số proof declarations gồm các lemma do Lean sinh trong lượt elaboration, không
phải số theorem viết tay của candidate.

## Phạm vi

Checker xác nhận completeness/dependencies, **không** xác nhận statement đúng yêu
cầu task. Tên theorem đúng chưa đủ: evaluator task phải so sánh type với property
cố định và ngăn sửa model/property hoặc thêm giả thiết vào statement.

Đây không phải OS sandbox hoặc import allowlist. Lean có metaprogramming/IO;
runner cần cách ly candidate workspace, dependency và resource/container trước
khi chạy output không tin cậy. Bước A1 chỉ loại dependency V2 khỏi property input;
không cung cấp reference proofs cho môi trường chấm candidate.

## Regression tests

```bash
python -m unittest discover -s benchmarks/vampi/verification/tests -v
```

24 integration tests thực sự chạy CLI và Lean: proof hợp lệ/anonymous/namespace,
comment/string, sorry/admit/sorryAx, private/unused axiom, opaque/helper, axiom
qua module `.olean` được compile riêng, classical reasoning, native reduction,
target thiếu/đã import, input không có proof, compile error, kernel-bypass option,
early exit, timeout, file thiếu và CLI errors. CI chạy bộ test này.
