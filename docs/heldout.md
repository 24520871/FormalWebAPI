# Bộ held-out và generalization gap (T1, VAmPI)

Tài liệu cho người tiếp nhận: bộ held-out là gì, tạo và đóng băng thế nào, chấm ra sao, đọc số liệu thế nào.

## 1. Để trả lời câu hỏi nào

Hai trong bốn phương pháp dùng kết quả test khi tạo bản dịch: Compiler + Semantic Feedback sửa theo loại sai lệch, Repeated
Generation chọn bản pass nhiều nhất. Bản dịch có thể đúng trên chính các input đó mà sai trên input khác. Bộ held-out là
những input **chưa từng được dùng để sinh, sửa hay chọn** bản dịch, nên cho biết phần cải thiện có thật hay không.

| | Bộ dev | Bộ held-out |
|---|---|---|
| Vị trí | `inputs/dev/fuzz.jsonl` và `results/compiler_fuzz_run_1/inputs/` | `inputs/frozen/` |
| Dùng để | làm feedback, chọn bản dịch, phát triển verifier | chỉ chấm điểm cuối |
| Ai viết | người/model đã thấy bản dịch, hoặc chính model được đánh giá | phiên độc lập, chỉ thấy app gốc |
| Được sửa không | có | không, khóa bằng sha256 và commit |

`inputs/` nằm trong `benchmarks/vampi/verification/differential/`.

**Phạm vi:** input mới của **cùng 14 endpoint VAmPI**. Kết quả không nói gì về API chưa thấy, cũng không áp dụng cho
Java/Spring (chưa có oracle). PASS không phải chứng minh hình thức.

## 2. Ba điều kiện để bộ này có giá trị

1. **Người viết không biết bản dịch.** Bộ sinh do một phiên độc lập viết, chỉ từ gói zip của `handoff/package.py`: source
   VAmPI, OpenAPI, schema, định dạng input và công cụ chạy app thật. Trong gói không có bản dịch, bộ dev, kết quả hay lịch
   sử git. Không dùng model đang được đánh giá (Qwen) để viết.
2. **Đóng băng trước khi chấm.** sha256 nằm trong `inputs/frozen/MANIFEST.json` và phải được commit trước lần chấm đầu tiên.
   Công cụ chấm từ chối chạy nếu bộ này chưa commit hoặc đã bị sửa.
3. **Không quay lại vòng sinh/sửa.** `harness/verify.py` và `harness/repeat.py` từ chối nhận file trong `inputs/frozen/`.
   Khi đã xem điểm held-out thì không chỉnh prompt, phương pháp hay bản dịch rồi chấm lại trên cùng bộ. Nếu buộc phải làm,
   bộ cũ trở thành bộ dev và phải tạo bộ mới (mục 6).

Giới hạn: tính độc lập dựa vào quy trình và nhật ký, không có sandbox ngăn người viết mở repo. Input là dữ liệu công khai trong
repo, nên không dùng để đánh giá model được huấn luyện sau ngày công bố.

## 3. Tạo bộ held-out

Chạy tại root của repo, sau khi đã cài môi trường verifier (README trong `verification/differential/`).

```bash
# 1. Đóng gói, giải nén vào một thư mục ngoài repo
python benchmarks/vampi/verification/differential/handoff/package.py
mkdir -p ~/vampi-heldout-author
python -m zipfile -e results/raw_outputs/handoff/vampi_fuzz_package.zip ~/vampi-heldout-author

# 2. Người hoặc phiên LLM độc lập làm theo BRIEF.md trong thư mục đó, tạo ra:
#    heldout_generate.py, HELDOUT_NOTES.md, inputs/frozen/*.jsonl
# 3. Chép ba thứ đó vào đúng chỗ trong benchmarks/vampi/verification/differential/ của repo

# 4. Kiểm tra định dạng, bỏ input trùng nhau và trùng với bộ dev
python -m harness.heldout check --drop

# 5. Đo coverage trên app Python thật
benchmarks/vampi/.venv/bin/python benchmarks/vampi/verification/differential/coverage_check.py \
  benchmarks/vampi/verification/differential/inputs/frozen/*.jsonl

# 6. Đóng băng và commit
python -m harness.heldout freeze
git add benchmarks/vampi/verification/differential && git commit -m "Freeze VAmPI held-out inputs"
```

Bước 4 so theo nội dung (request, fixture), không theo tên. Đây là bước máy móc: không ai được chọn bỏ hay giữ input theo kết
quả của bản dịch. Sau bước 4, chạy lại `heldout_generate.py` sẽ ra nhiều input hơn file đã đóng băng, đúng bằng số bị bỏ.

## 4. Chấm điểm

```bash
python -m harness.heldout score --out results/heldout_run_1
```

Lệnh này không gọi model. Danh sách bản dịch được chấm nằm trong `benchmarks/vampi/heldout_runs.json`; mỗi run có:

| Trường | Ý nghĩa |
|---|---|
| `name`, `method` | tên run và phương pháp; các run cùng `method` được lấy trung bình |
| `translations` | thư mục chứa `<endpoint>/Impl.lean` |
| `dev` | input mà run đó đã dùng làm feedback hoặc để chọn. Direct Generation và Compiler Feedback không dùng input nào, nên ghi bộ của `semantic-1` làm mốc so sánh |

Với mỗi endpoint: kiểm tra lại compile, chữ ký, từ khóa cấm; bản hợp lệ được chạy trên bộ dev và bộ held-out bằng cùng verifier,
so HTTP status, `Content-Type`, body và database với app thật.

Muốn chấm thêm phương pháp, model hay lượt chạy: thêm một dòng vào `heldout_runs.json`, rồi chấm vào thư mục `--out` mới. Dùng
`--only tên1,tên2` để chấm một phần. Lệnh bị ngắt thì chạy lại, phần đã chấm được dùng lại từ `results/raw_outputs/heldout/`.

## 5. Đọc kết quả

`results/heldout_run_<n>/report.md` là bảng cho người đọc, `results.json` là số liệu từng endpoint. Cả hai chỉ có số lượng và loại
sai lệch, không có request hay giá trị trả về.

| Chỉ số | Cách tính |
|---|---|
| Pass rate (dev, held-out) | trung bình 14 endpoint của (số case đúng / số case tới được handler) |
| **Gap** | pass rate dev − pass rate held-out, tính bằng điểm phần trăm |
| Đúng hết held-out | số endpoint đúng mọi case held-out, trên 14 |
| Đúng hết dev nhưng sai trên held-out | danh sách endpoint tưởng đã đúng nhưng chưa đúng |

- Mỗi endpoint có trọng số bằng nhau, dù số input khác nhau.
- Endpoint không có bản dịch hợp lệ tính 0% ở cả hai bộ và vẫn nằm trong mẫu số.
- **Gap gần 0** chỉ có nghĩa là hai bộ cho kết quả giống nhau, không có nghĩa là dịch đúng: bản dịch sai ở cả hai bộ cũng có gap 0.
  Luôn đọc gap cùng pass rate held-out.
- **Gap âm** nghĩa là bộ held-out dễ hơn bộ dev với các bản dịch đó.
- Để biết việc sửa có giúp thật không, so pass rate **held-out** của phương pháp có sửa với Direct Generation.
- Hai bộ do hai bên viết nên độ khó khác nhau. Vì vậy cần so gap giữa các phương pháp, không chỉ nhìn một con số. Direct Generation
  không dùng input nào, nên gap của nó cho biết phần chênh chỉ do hai bộ khác nhau.
- Repeated Generation dùng bộ dev khác (`inputs/dev/fuzz.jsonl`), nên gap của nó không so trực tiếp được với các phương pháp kia; pass rate
  held-out thì so được.

Những điểm cần nêu khi báo cáo:

- `semantic-1` sửa tiếp từ bản dịch của `direct-1`, và mới có 1 lượt chạy. Cần ít nhất 3 lượt độc lập cho mỗi cấu hình.
- Số lần gọi model tối đa của các phương pháp trong danh sách này chưa bằng nhau; `compiler-1` chạy với cấu hình khác hai lượt sau.
- `results/compiler_feedback_run_1/vampi/verified-dev-20261220` không được chấm: đó là bản ghép từ nhiều lần sửa thêm, không
  theo quy trình của phương pháp nào.

## 6. Khi cần bộ held-out mới

Tạo bộ mới khi app hoặc định dạng input đổi, hoặc khi điểm held-out đã được dùng để chỉnh phương pháp. Chuyển các file cũ sang bộ dev
và thêm vào `DEV` trong `harness/heldout.py`, ghi lý do trong commit, rồi làm lại mục 3 với seed khác hoặc phiên khác. Không
sửa trực tiếp file đã đóng băng, kể cả khi thấy một case sai: ghi lại case đó trong báo cáo.

## 7. File liên quan

| File | Vai trò |
|---|---|
| `harness/heldout.py` | `check`, `freeze`, `score` |
| `harness/tests/test_heldout.py` | test của công cụ trên, không gọi model |
| `benchmarks/vampi/heldout_runs.json` | các run được chấm |
| `benchmarks/vampi/verification/differential/handoff/` | đề bài và script đóng gói cho phiên độc lập |
| `benchmarks/vampi/verification/differential/inputs/frozen/` | bộ held-out và `MANIFEST.json` |
| `benchmarks/vampi/verification/differential/heldout_generate.py`, `HELDOUT_NOTES.md` | bộ sinh và ghi chú của người viết |
