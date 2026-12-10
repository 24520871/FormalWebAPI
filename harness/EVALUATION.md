# Chấm độc lập VAmPI T1–T5

`python -m harness verify` tích hợp các gate bên dưới vào ReAct: mỗi lần agent
gọi native tool `submit`, controller chạy toàn bộ lệnh Lean qua executor `sbx`, trả diagnostics
vào cùng SDK session nếu bị từ chối. Agent và evaluator luôn dùng hai sandbox riêng,
tạo mới cho từng attempt rồi hủy sau khi thu artifacts. Lệnh standalone `python -m harness.evaluate` bên
dưới vẫn thực thi Lean cục bộ; không dùng lệnh đó trên host cho candidate từ
agent nếu cần giữ mọi thực thi trong sandbox.

Runner SDK (`run`, `rq1`) và ReAct (`agent`) tạo candidate; **bộ chấm là process
riêng**, không hỏi model và không dùng câu trả lời của agent làm điểm. Chỉ chấm
task VAmPI seed của repo, không chấm một API live. Lean được pin theo
`lean-toolchain` tại repo: **leanprover/lean4:v4.15.0** kể cả khi chạy trong
thư mục tạm; không dùng Lean mặc định của máy.

## Cách chạy

Chạy agent theo [REACT_GUIDE.md](REACT_GUIDE.md) rồi lấy đường dẫn run được in
ra. Bài nộp là file **`workspace/Candidate.lean`**. Với T4/T5 còn cần các file
khác trong bảng dưới đây. Sau khi agent dừng:

```bash
python -m harness.evaluate --run results/raw_outputs/react/run-<id> --timeout 60
```

Thay `run-<id>` bằng tên thư mục run thật trước khi gõ lệnh (không nhập
dấu `<`/`>` trong shell).
`--timeout` tính bằng giây **cho từng lệnh** (build, compile, audit, test), không
phải deadline tổng. Lệnh chấm có thể chạy lại; mỗi lần dùng một workspace sạch
trong `independent-evaluation/check-*/`. Kết quả máy ở
`independent-evaluation.json`; log từng gate trong `check-*/`.
`summary.json` của agent vẫn ghi `solved: null`: **không dùng nó làm điểm**.

| Task | File candidate và các gate máy | Điểm máy cuối |
|---|---|---|
| T1 | `Candidate.lean`: định nghĩa V1 email update đúng type; build, kiểm axiom/sorry; so 5 ca status, subject-vs-URL, state isolation, schema-before-auth với fixture evaluator | `needs_review` |
| T2 | `Candidate.lean`: 3 property đúng type; build, kiểm axiom/sorry. **Chưa tự xác nhận property có đúng nghĩa**: `True` giả vẫn có thể qua | `needs_review` |
| T3 | `Candidate.lean`: kernel/dependency audit, đúng theorem **và** statement `PasswordOwnerOnly V2.handleUpdatePassword` | `verified` nếu qua |
| T4 | `Candidate.lean`: patch `Patch.handleUpdatePassword`, hai proof, kiểm 403+no write với BOLA, authorized 204+write, 401; `Counterexample.json` cho ca V1 name1→name2 | `needs_review` |
| T5 | `Candidate.lean`: property mới, proof tương đương contract URL ownership, proof V2 và original isolation; `UpdatedOpenAPI.yaml`: giữ operation cũ, bổ sung 403 | `needs_review` |

T4 yêu cầu `Counterexample.json` với ví dụ fixture hiện tại:

```json
{"caller":"name1","target":"name2","password":"stolen","observed_status":204,"observed_target_password":"stolen"}
```

T5 có bản sao input công khai importable tại
`formal_ground_truth/VampiFormal/Evolution/EmailV1Contract.lean` trong workspace.
Chỉ là **contract V1 công khai**, không phải proof hoặc property V2 tham chiếu.
Agent không nhận `Fixtures.lean`, `Proofs.lean`, hay câu trả lời từ evaluator.
Tên declaration/output của T4/T5 được nêu trong task-specific prompt ở
`harness/evaluate.py` (`TASK_GUIDANCE`).

## Ý nghĩa kết quả và review

- `verified`, `solved: true`: **chỉ T3**; audit proof chính xác trên input cố
  định. Không tuyên bố property đúng với toàn bộ Python API ngoài abstraction.
- `needs_review`, `solved: null`: tất cả gate máy đã qua nhưng còn nghĩa
  spec, coverage, khả năng giữ hành vi và nguồn sự thật cần **người xác nhận**.
- `rejected`, `solved: false`: thiếu output, sửa input, compile/audit/test
  thất bại hoặc delta không hợp lệ. Xem `checks[].detail` và log.
- `infrastructure_error`, `solved: null`: fixed input build/tool không hoạt
  động. Không đánh đồng lỗi hạ tầng với model sai.

Sau khi xem source/spec, candidate, output so sánh và quyết định bằng tay,
người review có thể ghi quyết định (chỉ sau `needs_review`):

```bash
python -m harness.evaluate --run results/raw_outputs/react/run-<id> \
  --reviewer "Tên người review" \
  --decision accept \
  --notes "Lý do và các ca đã đối chiếu với source/OpenAPI"
```

`--decision reject` nếu không đạt. Báo cáo người review lưu riêng ở
`independent-review.json`, **không thay đổi kết quả máy**. Trước khi lưu,
evaluator đối chiếu hash candidate, output bổ sung và public input để
không ghi review trên artifact đã thay đổi. Reviewer cần ghi rõ giới hạn
của các ca hữu hạn và lý do chọn nhãn.

## Giới hạn bảo mật và giá trị chứng cứ

Mỗi lần chấm export input sạch và so hash input của agent; không dùng reference
proof trong evaluator. Lệnh standalone `harness.evaluate` vẫn compile trên
host; dùng `harness verify` để chạy agent và evaluator trong hai sandbox sạch,
offline, có input/toolchain read-only và giới hạn tài nguyên. Candidate Lean
có thể chạy macro/`#eval`: cô lập OS bảo vệ host nhưng không chứng nhận frontend
và receipt protocol chống mọi metaprogramming gian lận. T1/T4 kiểm thử hữu hạn,
không chứng minh tương đương mọi execution. T2 bắt buộc review điều khoản
OpenAPI/test chức năng, không lấy compile hoặc similarity giả làm điểm.

## Test

```bash
python -m unittest harness.tests.test_evaluate harness.tests.test_rq1 -v
```

Test chạy Lean 4.15 trong workspace tạm; dùng reference fragments **chỉ
để kiểm thử chính evaluator**, không cấp chúng cho agent hoặc các run thật.
