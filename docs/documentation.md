# Chương 1. Mở đầu

## 1.1 Bối cảnh và động lực

- Web API là xương sống của hầu hết ứng dụng hiện nay. Lỗi về xác thực, phân quyền hay xử lý state gây hậu quả nghiêm trọng.

- Kiểm thử và fuzzing chỉ tìm được lỗi, không chứng minh được là không có lỗi.

- Kiểm chứng hình thức (Lean) cho bảo đảm bằng máy, nhưng rất tốn công.

- LLM đã chứng minh định lý Lean rất tốt, hứa hẹn tự động hóa việc kiểm chứng. Tuy vậy, khi bài toán phụ thuộc nhiều định nghĩa riêng, hiệu năng giảm mạnh: ngay cả khi được cho đúng ngữ cảnh, model tốt nhất cũng chỉ đạt 41% ([VeriSoftBench: Repository-Scale Formal Verification Benchmarks for Lean](https://arxiv.org/pdf/2602.18307)).

- Agent hiện nay chưa tích lũy và chuyển giao kỹ năng có hệ thống, nên thường phải “phát minh lại bánh xe”. SkillNet là hạ tầng mở giải quyết vấn đề này: hơn 200.000 skill được tổ chức trong một ontology có cấu trúc, và giúp tăng reward trung bình 40%, giảm 30% số bước thực thi trên ALFWorld, WebShop và ScienceWorld. ([SkillNet: Create, Evaluate, and Connect AI Skills](https://arxiv.org/pdf/2603.04448); [bản giới thiệu trên HyperAI](https://hyper.ai/en/papers/2603.04448)).

- Chứng minh cho Web API có nhiều mẫu lặp lại giữa các endpoint (phân quyền, chuyển trạng thái, CRUD), và API thay đổi theo phiên bản. Vì vậy Web API phù hợp để ứng dụng skill.

## 1.2 Mục tiêu đề tài

- Xây dựng benchmark kiểm chứng hình thức Web API bằng Lean.

- Đánh giá các agent ở ba điều kiện: không skill, static skill repo, và SkillNet.

- Đánh giá khả năng chuyển giao skill giữa các phiên bản API.

# Chương 2. Research gap

## 2. Research gap

- Benchmark hiện có hoặc là toán (MiniF2F, ProofNet, PutnamBench), hoặc là chương trình nhỏ (Verina, MiniCodeProps, CLEVER).

- VeriSoftBench có quy mô repo nhưng không có nhóm Web API. Chưa có benchmark nào cho kiểm chứng hình thức Web API.

- SkillNet mới được đánh giá trên các tác vụ agent, chưa từng được thử cho kiểm chứng hình thức.

- Chưa rõ skill có chuyển giao được khi API đổi phiên bản hay không.

# Chương 3. Thiết kế benchmark

## 3.1 Các loại task

- T1: formalize OpenAPI/code thành mô hình Lean

- T2: viết thuộc tính bảo mật từ yêu cầu bằng ngôn ngữ tự nhiên

- T3: chứng minh thuộc tính cho sẵn

- T4: thuộc tính sai, sinh patch

- T5: API đổi phiên bản, sửa spec và chứng minh lại

## 3.2 Dữ liệu: cần tìm web API phù hợp

- crAPI, VAmPI, API tự viết (ví dụ: [GitHub - erev0s/VAmPI: Vulnerable REST API with OWASP top 10 vulnerabilities for security testing · GitHub](https://github.com/erev0s/VAmPI);
  [GitHub - WebFuzzing/Dataset: Web Fuzzing Dataset (WFD): a set of web/enterprise applications for experimentation in automated system testing · GitHub](https://github.com/WebFuzzing/Dataset)
  [GitHub - OWASP/www-project-api-security-testing-framework: OWASP Foundation web repository · GitHub](https://github.com/OWASP/www-project-api-security-testing-framework) )

- Lỗi cài theo OWASP API Top 10

- Có cả bài đúng và bài sai

- Nhiều phiên bản cho mỗi API

## 3.3 Ground truth: LLMs sinh spec, user kiểm tra lại.

## 3.4 Bộ chấm tự động

- Lean biên dịch được

- Không có sorry/axiom lạ

- Spec tương đương spec tham chiếu (chứng minh tương đương hoặc mutation)

## 3.5 Chống contamination: API tự viết mới, tập held-out ẩn

## 3.6 Tái lập: Docker, cố định phiên bản Lean, cố định prompt, chạy nhiều lần, pass@k

# Chương 4. Tính năng phụ: chống rò rỉ và chống reward hacking

## Ngăn chặn gian lận chứng minh (Soundness Verifier)

Phát triển kịch bản kiểm tra cấu trúc AST trong Lean nhằm thẩm định file đầu ra:

- Nghiêm cấm sự hiện diện của câu lệnh sorry.

- Giới hạn duy nhất ở các axiom mặc định (bao gồm propext, Classical.choice và Quot.sound). Loại bỏ hoàn toàn những tiên đề tự khai báo.

- Đối sánh chữ ký định lý: Bảo đảm mô hình không thay đổi mệnh đề chứng minh (chẳng hạn gán lại kết quả thành True hoặc sửa điều kiện thành False).

## Phương pháp chống leakage

Bài báo tham khảo:

- QueryShield: [https://aclanthology.org/2025.naacl-industry.30/](https://aclanthology.org/2025.naacl-industry.30/) (lọc và sửa truy vấn trước gửi).
- PrivacyChecker: [Towards Realistic Privacy Mitigation and Evaluation for LLM-Powered Agents](https://aclanthology.org/2025.findings-emnlp.925.pdf) (đánh giá thông tin nào agent được phép chia sẻ trong từng luồng và ngữ cảnh).

# Chương 5. Thực nghiệm

## 5.1. Phương pháp tiến hành thực nghiệm:

Mỗi mô hình ngôn ngữ được đánh giá độc lập theo vòng lặp sinh–kiểm tra–sửa. Với mỗi bài toán, mô hình được gọi k lần riêng biệt để sinh k chứng minh ứng viên. Mỗi ứng viên được ghép vào file gốc và biên dịch bằng Lean 4. Ứng viên lỗi được trả lại cho mô hình kèm thông báo lỗi, vị trí lỗi và proof state để sửa, tối đa r vòng. Bài toán được tính là đã giải nếu ít nhất một ứng viên hoặc một bản sửa của nó vượt qua bước kiểm chứng.

### Thuật ngữ

- Lemma (bổ đề): định lý phụ đã được chứng minh, dùng làm bước trung gian cho định lý chính.

- sorry, admit: từ khóa Lean để bỏ trống chứng minh; tệp vẫn biên dịch được dù chứng minh chưa hoàn thành.

- axiom: khai báo một mệnh đề là đúng mà không cần chứng minh.

Để ngăn mô hình qua mặt trình kiểm tra, mọi chứng minh chứa sorry, admit hoặc axiom đều bị từ chối. Ngoài ra, lệnh `#print axioms` được dùng để xác nhận chứng minh chỉ dựa trên các tiên đề chuẩn của Lean.

## 5.2 Đối tượng đánh giá: nhiều LLM và model mở

## 5.3 Cấu hình

- Không dùng skill

- Dùng repo skill tĩnh

- Dùng SkillNet

## 5.4 Câu hỏi nghiên cứu

- RQ1: Khi áp dụng skill vào formal verification Web API, hiệu năng của các LLM trong 3 trường hợp: chạy “chay”, dùng skill repo tĩnh và dùng skillnet ?

- RQ2: Khi API đổi phiên bản, skill có chuyển giao được sang phiên bản mới không, và skill thích nghi với thay đổi đó tốt đến đâu? + audit

## 5.5 Kết quả và phân tích

Tham khảo thang đo: [Evaluating Large Language Models Trained on Code](https://arxiv.org/pdf/2107.03374)

### RQ1

| Thang đo | Cách tính | Ý nghĩa |
|----|----|----|
| Tỷ lệ giải (chính) | % bài giải được (Pass@k, r vòng sửa), theo từng model × từng điều kiện | Hiệu năng ở mỗi trường hợp |
| Mức cải thiện Δ | Tỷ lệ giải (static hoặc SkillNet) − tỷ lệ giải (chạy chay) | Skill giúp được bao nhiêu |
| Số vòng sửa trung bình | Trung bình số vòng repair của các bài giải được | Skill có giúp giải nhanh hơn không |

### RQ2

#### 2.1 Chuyển giao: skill cũ còn dùng được không?

| Thang đo           | Cách tính                                     |
|--------------------|-----------------------------------------------|
| Tỷ lệ giải trên v2 | S(v1→v2)                                      |
| Mốc dưới           | Tỷ lệ giải trên v2 khi chạy chay              |
| Mốc trên           | Tỷ lệ giải trên v2 khi dùng skill xây từ v2   |
| Tỷ lệ chuyển giao  | (S(v1→v2) − mốc dưới) / (mốc trên − mốc dưới) |

#### 2.2 Thích nghi: skill cập nhật theo thay đổi tốt đến đâu?

| Thang đo | Cách tính |
|----|----|
| Tỷ lệ giải sau thích nghi | Tỷ lệ giải trên v2 sau khi SkillNet cập nhật skill |
| Tỷ lệ phục hồi | (sau thích nghi − S(v1→v2)) / (mốc trên − S(v1→v2)) |
| Tỷ lệ giải theo loại thay đổi | Tách theo loại thay đổi của API: thêm endpoint, xóa endpoint, đổi tên trường, đổi quy tắc phân quyền |

# Chương 7. Kết luận

## 7.1 Sản phẩm: bộ dữ liệu, harness chấm tự động(benchmark harness), leaderboard, báo cáo phân tích

## 7.2 Hạn chế

- Harness mã nguồn mở

## 7.3 Hướng phát triển.

- Thiếu link dataset.(đã bổ sung 3 nguồn web APIs: VAmPI, WFD, OWASP API)

- Thiếu thang đo cụ thể.

- Thiếu phương pháp tiến hành thực nghiệm cụ thể.

## Giải pháp phòng chống rò rỉ và gian lận kết quả

- **Ngăn chặn gian lận chứng minh (Soundness Verifier):**

  - Phát triển kịch bản kiểm tra cấu trúc AST trong Lean nhằm thẩm định file đầu ra:

    - Nghiêm cấm sự hiện diện của câu lệnh sorry.

    - Giới hạn duy nhất ở các axiom mặc định (bao gồm propext, Classical.choice và Quot.sound). Loại bỏ hoàn toàn những tiên đề tự khai báo.

    - Đối sánh chữ ký định lý: Bảo đảm mô hình không thay đổi mệnh đề chứng minh (chẳng hạn gán lại kết quả thành True hoặc sửa điều kiện thành False).

- **Phòng chống can thiệp prompt và lộ dữ liệu (Tích hợp QueryShield / PrivacyChecker):**

  - *QueryShield:* Triển khai tại lớp cổng giao tiếp trước API của LLM để ẩn danh danh tính biến, đường dẫn nội bộ hoặc triệt tiêu câu lệnh can thiệp trong mô tả OpenAPI.

  - *PrivacyChecker:* Kiểm soát quá trình phân tích mã nguồn và OpenAPI, ngăn mã xác thực nhạy cảm lưu vào kho kỹ năng nhằm tránh rò rỉ sang các lượt kiểm chứng khác.

## Tài liệu tham khảo bổ sung

Code rust → lean: [\[2206.07185\] Aeneas: Rust Verification by Functional Translation](https://arxiv.org/abs/2206.07185)

C → lean:[A Trust Ledger and an Execution Check for CPG-Based C-to-Lean 4 Autoformalization: Separating Declined from Silently Incorrect Translations](https://arxiv.org/pdf/2609.38237)

Python → lean:

## Sơ đồ kiến trúc

Architecture Digram: [https://mermaid.ai/d/378aaa79-124a-4312-b784-5be676cc7aee](https://mermaid.ai/d/378aaa79-124a-4312-b784-5be676cc7aee)

![Sơ đồ chuyển Web API sang Lean và vòng lặp chứng minh, gồm Stage 1, Stage 2-1, Stage 2-2 và Stage 3](documentation-assets/media/image1.png)

### Mô tả chữ của sơ đồ

> Phần này diễn giải ảnh gốc để agent đọc được nội dung sơ đồ mà không cần xử lý hình ảnh.

- **Stage 1 — Backend Project → Lean Translation:** Project gồm nhiều service. Sơ đồ minh họa API A phụ thuộc Table X và API B; Table X phụ thuộc Table Y. Table X được formalize thành Structure X, API A thành Function A; Function A sử dụng Structure X.
- **Stage 2-1 — Specifications → API Theorems:** Phân tích Project Doc thành tài liệu từng API, rồi rút ra các requirement. Formalize requirement cùng context Structure X và Function A thành các theorem của API, minh họa bằng Theorem 1 và Theorem 2.
- **Stage 2-2 — Properties → Table Theorems:** Tổng hợp tài liệu API và Structure X thành các property. Formalize property với các structure/function liên quan thành theorem ở cấp bảng dữ liệu, minh họa bằng Theorem A và Theorem C.
- **Stage 3 — Chứng minh và xác minh:** Đưa một batch theorem chưa chứng minh vào agent, cùng context structure/function và các theorem ví dụ. Khi chứng minh thành công, kết quả được đánh dấu Verified và bổ sung vào Examples. Khi thất bại, sơ đồ có vòng Verify/Feedback và nhánh phủ định theorem để thử chứng minh mệnh đề phủ định. Chứng minh được mệnh đề phủ định dẫn đến nhãn Bug; nếu tiếp tục thất bại thì kết quả là Uncertain.
