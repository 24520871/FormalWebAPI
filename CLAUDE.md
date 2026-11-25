# CLAUDE.md — Ngữ cảnh dự án NCKH: WebAPI → Lean benchmark

> **Phân vai:** Claude Code chỉ là công cụ lập trình, dùng để dựng skeleton và viết code pipeline (script, prompt, config, CI).
> Dữ liệu của dataset (`Spec.lean`, `Impl.lean`, báo cáo check) phải do **2 model DeepSeek qua 9router** sinh ra khi chạy `pipeline/scripts/convert.py`.
> Claude Code **KHÔNG** tự viết hoặc sửa nội dung `Spec.lean` / `Impl.lean` của các API trong dataset, để mọi mẫu dữ liệu đều đến từ cùng một pipeline có ghi log.
> Ngoại lệ: được viết 1 ví dụ mẫu thủ công (ghi rõ là ví dụ) để test script và để làm few-shot trong prompt.

## 0. MỤC TIÊU TUẦN NÀY (ưu tiên cao nhất)

Chỉ làm 2 việc. Mọi thứ khác (giai đoạn 2, SkillNet, RQ, audit, self-host) để sau.

**A. Skeleton của đồ án**
- [ ] Tạo cấu trúc repo như mục 5 (các thư mục rỗng có `.gitkeep`)
- [ ] Lean project build được: `lean-toolchain`, `lakefile.lean`, `WebApiBench/Common/` (Request, Response, State); `lake build` qua
- [ ] `.gitignore` (secrets, `.env`, `.lake/`, `build/`, log 9router)
- [ ] `pipeline/config.example.yaml` (base_url 9router, 2 model ID, temperature, max số vòng sửa lỗi)
- [ ] CI: `.github/workflows/ci.yml` chạy `lake build`
- [ ] README ngắn: mục tiêu, cấu trúc, cách chạy pipeline

**B. Pipeline chuyển WebAPI → Lean qua 9router**
- [ ] `pipeline/prompts/`: `spec_writer.md`, `impl_translator.md`, `spec_checker.md`
- [ ] `pipeline/scripts/convert.py`: với mỗi `raw/<api_id>/`:
  1. Session A, Model 1 sinh `Spec.lean` (không thấy Impl)
  2. Session B, Model 1 sinh `Impl.lean` (không thấy Spec), chạy `lake build`, đưa lỗi lại cho model sửa tối đa N vòng
  3. Model 2 kiểm tra spec (đọc spec + OpenAPI/mô tả + code raw, KHÔNG đọc Impl), ghi báo cáo
  4. Sinh `Theorem.lean` (impl thỏa spec, để `sorry`)
  5. Ghi 1 dòng vào `metadata/dataset.jsonl` (model, số vòng sửa, token, kết quả build, kết quả check)
- [ ] Chạy thử end-to-end trên 1–3 API trước, rồi mới chạy hết đợt thử (~30 API)

**Chưa bắt buộc tuần này:** kiểm thử đối chiếu (`traces.json`) và test mutant. Chỉ chừa sẵn chỗ (thư mục, hàm rỗng) trong code.

## 1. Đề tài

**"Xây dựng benchmark đánh giá khả năng kiểm chứng hình thức Web API của mô hình ngôn ngữ lớn"** (có áp dụng SkillNet).

- **SkillNet** = hạ tầng skill mã nguồn mở công khai trên GitHub. Trong thực nghiệm, SkillNet là một điều kiện (có/không skill), đồng thời được đưa vào phần bối cảnh/động lực của đề tài.
- **RQ1:** Hiệu năng của LLM trong formal verification Web API, đo dưới 3 điều kiện: (a) không skill, (b) repo skill tĩnh, (c) SkillNet.
- **RQ2:** Skill có chuyển được sang phiên bản API mới không, thích nghi tốt đến đâu, và **audit**. Thầy hướng dẫn có nêu "khả năng audit" nhưng nghĩa cụ thể chưa chốt.
- **Phương pháp đánh giá:** dùng vòng lặp generate–check–repair theo VeriSoftBench.
- **Tính năng phụ:** chống rò rỉ dữ liệu (leak prevention) cho LLM.

## 2. Hai giai đoạn (làm tuần tự)

1. **Giai đoạn 1, tạo dataset:** chuyển code Web API raw sang Lean (spec + implementation + phát biểu định lý để `sorry`), kiểm tra, rồi chốt (freeze) dataset.
2. **Giai đoạn 2, benchmark:** các model **tự host trên GPU NVIDIA A100** chứng minh các định lý; chấm điểm bằng Lean.

Phải chốt xong dataset rồi mới chạy giai đoạn 2.

## 3. Pipeline giai đoạn 1 (đã chốt)

- **Gateway:** 9router (`localhost:20128/v1`, tương thích OpenAI), dùng **API key**, KHÔNG dùng OAuth của gói Claude Pro/ChatGPT Plus (vi phạm ToS).
- **Model:** 2 model DeepSeek qua 1 API key:
  - Model 1: `deepseek-v4-pro`, sinh spec và chuyển code sang Lean
  - Model 2: `deepseek-v4-flash`, kiểm tra spec
- **Agent harness:** DeepSeek Harness (`deepseek-ai/deepseek-harness`, bản developer preview). Phải ghi rõ phiên bản đã dùng.

```
OpenAPI + mô tả ngôn ngữ tự nhiên + code raw
      │
      ├─> [Model 1 / session A] sinh Spec.lean ──> [Model 2] kiểm tra spec
      │       (KHÔNG thấy Impl.lean)                (đọc: spec + OpenAPI/mô tả + code raw;
      │                                              KHÔNG đọc Impl.lean)
      │
      └─> [Model 1 / session B] dịch sang Impl.lean   (KHÔNG thấy Spec.lean)
                 └─> lake build + kiểm thử đối chiếu (máy kiểm, không dùng LLM)

Cả hai qua ──> Theorem.lean: impl thỏa spec (để `sorry`) ──> dataset
Mâu thuẫn ──> người xem cả spec lẫn impl, quyết định: lỗi spec / lỗi dịch / bug gốc
              (bug gốc được giữ lại làm mẫu "định lý sai")
```

### Quy tắc bắt buộc (chống bias)

1. Session A (spec) và session B (impl) là **2 lần gọi độc lập**, không chung context.
2. Model 2 **không bao giờ** được đọc Impl.lean.
3. Thứ tự nguồn sự thật khi viết/kiểm spec: OpenAPI + mô tả ngôn ngữ tự nhiên → test chức năng → code raw (chỉ để làm rõ chỗ tài liệu không nói).
4. Spec mô tả **tính chất** (status code, auth → 401, không tồn tại → 404, A không đọc được dữ liệu của B, GET không đổi trạng thái…), KHÔNG chép lại từng bước thuật toán.
5. Prompt của Model 2 phải yêu cầu tìm phản ví dụ và liệt kê từng điều khoản OpenAPI mà spec còn thiếu, không chỉ hỏi "spec có ổn không".

### Kiểm tra bằng máy

- `lake build` phải qua (cho Model 1 tự sửa lỗi tối đa N vòng).
- **Kiểm thử đối chiếu:** `#eval` Impl.lean trên `tests/<api>/traces.json`, so với response thật của API.
- **Test mutant:** spec (viết ở dạng decidable) phải CHẤP NHẬN các trace thật và TỪ CHỐI 5–10 response bị sửa có chủ đích trong `mutants.json`.
- Người review **toàn bộ** spec ở đợt thử (30 API).

### Cấu hình 9router cho các lần chạy tạo dataset

- KHÔNG tạo combo fallback. Mỗi agent trỏ cố định vào một model ID.
- TẮT RTK, Caveman, Ponytail và mọi tính năng tiết kiệm token.
- Bật log để ghi model thực sự đã trả lời từng request.
- Đặt `REQUIRE_API_KEY=true` và đổi mật khẩu dashboard mặc định.

## 4. Nguồn dataset (đề xuất, chưa chốt)

- **Đợt thử:** BaxBench (28 kịch bản backend, mỗi kịch bản có OpenAPI + mô tả ngôn ngữ tự nhiên + test chức năng + exploit bảo mật/CWE), chạy trên 1 framework Python. AutoBaxBuilder có thể cung cấp bản giải an toàn và bản có lỗ hổng.
- **RQ2 (phiên bản API):** 3–5 API từ WFD (tên cũ EMB) có lịch sử commit.
- **Related work quan trọng:** Vero (2026, repo Python → Lean 4, có formal audit), CLEVER, Verina, FVSpec, VeriBench.

## 5. Cấu trúc repo

```
webapi-lean-bench/
├── lean-toolchain, lakefile.lean, lake-manifest.json   # cố định phiên bản Lean/Mathlib
├── raw/<api_id>/{source.*, openapi.yaml, PROVENANCE.md}
├── WebApiBench/
│   ├── Common/              # Request, Response, State dùng chung
│   └── <ApiId>/{Spec.lean, Impl.lean, Theorem.lean}
├── tests/<api_id>/{traces.json, mutants.json}
├── pipeline/{prompts/, scripts/, config.example.yaml}  # KHÔNG có secret
├── metadata/dataset.jsonl   # model, số vòng sửa, token, trạng thái review, nhãn "định lý sai"
├── eval/                    # harness của giai đoạn 2
└── .github/workflows/ci.yml # lake build + test mutant
```

**Không commit:** API key, `.env`, thư mục data và log request của 9router, `.lake/`, `build/`.
**Giữ private:** chứng minh tham khảo và tập test ẩn (chống rò rỉ vào dữ liệu huấn luyện).

## 6. Ngân sách

Đợt thử 30 API với 2 model DeepSeek: ước lượng khoảng $5 (nếu agent chạy nhiều vòng có thể lên khoảng $15). Đo token thật ở đợt thử rồi mới mở rộng.

## 7. Câu hỏi còn mở (ĐỂ SAU, không chặn công việc tuần này)

- [ ] Số lượng card A100 và VRAM (40GB/80GB)? → quyết định model nào tự host được ở giai đoạn 2 (V4-Flash cần khoảng 4× A100 80GB).
- [ ] Danh sách model sẽ được đánh giá ở giai đoạn 2? Nếu có DeepSeek thì phải ghi nhận nguy cơ thiên vị do dataset cũng do DeepSeek sinh.
- [ ] Chốt nguồn dataset (BaxBench?) và framework/ngôn ngữ của code raw.
- [ ] Dùng DeepSeek Harness cho bước chuyển đổi hay script gọi API thẳng?
- [ ] Phiên bản Lean / Mathlib.
- [ ] Định nghĩa "audit" cho RQ2.

## 8. Lưu ý khi làm việc với repo này

- Ưu tiên tính tái lập: ghi lại model ID, temperature, phiên bản prompt, phiên bản harness cho mỗi mẫu dữ liệu.
- Đừng sửa Spec.lean cho khớp với Impl.lean (hoặc ngược lại) khi chưa qua bước người xử lý mâu thuẫn.
- Giữ outline và tài liệu ở mức cơ bản; đừng tự thêm hạng mục ngoài phạm vi đã chốt.
