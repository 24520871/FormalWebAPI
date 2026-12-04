# Áp dụng phương pháp Web API → Lean cho LLM

Phương pháp trong [hình gốc](documentation-assets/media/image1.png) gồm dịch
theo dependency (Stage 1), trích xuất contract của endpoint (2-1), tổng hợp
property của state/table (2-2), và chứng minh–kiểm tra–sửa hoặc tìm phản ví dụ
(3). Không cần thực hiện cả bốn bước cho mọi task.

## Lựa chọn triển khai trong repo

Dùng [skill độc lập](../skills/webapi-lean-method/SKILL.md) qua interface static
đã có, kết hợp native tool loop và Lean/Lake. Harness tiếp tục phụ trách
endpoint, session, budget và log; skill phụ trách phương pháp. Nhờ vậy có thể
version/hash phương pháp và dùng lại với agent khác mà không sửa runtime.

Đây vẫn là đưa instruction vào context của model. Lợi ích hiện tại là tách
phương pháp khỏi runner, hướng dẫn đúng stage, và gắn việc sửa code với kết quả
thực thi. Chưa có kết quả thực nghiệm cho thấy skill này tăng solve rate hoặc
giảm token. Skill không cưỡng chế được việc model tuân thủ; các gate bắt buộc
cần controller/evaluator độc lập.

| Cách | Khi phù hợp | Giới hạn / quyết định hiện tại |
|---|---|---|
| Viết cứng toàn bộ phương pháp vào system prompt của harness | Một prototype duy nhất | Khó tách điều kiện thí nghiệm và bảo trì |
| Skill theo stage + Lean tool loop | T1–T5 hiện có, thay model/host/harness | Đã cung cấp; dùng interface static hiện có |
| Controller theo stage, có artifact và gate do máy kiểm | Sinh dataset nhiều module; cần cưỡng chế thứ tự và điều kiện chuyển bước | Hướng nâng cấp khi mở rộng; cần hợp đồng riêng cho từng stage, không giả lập bằng prompt |
| Proof-state interface và retrieval lemma | Proof dài, thư viện lớn, compiler logs không đủ để chọn bước tiếp theo | Chỉ thêm khi đo được nhu cầu; phải kiểm tra tương thích Lean 4.15.0 và budget |
| Fine-tuning | Có đủ trajectory đã kiểm tra và tập đánh giá tách biệt | Chưa ưu tiên vì chi phí và nguy cơ contamination |

LeanDojo là ví dụ về môi trường cho prover quan sát proof state, thực hiện tactic
và nhận phản hồi, kết hợp retrieval lemma. Đây là cơ sở để cân nhắc hướng
proof-state/retrieval, không phải bằng chứng hiệu quả cho repo hiện tại:
[LeanDojo](https://leandojo.org/leandojo.html).

## Chạy ngay với interface hiện có

Từ repository root, dùng Python environment đã cài `harness/requirements.txt`:

```bash
python -m harness run \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --skill-mode static \
  --skill skills/webapi-lean-method/SKILL.md \
  --dry-run
```

Bỏ `--dry-run` và thêm `--config harness/config.yaml` để chạy model sau khi
cấu hình endpoint/key và cài Lean/Lake. Skill tự chọn phạm vi theo public task:

| Task | Stage cần làm |
|---|---|
| T1 | Dependency closure → model handler → compile và đối chiếu hành vi |
| T2 | Requirement → property endpoint/state; giữ model hiện có |
| T3 | Giữ model/property → helper lemma → proof → kiểm tra statement và axioms |
| T4 | Phản ví dụ V1 → patch được yêu cầu → proof và authorized success |
| T5 | Contract delta → proof mới và property giữ lại; chỉ dịch code nếu task yêu cầu |

Skill được giữ self-contained vì static provider hiện chỉ snapshot/inject nội
dung file, chưa export scripts hoặc references của skill vào workspace. Nó yêu
cầu agent kiểm tra trực tiếp `Candidate.lean` và lưu `method-evidence.json`
cùng compiler logs trong workspace. Harness hiện không parse hay xác thực file
evidence này; `completed` và báo cáo của agent chưa phải `solved`.

## Chuyển hình thành workflow có gate

Khi cần điều phối cứng bên ngoài agent, mỗi bước nên nhận/trả artifact có tên
và có tiêu chí chuyển bước cụ thể:

| Stage | Input → artifact | Gate cần được controller kiểm tra |
|---|---|---|
| 1 | Raw source + schema → dependency map, Lean model, abstraction notes | Compile; kiểm thử đối chiếu source/model khi thực thi được |
| 2-1 | API docs + yêu cầu → requirement mapping, endpoint contracts | Compile; coverage từng điều khoản; positive/negative cases; review ngữ nghĩa |
| 2-2 | Contract liên quan → state invariants và preservation obligations | Premises đúng, có initial-state/preservation obligations nếu tuyên bố invariant |
| 3 | Fixed model + fixed property → proof hoặc checked refutation | Statement đúng; kernel/dependency audit; input hashes giữ nguyên |

Gate compiler tự động hóa được, còn coverage và đúng nghĩa đặc tả không thể
suy ra chỉ từ `lake build`. Controller cần phân biệt checks máy với review của
con người/LLM và không dùng review của LLM làm proof. Chỉ chuyển lemma đã kiểm
tra sang context chứng minh tiếp theo, kèm statement và assumptions. Trong
benchmark, không tự thêm lời giải của task test vào corpus chung.

Pipeline sinh dataset hiện có yêu cầu session spec, session implementation và
spec checker cách ly. Không chia sẻ dependency notes hay diagnostics của Impl
sang session spec/checker nếu làm lộ phần bị cấm. Skill này không được nối vào
`pipeline/scripts/convert.py` như một prompt chung: pipeline tạo dataset và
harness giải benchmark có hợp đồng đầu ra khác nhau.

## Đọc đúng kết quả Stage 3

Không chứng minh được `P` → **unresolved**. Chứng minh được `¬P`, hoặc một
witness vi phạm `P`, → tính chất sai trong **mô hình**. Muốn kết luận bug của API
cần xác nhận đặc tả và bản dịch, rồi đối chiếu witness với source khi có thể.
Không thay goal bằng phủ định rồi tính là giải được task chứng minh goal gốc.

Lean có thể chấp nhận file chứa `sorry` kèm cảnh báo. Vì vậy exit code zero
chưa đủ; cần kiểm tra statement và dependency axioms. `#print axioms` cung cấp
diagnostic về dependency bắc cầu:
[Lean reference: Axioms](https://lean-lang.org/doc/reference/latest/Axioms/).
Repo có [proof auditor](../benchmarks/vampi/verification/evaluators/README.md) chặt
hơn compiler đơn thuần, nhưng nó chưa kiểm tra statement đúng yêu cầu task và
chưa được nối vào vòng repair của harness. Không coi việc gọi auditor là đã
hoàn tất evaluator ngữ nghĩa hoặc isolation.

## Đánh giá phương pháp

Chạy cùng model, task, budget và số attempts cho `none` và `static` với skill
này; snapshot/hash instruction đã được harness hỗ trợ. Giữ model, artifact và
prompt của từng trajectory riêng. Đo compile success, proof đúng statement sau
audit, counterexample được kiểm tra, token/cost và thời gian khi có dữ liệu.
Không chỉ so số lượt runtime `completed`.

Skill này chứa chính phương pháp đang nghiên cứu. Nếu muốn mọi điều kiện đều
được hướng dẫn phương pháp, phải áp dụng cùng phương pháp cho tất cả và ghi rõ
khác biệt corpus bổ sung; nếu chỉ bật ở `static`, đó là thí nghiệm về tác dụng
của skill phương pháp. Không âm thầm đưa nó vào điều kiện `none`.
