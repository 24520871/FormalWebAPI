# CLAUDE.md — Ngữ cảnh dự án NCKH: đánh giá LLM dịch Web API sang Lean

> **Phân vai:** Claude Code chỉ viết code hạ tầng (harness, verifier, script, config, CI, tài liệu).
> Bản dịch Lean (`Impl.lean`) phải do **model được đánh giá** sinh ra khi chạy `harness/`, có ghi log.
> Claude Code **KHÔNG** tự viết hoặc sửa bản dịch, kể cả để cho test pass.

## 1. Mục tiêu hiện tại: chỉ T1

**T1:** LLM dịch code xử lý của một endpoint sang Lean 4; đo xem bản dịch có hành vi giống API thật không.

- **Đang làm:** T1 trên VAmPI (Python/Flask), rồi mở rộng sang WFD (Java/Kotlin, Spring).
- **Tạm hoãn (thầy yêu cầu):** SkillNet và T2–T5 (spec, chứng minh, vá lỗi, tiến hóa API). Code và task T2–T5 của
  VAmPI, proof checker vẫn giữ trong repo; không phát triển thêm và **không xóa**.
- Pipeline cũ (DeepSeek qua 9router, sinh `Spec`/`Impl`/`Theorem`) đã gỡ khỏi repo. Code cũ ở commit `5f10a33`.

## 2. Mốc thời gian

| Hạn | Việc |
|---|---|
| trước 25/12/2026 | Repo chính có code mới nhất; sửa CI và dependency; đủ log thực nghiệm và mã Lean sau repair; số testcase trong repo khớp báo cáo |
| hết 31/12/2026 | 50–100 endpoint từ ít nhất 3 hệ thống độc lập; differential verifier cho cả Python và Java/Spring; line/branch coverage; phân loại độ phức tạp endpoint; bộ held-out đã đóng băng |
| trước 3/1/2027 | So sánh 4 phương pháp, ít nhất 2 LLM, mỗi cấu hình ít nhất 3 lần chạy độc lập |
| 10/1/2027 | Xong thực nghiệm, thống kê và phân tích |
| 10–14/1/2027 | Chốt bài nộp hội nghị |

## 3. Thiết kế thực nghiệm

**Dataset (chốt 22/12/2026): 65 endpoint, 3 hệ thống.**

| App | Endpoint | Database | Danh sách endpoint |
|---|---|---|---|
| VAmPI (Python/Flask) | 14 | SQLite | `benchmarks/vampi/data/processed/vampi/manifest.json` |
| spring-rest-example (Java/Spring) | 9 | MySQL | `benchmarks/wfd/samples/spring-rest-example/facts.json` |
| blogapi (Java/Spring, AGPL) | 42 | MySQL | `benchmarks/wfd/selection/endpoints.csv`, `app = blogapi` |

**4 phương pháp:** Direct Generation; Compiler Feedback; Compiler + Semantic Feedback; Repeated Generation.

**Model:** ưu tiên Qwen3.5-9B và bản Qwen 35B đang dùng. Ghi đúng model ID mà endpoint phục vụ.

**Giữ giống nhau giữa các cấu hình:** task, prompt gốc, ngân sách token, số lần gọi model.

**Chỉ số:** compilation rate, behavioral pass rate, repair success rate, generalization gap (dev so với held-out),
thời gian chạy, token, số lần gọi LLM. Phân tích thêm nguyên nhân thất bại, ảnh hưởng của độ phức tạp endpoint,
và mức cải thiện so với chi phí.

**Verifier so 4 thứ:** HTTP status, response body, headers, trạng thái database sau request.
(Verifier VAmPI so đủ 4 thứ; header chỉ có `Content-Type`, vì handler không đặt header nào khác.)

## 4. Quy tắc bắt buộc

1. **Held-out tách khỏi vòng sinh/sửa.** Input trong `inputs/frozen/` không bao giờ được vào prompt hay feedback.
   Đóng băng (sha256 trong `MANIFEST.json`) và commit **trước** khi chấm bản dịch nào.
   Mọi việc liên quan đến bộ held-out (mục đích, cách viết, đóng băng, chấm, đọc gap): đọc `docs/heldout.md` trước.
   Trạng thái và quy tắc ngắn: `benchmarks/vampi/verification/differential/inputs/frozen/README.md`.
2. **Input đã dùng làm feedback thì không dùng để chấm.** Bộ 1033 case (viết tay + fuzz do Opus 5.5 sinh) là bộ
   **dev**; kết quả 1033/1033 không phải bằng chứng tổng quát hóa.
   Repo hiện chỉ còn 1255 case fuzz (98 case viết tay đã xóa 22/12/2026), chưa rõ 1033 được đếm thế nào: phải đối chiếu trước khi báo cáo.
3. **Feedback ngữ nghĩa chỉ nêu loại sai lệch** (status, tên trường, tên bảng, số lượng), không lộ request, fixture
   hay giá trị trong response/database.
4. **Không cho model thấy đáp án:** không đưa bản dịch tham khảo, bảng ánh xạ tên Java → Lean, hay kết quả của lần
   chạy khác vào prompt.
5. **Không bỏ endpoint thất bại.** Mọi endpoint đã chọn đều nằm trong mẫu số.
6. **Tái lập:** mỗi lần chạy có raw log, config và script; ghi model ID, temperature, phiên bản prompt, số vòng sửa,
   token, thời gian.
7. Bản dịch không được có `sorry`, `axiom` hay lối tắt tương đương, và phải đúng tên hàm, chữ ký của task.
8. PASS trên test không phải là chứng minh. Không viết trong báo cáo như thể đã kiểm chứng hình thức.

## 5. Cấu trúc repo

```
harness/                    vòng dịch T1 (translate.py), vòng verify (verify.py), agent runner, evaluator
benchmarks/vampi/           VAmPI: source, task T1–T5, thư viện Lean VampiFormal
  verification/differential/  verifier: chạy app thật (oracle.py) và bản dịch (lean_side.py) rồi so
    inputs/dev/               input để phát triển và làm feedback
    inputs/frozen/            input để chấm, đã đóng băng 29/12/2026 (2259 input, không sửa)
  verification/evaluators/    proof checker
benchmarks/wfd/             dữ liệu WFD (Java/Kotlin)
  selection/                  endpoint đã chọn (517 endpoint, 16 app)
  raw_slices/                 code cắt lát của 16 app
  samples/<sample>/           mẫu đã đóng gói: source, openapi.json, PROVENANCE.md, facts.json
  scripts/                    chọn và đóng gói dữ liệu, không gọi LLM (package.py, facts.py, tier*.py)
  lean/WebApiBench/Common/    thư viện Lean chung cho API của WFD (request, response, table, auth, route)
docs/                       tài liệu, báo cáo, BASELINE.md
sandbox/, skills/           môi trường chạy cách ly; skill cho agent
```

Lean 4.15.0, chưa dùng Mathlib. Một `lakefile.lean` ở root; chạy `lake build` tại root. Xem `docs/BASELINE.md`.

**Không commit:** API key, `.env`, `harness/config.yaml`, `.lake/`, `build/`.
**Giữ private:** chứng minh tham khảo.

## 6. Việc cần làm để đưa T1 sang WFD

- [ ] Tách phần gắn cứng VAmPI trong `harness/translate.py` và `verify.py` (đường dẫn, namespace, chữ ký, prompt)
      thành cấu hình theo từng API.
- [ ] Oracle cho Spring: chạy app thật, nạp fixture, gửi request, đọc lại database.
- [ ] Quy ước state: LLM tự định nghĩa `State`, nên phải kèm hàm nạp/xuất JSON theo schema cố định để so database.
- [ ] Chạy trọn vẹn một mẫu nhỏ trước, rồi mới mở rộng.

## 7. Câu hỏi còn mở

- [ ] "Qwen 35B" chính xác là bản nào?
- [ ] Repeated Generation: sinh k lần độc lập rồi tính pass@k, cùng ngân sách gọi model?
- [ ] Nguồn và người giữ bộ held-out cho WFD.
- [x] Độ phức tạp của endpoint (chốt 22/12/2026): thấp ≤ 2, vừa 3–6, cao > 6; cách đếm ở `benchmarks/complexity.py`.

## 8. Lưu ý khi làm việc

- Mã của WFD giữ nguyên license gốc (có app AGPL); xem `PROVENANCE.md` của từng mẫu.
- Giữ tài liệu ở mức cơ bản; đừng tự thêm hạng mục ngoài phạm vi đã chốt.
