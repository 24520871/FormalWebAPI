# Bộ held-out và generalization gap (T1, VAmPI)

Tài liệu cho người mới và cho agent làm việc trong repo. Đọc hết file này là đủ để hiểu nhóm đang làm gì và làm tiếp.

## 1. Bối cảnh

Nhóm đánh giá LLM ở việc **dịch code xử lý một endpoint Web API sang Lean 4** (task T1). API đang dùng là VAmPI, một app Flask cố ý có
lỗ hổng, gồm 14 endpoint. Bản dịch phải hành xử giống hệt app gốc, kể cả lỗi của nó.

Cách kiểm tra bản dịch: gửi cùng một input vào app Python thật và vào hàm Lean, rồi so HTTP status, `Content-Type`, body và database sau
request. Mỗi input gồm một request và toàn bộ database ban đầu. Công cụ này gọi là **differential verifier**.

Bốn phương pháp được so sánh:

| Phương pháp | Cách làm | Dùng kết quả test khi tạo bản dịch? |
|---|---|---|
| Direct Generation | gọi model một lần | không |
| Compiler Feedback | gửi lỗi compile lại cho model sửa | không |
| Compiler + Semantic Feedback | gửi cả lỗi compile lẫn loại sai lệch so với app thật | **có**, để sửa |
| Repeated Generation | dịch độc lập k lần, giữ bản pass nhiều case nhất | **có**, để chọn |

## 2. Vì sao cần bộ held-out

Hai phương pháp cuối tạo bản dịch dựa trên một bộ input. Bản dịch có thể đúng trên chính bộ đó mà sai trên input khác. Câu hỏi cần trả
lời: **sau khi sửa, bản dịch có đúng với dữ liệu mới không, hay chỉ khớp với các case đã dùng để sửa?**

Vì vậy có hai bộ input tách biệt, đều nằm trong repo (`inputs/` ở trong `benchmarks/vampi/verification/differential/`):

| | Bộ dev | Bộ held-out |
|---|---|---|
| Vị trí | `inputs/dev/fuzz.jsonl` và `results/compiler_fuzz_run_1/inputs/` | `inputs/frozen/` |
| Dùng để | làm feedback, chọn bản dịch, phát triển verifier | chỉ chấm điểm cuối |
| Ai viết | người/model đã thấy bản dịch, hoặc chính model được đánh giá | người hoặc phiên agent chưa thấy bản dịch |
| Được sửa không | có | không, khóa bằng sha256 và commit |

**Generalization gap** = pass rate trên dev − pass rate trên held-out.

**Phạm vi:** input mới của cùng 14 endpoint. Kết quả không nói gì về API chưa thấy, cũng không áp dụng cho Java/Spring (chưa chạy được
app thật để so). PASS không phải chứng minh hình thức.

## 3. Ba điều kiện bắt buộc

1. **Người viết không biết bản dịch.** Nếu biết bản dịch sai chỗ nào, bộ test sẽ thiên về chỗ đó. Bộ sinh chỉ được dựa trên app gốc.
   Không dùng model đang được đánh giá (Qwen) để viết.
2. **Đóng băng trước khi chấm.** sha256 nằm trong `inputs/frozen/MANIFEST.json` và phải được commit trước lần chấm đầu tiên. Công cụ chấm
   từ chối chạy nếu bộ này chưa commit hoặc đã bị sửa.
3. **Không quay lại vòng sinh/sửa.** `harness/verify.py` và `harness/repeat.py` từ chối nhận file trong `inputs/frozen/`. Đã xem điểm
   held-out thì không chỉnh prompt, phương pháp hay bản dịch rồi chấm lại trên cùng bộ. Nếu buộc phải làm, bộ cũ trở thành bộ dev và
   phải tạo bộ mới (mục 8).

Source của bộ held-out công khai trong repo. Điều này không làm hỏng thí nghiệm: cả bốn phương pháp chỉ gửi cho model prompt do
`build_prompt` trong `harness/translate.py` ghép và phần feedback, model không có công cụ đọc file. Vì vậy không chấm bằng bộ này các
bản dịch do agent có quyền đọc repo tạo ra (vd. `python -m harness agent`). Hai giới hạn cần nêu trong báo cáo: tính độc lập của
người viết dựa vào quy trình, không có sandbox ngăn; và không nên dùng bộ này cho model được huấn luyện sau ngày công bố.

## 4. Viết bộ sinh

Kết quả cần có, trong `benchmarks/vampi/verification/differential/`:

| File | Nội dung |
|---|---|
| `heldout_generate.py` | bộ sinh có seed cố định: cùng seed và phiên bản thư viện thì ra cùng file |
| `inputs/frozen/<endpoint>.jsonl` | input do bộ sinh tạo ra, khoảng 100–200 cho mỗi endpoint |
| `HELDOUT_NOTES.md` | ai/model nào viết, ngày, seed, đã đọc những file nào, hành vi nhắm tới, coverage, chỗ còn thiếu |

Đề bài đầy đủ là `handoff/BRIEF.md`. Có hai cách làm:

- **Trong repo.** Mở phiên agent **mới** và đưa câu lệnh sau. Agent chỉ được đọc những file mà BRIEF liệt kê.

  > Đọc `benchmarks/vampi/verification/differential/handoff/BRIEF.md` và làm theo. Chỉ đọc các file trong bảng của BRIEF. Không mở
  > `results/`, `inputs/dev/`, `harness/`, `docs/reports/`, file `*.lean`, `fuzz.py` hay lịch sử git, và không tìm kiếm trên toàn repo.
  > Ghi vào `HELDOUT_NOTES.md` danh sách file đã đọc.

- **Ngoài repo**, độc lập chặt hơn. `python benchmarks/vampi/verification/differential/handoff/package.py` tạo gói zip chỉ gồm các file được
  phép đọc. Giải nén ra thư mục riêng, làm ở đó, rồi chép ba loại file trên về đúng chỗ trong repo.

Người hoặc phiên agent đã đọc bản dịch Lean hay `results/` thì không được viết bộ này.

**Bộ hiện tại (29/12/2026):** do một phiên agent Claude (`claude-opus-5-6`) mới viết, ngoài repo, chỉ từ gói zip, seed 20261229. Bộ sinh ra 2263
input; bước kiểm tra bỏ 4 input trùng với bộ dev, còn 2259 (2177 tới được handler). Coverage đủ 14/14 endpoint, trừ các chỗ trong `excused.json`.
`home` chỉ có 23 input vì luôn trả về cùng một kết quả. Chi tiết và hạn chế: `HELDOUT_NOTES.md` (số liệu ở đó tính trước khi bỏ 4 input).

## 5. Kiểm tra và đóng băng

Chạy tại root, sau khi đã cài môi trường (README trong `verification/differential/`, và `source harness/env.sh`).

```bash
D=benchmarks/vampi/verification/differential
python -m harness.heldout check --drop       # kiểm định dạng; bỏ input trùng nhau và trùng với bộ dev
benchmarks/vampi/.venv/bin/python $D/coverage_check.py $D/inputs/frozen/*.jsonl    # coverage trên app Python thật
python -m harness.heldout freeze             # ghi MANIFEST.json
git add $D && git commit -m "Freeze VAmPI held-out inputs"
```

`check` so input theo nội dung, không theo tên. Đây là bước máy móc: không ai được bỏ hay giữ input dựa trên kết quả của bản dịch. Chạy lại
bộ sinh sau đó có thể ra nhiều input hơn file đã đóng băng, đúng bằng số bị bỏ ở bước này.

## 6. Chấm điểm

```bash
python -m harness.heldout score --out results/heldout_run_1
```

Lệnh này không gọi model. Các bản dịch được chấm khai báo trong `benchmarks/vampi/heldout_runs.json`:

| Trường | Ý nghĩa |
|---|---|
| `name`, `method` | tên run và phương pháp; các run cùng `method` được lấy trung bình |
| `translations` | thư mục chứa `<endpoint>/Impl.lean` |
| `dev` | input mà run đó đã dùng làm feedback hoặc để chọn. Direct Generation và Compiler Feedback không dùng input nào, nên ghi bộ của `semantic-1` làm mốc so sánh |

Với mỗi endpoint: kiểm tra lại compile, chữ ký, từ khóa cấm; bản hợp lệ được chạy trên bộ dev và bộ held-out bằng cùng verifier.

Muốn chấm thêm phương pháp, model hay lượt chạy: thêm một mục vào `heldout_runs.json`, rồi chấm vào thư mục `--out` mới. Dùng `--only tên1,tên2`
để chấm một phần. Khi chưa có bộ held-out, `python -m harness.heldout dev [--only ...]` chấm riêng phần dev; `score` về sau dùng lại phần đó. Lệnh bị ngắt thì chạy lại, phần đã chấm được dùng lại từ `results/raw_outputs/heldout/`.

## 7. Đọc kết quả

`results/heldout_run_<n>/report.md` là bảng cho người đọc, `results.json` là số liệu từng endpoint. Cả hai chỉ có số lượng và loại sai lệch,
không có request hay giá trị trả về.

| Chỉ số | Cách tính |
|---|---|
| Pass rate (dev, held-out) | trung bình 14 endpoint của (số case đúng / số case tới được handler) |
| **Gap** | pass rate dev − pass rate held-out, tính bằng điểm phần trăm |
| Đúng hết held-out | số endpoint đúng mọi case held-out, trên 14 |
| Đúng hết dev nhưng sai trên held-out | các endpoint tưởng đã đúng nhưng chưa đúng |

- Mỗi endpoint có trọng số bằng nhau, dù số input khác nhau.
- Endpoint không có bản dịch hợp lệ tính 0% ở cả hai bộ và vẫn nằm trong mẫu số.
- **Gap gần 0** không có nghĩa là dịch đúng: bản dịch sai ở cả hai bộ cũng có gap 0. Luôn đọc gap cùng pass rate held-out.
- **Gap âm** nghĩa là bộ held-out dễ hơn bộ dev với các bản dịch đó.
- Để biết việc sửa có giúp thật không, so pass rate **held-out** của phương pháp có sửa với Direct Generation.
- Hai bộ do hai bên viết nên độ khó khác nhau. Direct Generation không dùng input nào, nên gap của nó cho biết phần chênh chỉ do hai bộ
  khác nhau; hãy so gap của phương pháp khác với gap đó.
- Repeated Generation dùng bộ dev khác (`inputs/dev/fuzz.jsonl`), nên gap của nó không so trực tiếp được với các phương pháp kia. Pass rate
  held-out thì so được.

Những điểm cần nêu khi báo cáo:

- `semantic-1` sửa tiếp từ bản dịch của `direct-1`, và mới có 1 lượt chạy. Cần ít nhất 3 lượt độc lập cho mỗi cấu hình.
- Số lần gọi model tối đa của các phương pháp trong danh sách này chưa bằng nhau; `compiler-1` chạy với cấu hình khác hai lượt sau.
- `results/compiler_feedback_run_1/vampi/verified-dev-20261220` không được chấm: đó là bản ghép từ nhiều lần sửa thêm, không theo quy
  trình của phương pháp nào.

## 8. Khi cần bộ held-out mới

Tạo bộ mới khi app hoặc định dạng input đổi, hoặc khi điểm held-out đã được dùng để chỉnh phương pháp. Chuyển các file cũ sang bộ dev và thêm
vào `DEV` trong `harness/heldout.py`, ghi lý do trong commit, rồi làm lại từ mục 4 với seed khác hoặc phiên khác.

## 9. File liên quan

| File | Vai trò |
|---|---|
| `harness/heldout.py` | `check`, `freeze`, `dev`, `score` |
| `harness/tests/test_heldout.py` | test của công cụ trên, không gọi model |
| `benchmarks/vampi/heldout_runs.json` | các run được chấm |
| `benchmarks/vampi/verification/differential/inputs/frozen/README.md` | trạng thái hiện tại và quy tắc khi đụng vào bộ held-out |
| `benchmarks/vampi/verification/differential/handoff/` | đề bài và script đóng gói cho người viết |
| `benchmarks/vampi/verification/differential/run.py` | verifier: so app thật với bản dịch |
