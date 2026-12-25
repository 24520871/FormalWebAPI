# Báo cáo đánh giá tiến độ thực nghiệm T1 — 25/12/2026

**Thời điểm chốt số liệu:** `2026-12-25` (sau khi remote merge `e7b8581`)  
**Phạm vi:** T1 (dịch Web API sang Lean 4, đánh giá compile + hành vi + generalization); không tính T2–T5.  
**Nguyên tắc:** các % dưới đây là **mức hoàn thiện deliverable theo rubric có trọng số**, không phải giá trị chất lượng cuối cùng của bài báo. Mỗi % đều có tiêu chí con, trọng số, công thức và bằng chứng. Các giá trị như compilation rate, behavioral pass rate, repair success rate chỉ là **mức sẵn sàng của dữ liệu/phân tích**, không phải kết quả nghiên cứu cuối cùng.

---

## 1. Snapshot bằng chứng tại thời điểm chốt

### 1.1 Repo và trạng thái làm việc

- `origin/main` tại commit `e7b8581` (`Merge restructure-wfd into main`), có:
  - Compiler Feedback Run 1, Run 2, Run 3 trong `results/compiler_feedback_run_{1,2,3}/`
  - Direct Generation Run 1 trong `results/direct_generation_run_1/`
  - Compiler + Semantic (fuzz) Feedback Run 1 cho VAmPI trong `results/compiler_fuzz_run_1/`
  - `harness/repeat.py` và test đi kèm trong commit `f5571ef`
  - `benchmarks/complexity.py`, `benchmarks/complexity.csv` (65 endpoint), `harness/tests/test_complexity.py`, `benchmarks/vampi/verification/differential/coverage_check.py` + `excused.json` (đã merge từ `restructure-wfd`)
  - Báo cáo `docs/reports/2026-12-25/report25-12.md`
- Local `main` đang ở `947f0d1`, **behind `origin/main` 11 commit**; working tree còn nhiều thay đổi chưa commit và untracked.
- `results/compiler_feedback_run_1/README.md` đã cập nhật local, **chưa commit/push**.
- `results/direct_generation_run_2/` đã lưu local, **chưa push**.
- Direct Run 3 đang **tạm dừng**: master PID `252` (`T`) và Run 3 VAmPI worker PID `610` (`T`); mới có `user_update_email/attempts`, chưa có endpoint hoàn tất.

### 1.2 Các run đã hoàn tất

| Run | Phương pháp | VAmPI | WFD (`spring-rest-example` + `blogapi`) | Tổng | Tổng token | Model calls | `llm_seconds` |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Compiler Run 1 | `--repairs 2` | 14/14 | 39/51 | 53/65 | 1.209.547 | 124 | 10.801,92 |
| Compiler Run 2 | `--repairs 2` | 14/14 | 36/51 | 50/65 | 1.192.971 | 131 | 7.625,993 |
| Compiler Run 3 | `--repairs 2` | 14/14 | 41/51 | 55/65 | 1.143.596 | 125 | 7.408,921 |
| Direct Run 1 | `--repairs 0` | 11/14 | 11/51 | 22/65 | 569.100 | 65 | 5.025,531 |
| Direct Run 2 | `--repairs 0` | 10/14 | 8/51 | 18/65 | 570.483 | 65 | 5.351,295 |
| Direct Run 3 | `--repairs 0` | 0/14 hoàn tất | 0/51 chưa bắt đầu | dừng giữa chừng | — | — | — |
| Compiler + Fuzz Run 1 | Compiler + Semantic Feedback (dev fuzz, VAmPI) | 14/14 compile; 13/14 pass toàn bộ fuzz | — | 14 endpoint VAmPI | 647.196 | 48 | 9.928 |

Nguồn: `results/compiler_feedback_run_{1,2,3}/summary.json`, `results/direct_generation_run_{1,2}/summary.json`, `results/compiler_fuzz_run_1/summary.json` và `docs/reports/2026-12-25/report25-12.md`.

### 1.3 Verifier, held-out, coverage và nhánh phụ

- Verifier Python VAmPI: `benchmarks/vampi/verification/differential/{oracle.py,lean_side.py,run.py,coverage_check.py,...}`; có `excused.json` cho vị trí không thể tới/không biểu diễn được.
- Bundle dev replay cũ: `results/raw_outputs/vampi_verify/verified-dev-20261220/manifest.json` ghi rõ `status: dev_oracle_replay_only`; đạt 14/14 endpoint, 1.033/1.033 ca dev.
- Fuzz feedback mới: `results/compiler_fuzz_run_1/` (VAmPI) có 1.930 case fuzz sinh ra, 1.857 case tới handler; 14/14 compile + đúng chữ ký, 13/14 pass trọn bộ fuzz; cost 647.196 token / 48 calls / 9.928 s (gồm cả Direct baseline).
- Coverage fuzz VAmPI (`report25-12.md`): **dòng 265/293 = 90,4%** (265/279 = 95,0% nếu bỏ vị trí miễn), **nhánh 75/89 = 84,3%** (75/78 = 96,2% nếu bỏ vị trí miễn); 9/14 endpoint đủ mọi dòng/nhánh trừ chỗ miễn.
- Frozen: `benchmarks/vampi/verification/differential/inputs/frozen/` chỉ có `.gitkeep`; chưa có bộ held-out hay `MANIFEST.json` sha256.
- Không thấy differential verifier/oracle Java/Spring cho WFD; dưới `benchmarks/wfd/` chỉ có `WebApiBench/Common/Oracle.lean` (abstraction của Lean, không phải oracle chạy app Java thật). `report25-12.md` xác nhận 51 endpoint Java/Spring chưa có fuzz, coverage hay vòng lặp hành vi.
- Chưa có run thực nghiệm nào cho Repeated Generation (`harness/repeat.py` đã có code trên `origin/main`, chưa có `results/raw_outputs/vampi_repeat/`).

---

## 2. Bảng % hoàn thiện và công thức tính

### 2.1 Tóm tắt các hạng mục

| Mã | Hạng mục | % | Công thức / căn cứ tính |
| --- | --- | ---: | --- |
| B1 | Benchmark 50–100 endpoint, ≥3 hệ thống | **100%** | `0,40×100 (65 nằm trong 50–100) + 0,30×100 (3/3 hệ thống) + 0,30×100 (65/65 endpoint có task + signature + Lean contract) = 100%` |
| B2 | Harness dịch + compile + chữ ký/từ khóa | **85%** | `0,20×100 (VAmPI) + 0,20×100 (WFD) + 0,25×100 (compile/signature/forbidden) + 0,15×80 (client streaming/retry/usage) + 0,20×40 (chuẩn hóa prompt/budget giữa các run) = 85%` |
| B3 | Log thực nghiệm + Lean sau repair | **80%** | `0,75×83,3 (5/6 batch Compiler/Direct hoàn tất) + 0,25×70 (độ đồng bộ log/báo cáo) = 80%` |
| B4 | Source mới nhất trên repo + CI + dependency + số liệu khớp báo cáo | **63%** | `0,25×85 (artifact trên origin/main) + 0,10×0 (local sync) + 0,15×25 (CI) + 0,15×80 (dependency) + 0,15×90 (log/Lean) + 0,20×60 (số liệu khớp báo cáo) = 62,5% ≈ 63%` |
| V1 | Differential verifier VAmPI (Python) | **80%** | `0,40×100 (oracle + status/body/header/DB) + 0,25×100 (dev + 1.033/1.033) + 0,15×100 (tích hợp feedback) + 0,20×0 (chấm frozen) = 80%` |
| V2 | Differential verifier Java/Spring cho WFD | **0%** | `0/4 mục: oracle app, fixture DB, HTTP compare, DB compare = 0%` |
| V3 | Đối chiếu 4 tiêu chí HTTP/DB cho cả Python + Java | **40%** | `0,50×80 (Python VAmPI) + 0,50×0 (Java/Spring WFD) = 40%` |
| V4 | Held-out độc lập, đóng băng trước đánh giá | **10%** | `0,20×50 (guard thư mục frozen) + 0,35×0 (bộ ca) + 0,25×0 (sha256 MANIFEST) + 0,20×0 (chấm frozen) = 10%` |
| V5 | Generalization gap | **0%** | `0` vì chưa có held-out frozen được chấm |
| V6 | Line coverage | **50%** | `0,50×100 (Python VAmPI: 265/293 = 90,4% dòng; 95,0% trừ excused; đã báo cáo + merge main) + 0,50×0 (Java/Spring) = 50%` |
| V7 | Branch coverage | **50%** | `0,50×100 (Python VAmPI: 75/89 = 84,3% nhánh; 96,2% trừ excused; đã báo cáo + merge main) + 0,50×0 (Java/Spring) = 50%` |
| V8 | Phân loại độ phức tạp endpoint | **100%** | `0,60×100 (script + complexity.csv 65 endpoint) + 0,20×100 (đã merge main + test) + 0,20×100 (có level low/medium/high trong CSV) = 100%`; phân tích ảnh hưởng nằm ở P5 |
| M1 | Direct Generation | **67%** | `2/3 lượt độc lập hoàn tất = 66,7% ≈ 67%`; Direct Run 3 mới bắt đầu 1 attempt, chưa có endpoint hoàn tất |
| M2 | Compiler Feedback | **85%** | `0,70×100 (3/3 lượt hoàn tất trên Qwen35B, cả 2 API) + 0,30×50 (đồng nhất prompt/budget giữa các run) = 85%` |
| M3 | Compiler + Semantic Feedback | **51%** | `0,25×100 (verify/fuzzgen VAmPI) + 0,20×100 (compiler_fuzz_run_1: 14/14 compile, 13/14 full fuzz) + 0,35×16,7 (1/6 lượt chuẩn 2 API × 3) + 0,20×0 (WFD) = 50,8% ≈ 51%` |
| M4 | Repeated Generation | **25%** | `0,25×100 (repeat.py + test trên origin/main) + 0,75×0 (chưa có thực nghiệm) = 25%` |
| L1 | Qwen 35B — đủ 4 phương pháp × 3 lượt | **42%** | `5/12 slot hoàn tất = 3 Compiler + 2 Direct; 5/12 = 41,7% ≈ 42%` |
| L2 | Qwen3.5-9B — đủ 4 phương pháp × 3 lượt | **0%** | `0/12 slot`; mới có config mẫu |
| L3 | Ma trận 2 LLM × 3 lượt độc lập | **21%** | `5/(2×4×3) = 5/24 = 20,8% ≈ 21%` |
| S1 | Chuẩn hóa task/prompt/budget/số lần gọi | **55%** | `0,20×100 (task/output contract) + 0,20×40 (prompt base) + 0,35×35 (token/call budget) + 0,25×60 (manifest tái lập) = 55,25% ≈ 55%` |
| P1 | Compilation rate — mức sẵn sàng | **68%** | `0,60×100 (log đủ cho 5 batch hoàn tất) + 0,40×21 (độ phủ ma trận) = 68,4% ≈ 68%` |
| P2 | Behavioral pass rate — mức sẵn sàng | **22%** | `14/65 endpoint có behavioral metric (dev-only) = 21,5% ≈ 22%`; WFD chưa có, chưa frozen |
| P3 | Repair success rate — mức sẵn sàng | **63%** | `0,55×100 (log CF1–3 + fuzz feedback đủ tính) + 0,30×0 (chưa tổng hợp chuẩn hóa) + 0,15×50 (mới có Qwen35B) = 62,5% ≈ 63%` |
| P4 | Token/time/số lần gọi — mức sẵn sàng | **68%** | `0,60×100 (log đủ cho 5 batch hoàn tất) + 0,40×21 (độ phủ ma trận) = 68,4% ≈ 68%` |
| P5 | Phân tích failure/complexity/cost–benefit | **40%** | `0,35×80 (phân loại lỗi + coverage fuzz) + 0,35×0 (tương quan complexity) + 0,30×40 (cost–benefit sơ bộ VAmPI) = 40%` |
| P6 | Báo cáo thực nghiệm/thống kê cuối | **43%** | `0,40×85 (báo cáo từng run, gồm report25-12) + 0,35×25 (so sánh chuẩn hóa bước đầu) + 0,25×0 (frozen/generalization/thống kê cuối) = 42,75% ≈ 43%` |

### 2.2 Tổng hợp có trọng số

| Nhóm | Trọng số nhóm | Điểm nhóm | Cách tính điểm nhóm |
| --- | ---: | ---: | --- |
| Nền tảng & benchmark | 25% | 80,2% | `0,20×B1 + 0,25×B2 + 0,25×B3 + 0,30×B4 = 0,20×100 + 0,25×85 + 0,25×80 + 0,30×63 = 80,15%` |
| Verifier + held-out + coverage | 20% | 39,0% | `0,40×V3 + 0,30×V4 + 0,30×mean(V6,V7,V8) = 0,40×40 + 0,30×10 + 0,30×66,67 = 39,0%` |
| Thực nghiệm 4 phương pháp × 2 LLM | 35% | 39,0% | `0,50×mean(M1,M2,M3,M4) + 0,50×L3 = 0,50×57,0 + 0,50×21 = 39,0%` |
| Chuẩn hóa + metrics + báo cáo cuối | 20% | 47,8% | `0,20×55 + 0,10×68 + 0,20×22 + 0,10×63 + 0,10×68 + 0,15×40 + 0,15×43 = 47,75%` |
| **Tổng hợp** | **100%** | **~51%** | `0,25×80,15 + 0,20×39,0 + 0,35×39,0 + 0,20×47,75 ≈ 51,0%` |

**Khoảng ước lượng hợp lý:** **50–52%**. Nếu chỉ tính phần đã được kiểm chứng chặt và bỏ qua code/hạ tầng chưa chạy thực nghiệm, mức thận trọng thấp hơn, khoảng **40–45%**.

---

## 3. Diễn giải từng phần và khoảng trống

### B1. Benchmark 50–100 endpoint, ≥3 hệ thống — 100%

- Số lượng: **65 endpoint** nằm trong khoảng 50–100 → đạt.
- Số hệ thống: **3/3** độc lập — VAmPI (Python/Flask), `spring-rest-example` (Java/Spring), `blogapi` (42 handler, Java/Spring) → đạt.
- Mỗi endpoint có task, signature và contract Lean; WFD có 8 controller blogapi + 9 handler spring-rest.
- **Chưa bao gồm trong điểm này:** chất lượng behavioral verification và held-out (tính ở V1–V5).

### B2. Harness dịch + compile + chữ ký/từ khóa — 85%

- VAmPI (`harness/translate.py`) và WFD (`harness/translate_wfd.py`) đã sinh được Lean, chạy `lake` và kiểm tra chữ ký/từ khóa cấm trên hàng trăm lượt sinh.
- Client Qwen4 đã có streaming SSE, usage, retry lỗi gateway; đã xử lý context 16k bằng prompt compact cho WFD; fuzzgen/verify cho VAmPI đã merge main.
- Trừ điểm chủ yếu do: WFD dùng `max_tokens=4096`/prompt compact còn VAmPI 16384; Compiler Run 1 dùng prompt v2/16384 cho spring-rest trong khi Run 2–3 dùng compact; fuzz flow dùng prompt/protocol riêng; một số sửa đổi harness còn local, chưa commit/push.

### B3. Log thực nghiệm + Lean sau repair — 80%

- 5 batch hoàn tất (Compiler Run 1–3, Direct Run 1–2) có `summary.jsonl`, `log.json`, `Impl.lean`/`round-*.lean`, token/call/`llm_seconds`.
- Có thêm `results/compiler_fuzz_run_1/` với final Lean, inputs fuzz và log từng vòng cho 14 endpoint VAmPI; đây là artifact bổ sung, chưa tính vào mẫu số 6 batch Compiler/Direct.
- Điểm `5/6 = 83,3%` cho số batch Compiler/Direct hoàn tất; trừ thêm vì Direct Run 3 mới dừng ở attempt đầu, Direct Run 2/README Run 1 chưa push, báo cáo chưa đồng nhất giữa các đợt.

### B4. Source mới nhất + CI + dependency + số liệu khớp báo cáo — 63%

- `origin/main` đã có Compiler Run 1–3, Direct Run 1, `repeat.py`, fuzz feedback, complexity và coverage; `origin/main` hiện tại `e7b8581`.
- Local `main` vẫn ở `947f0d1`, **behind 11 commit**, working tree còn nhiều thay đổi chưa commit → 0 điểm sync.
- CI chưa được sửa/xác nhận xanh; trước đó từng có lỗi `harness-interface` do đường dẫn ground truth cũ.
- Lean toolchain `4.15.0` được khóa; có requirements/venv; chưa có audit fresh-install đầy đủ cho mọi runtime.
- Số liệu báo cáo chưa khớp hoàn toàn: `CLAUDE.md` vẫn ghi rõ vấn đề 1.033 ca dev so với 1.255 case fuzz còn lại trong repo; cần đối chiếu trước khi công bố.

### V1–V3. Differential verifier — Python 80%, Java/Spring 0%, tổng 40%

- VAmPI: oracle chạy app thật, so status, body, headers (`Content-Type`), trạng thái DB; đã có bundle dev replay 14/14 endpoint, 1.033/1.033 ca.
- Tuy nhiên đây là **dev replay**, dùng cho chọn/feedback; không phải frozen held-out.
- WFD: `spring-rest-example` và `blogapi` hiện chỉ được kiểm **compile + chữ ký/từ khóa**, chưa có oracle Java/Spring, fixture DB JSON hay differential verifier; do đó 4 tiêu chí HTTP/DB chỉ có nửa Python, tổng 40%.
- `report25-12.md` xác nhận rõ 51 endpoint Java/Spring chưa có fuzz, coverage và vòng lặp hành vi.

### V4–V5. Held-out frozen và generalization gap — 10% và 0%

- `inputs/frozen/` mới có `.gitkeep`; chưa có bộ ca độc lập, chưa có `MANIFEST.json` sha256, chưa chấm lần nào.
- Chỉ có cơ chế guard trong `verify.py`/`repeat.py` từ chối dùng `inputs/frozen` làm feedback → 10% hạ tầng.
- Chưa thể tính generalization gap; 1.033/1.033 dev và 13/14 fuzz đều là dev/feedback, không đủ thuyết phục.

### V6–V8. Coverage và độ phức tạp — 50%, 50%, 100%

- VAmPI đã có line coverage 265/293 dòng (90,4%; 95,0% trừ excused) và branch coverage 75/89 nhánh (84,3%; 96,2% trừ excused) trên app Python thật; 9/14 endpoint đủ mọi dòng/nhánh trừ chỗ miễn; `coverage_check.py` bật `branch=True`, có `excused.json`.
- Line/branch coverage cho Java/Spring: **0%**; do đó điểm tổng 2 stack là 50% mỗi loại (chỉ tính Python/Java bằng nhau).
- `benchmarks/complexity.py`, `benchmarks/complexity.csv` (65 endpoint) và `harness/tests/test_complexity.py` đã merge `main`; quy tắc phân loại low/medium/high đã chốt trong `CLAUDE.md` → phân loại độ phức tạp đạt 100%. Phân tích tương quan độ phức tạp với pass/lỗi/chi phí chưa có (nằm ở P5).

### M1–M4. Bốn phương pháp — 67%, 85%, 51%, 25%

- **Direct Generation:** Run 1 và Run 2 hoàn tất độc lập; Run 3 mới bắt đầu `user_update_email` thì tạm dừng; `2/3 = 67%`.
- **Compiler Feedback:** đủ 3 lượt độc lập trên Qwen35B cho cả VAmPI + WFD; trừ điểm chuẩn hóa vì Run 1 khác Run 2–3 một phần prompt/budget.
- **Compiler + Semantic Feedback (fuzz):** đã có `harness/verify.py`, `harness/fuzzgen.py`, `results/compiler_fuzz_run_1/` cho VAmPI: 14/14 compile, 13/14 pass trọn bộ fuzz dev, 1.857 case tới handler; mới 1 lượt VAmPI (1/6 lượt chuẩn cho 2 API ×3), chưa có WFD, chưa frozen.
- **Repeated Generation:** `repeat.py` + test có trên `origin/main`, chưa chạy thực nghiệm.

### L1–L3. LLM và ma trận 3 lượt

- Qwen35B đã hoàn tất 5 lượt chuẩn `Compiler Feedback ×3 + Direct ×2` trên tổng 12 slot (4 phương pháp ×3) → 42%.
- Qwen3.5-9B: 0/12 slot; mới có cấu hình mẫu.
- Toàn ma trận 2 LLM ×4 phương pháp ×3 lượt: 5/24 = 21%; đây là khoảng trống lớn nhất về thực nghiệm.

### S1 và P1–P6. Chuẩn hóa, metrics và phân tích

- Task/signature/output contract khá đầy đủ; nhưng token budget khác giữa VAmPI/WFD, prompt WFD thay đổi giữa Run 1 và Run 2–3, fuzz dùng protocol riêng, các phương pháp có số vòng gọi khác nhau (Direct 1, Compiler 3, Semantic/fuzz tối đa 5 vòng, Repeat mặc định k=5); manifest chưa đồng nhất tuyệt đối.
- Compilation rate, token/call/time có thể tính ngay cho 5 batch hoàn tất; repair success rate có log thô của Compiler + fuzz nhưng chưa tổng hợp bảng chuẩn; behavioral pass rate mới có 14/65 endpoint VAmPI dev-only; generalization gap chưa tính được.
- Phân tích nguyên nhân lỗi cơ bản đã có (Lean compile fail, thiếu khối Lean, gateway HTTP 400, output rỗng do hết token, fuzz mismatch); coverage fuzz đã định lượng. Chưa có phân tích tương quan độ phức tạp, chi phí–lợi ích đầy đủ, ảnh hưởng model/phương pháp.

---

## 4. Kết luận

- **Đã vững:** benchmark 65 endpoint/3 API, hạ tầng T1, Compiler Feedback 3 lượt trên Qwen35B, Direct 2 lượt, verifier Python VAmPI trên dev, coverage dòng/nhánh VAmPI, phân loại độ phức tạp 65 endpoint, một lượt Compiler + fuzz feedback VAmPI (14/14 compile, 13/14 full fuzz), log token/call/time cho các run hoàn tất.
- **Chưa đủ để chốt bài báo:** held-out frozen gần như chưa có; Java/Spring verifier 0%; Qwen3.5-9B 0%; Semantic/Repeated chưa có ma trận 3 lượt; coverage Java/Spring chưa có; Direct Run 3 mới chạy một phần; CI/repo còn lệch; số liệu 1.033 vs 1.255 case vẫn chưa đối chiếu.
- **Mức hoàn thiện tổng thể ước lượng: khoảng 50–52% (chốt ~51%)**, trong đó phần đã được kiểm chứng chặt (compile + hành vi dev, không tính hạ tầng/code chưa chạy) thấp hơn, khoảng 40–45%.
