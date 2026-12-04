# Hướng dẫn chạy ReAct Agent

Runner ReAct mới điều phối từng lượt **Think → Action → Observation** qua API
OpenAI-compatible. Nó là bản **thử nghiệm độc lập**: `python -m harness run`
và `python -m harness.rq1` vẫn dùng DeepSeek SDK như trước. Kết thúc một lượt
agent **không đồng nghĩa** bài chứng minh Lean đã được chấm là đúng.

## 1. Chuẩn bị môi trường

Tại thư mục gốc của repository:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r harness/requirements.txt
python -m harness doctor
lake --version
```

Python 3.10+ và Lean/Lake 4.15.0 là các phiên bản dùng trong dự án. ReAct
không gọi SDK, nhưng lệnh cài trên giữ môi trường tương thích với cả hai
runner. Cần có Lean/Lake trong `PATH` nếu muốn agent chạy kiểm tra Lean.

## 2. Cấu hình endpoint và API key

```bash
cp harness/config.example.yaml harness/config.yaml
```

Sửa **`harness/config.yaml`** theo endpoint thực tế, ví dụ:

```yaml
endpoint:
  model: your-served-model-id
  base_url: https://your-server.example/v1
  api_key_env: WEBAPI_MODEL_API_KEY
  context_window: 32768

budget:
  wall_seconds: 900
  max_output_tokens: 4096
```

`base_url` là prefix `/v1`, **không** thêm `/chat/completions`. Nếu chưa biết ID
model, với lệnh `agent` có thể xóa dòng `model` hoặc truyền `--model auto`:
agent sẽ gọi `/v1/models` và chỉ tự chọn khi server trả **đúng một** model.
Nếu nhiều model, hãy chỉ định ID cụ thể. Lệnh SDK `run` vẫn yêu cầu ID
model tường minh. `budget.max_output_tokens` trong YAML là trần output
**mỗi request** của runner SDK và ReAct (temperature ReAct là `0.1`).
Nó không nâng context thực hoặc giới hạn phía server.
`budget.wall_seconds` áp dụng cho toàn trajectory ReAct.

Cấp key bằng biến môi trường **trong terminal đang chạy agent**:

```bash
export WEBAPI_MODEL_API_KEY='your-current-api-key'
```

Không commit key, không dán key vào prompt, không dùng lại key viết cứng trong
`/home/seno/apik/chat.py` (nếu từng là key thật, hãy thu hồi/đổi nó).
`harness/config.yaml` được Git ignore. Loader cũng hỗ trợ
`endpoint.api_key` trong file cấu hình này, nhưng biến môi trường an toàn hơn.

## 3. Chạy một task

Chạy từ thư mục gốc, trong **terminal tương tác** để xác nhận lệnh shell:

```bash
python -m harness agent \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --max-steps 15
```

Để agent **tự tiếp tục trong cùng một run/workspace** khi hết một khối bước,
đồng thời retry có giới hạn khi model trả rỗng hoặc JSON sai:

```bash
python -m harness agent \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --max-steps 40 --max-rounds 3 --max-model-retries 2
```

Ví dụ này cho tối đa **120 bước** và tối đa **5 lần thử quyết định mỗi bước**
(3 lần thường + 2 lần sửa response); mỗi lần thử còn có tối đa 2 retry
vận chuyển nếu upstream tạm lỗi. Toàn lượt vẫn chịu `budget.wall_seconds`. Khi hết
một khối 40 bước, agent tiếp tục với cùng lịch sử và file đã viết, không tạo
run mới. Response rỗng được nhắc trả JSON ngắn; không thể nối lại phần
reasoning ẩn bị cắt. Lỗi auth/network/context vượt giới hạn không được retry
vô hạn. Mặc định là `--max-rounds 1 --max-model-retries 0` để không tự tăng
số lần gọi trên các cấu hình cũ. Nếu process đã kết thúc hoặc máy tắt,
không có resume từ file: chạy lại CLI tạo run mới.

Lỗi kết nối tạm thời hoặc HTTP 502/503/504 từ upstream được thử lại tối đa
**2 lần thêm trong cùng bước** (mặc định `--max-transport-retries 2`, cho
phép 0–5). Chỉ lặp request model, **không chạy lại action tool** đã thực
hiện; các lần retry có dòng `model_retry` trong `react-events.jsonl`.
Giới hạn thời gian `budget.wall_seconds` vẫn áp dụng. HTTP 401/403, context
overflow, JSON sai và output rỗng không thuộc retry vận chuyển này; hết
lượt retry sẽ dừng `failed` và giữ nguyên workspace/log để điều tra.

Ví dụ bổ sung yêu cầu tiếng Việt và skill tĩnh:

```bash
python -m harness agent \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --request "Đọc task và input công khai; viết Candidate.lean rồi kiểm tra bằng Lean." \
  --skill-mode static --skill skills/webapi-lean-method/SKILL.md
```

Agent chỉ được cấp **workspace đã xuất từ public task**, không cấp trực tiếp
repository. Các action hỗ trợ: `list_dir`, `read_file`, `write_file`,
`edit_file`, `run_command`, `ask_user`, `finish`. Sau khi sửa file, agent phải
chạy một lệnh kiểm tra thành công trước khi `finish`. Mỗi lệnh có timeout
60 giây; hết `--max-steps` (mặc định 15) sẽ dừng và báo tóm tắt.
CLI từ chối `finish` nếu thiếu `Candidate.lean` (T4 còn cần
`Counterexample.json`, T5 còn cần `UpdatedOpenAPI.yaml`). Agent được yêu cầu
tiếp tục tạo file thay vì báo `completed` chỉ vì đã đọc/giải thích task.
Với T2–T5, đây chỉ là kiểm tra **có file**, không thay thế bộ chấm độc lập.
Với T1, `finish` còn chạy preflight **công khai** (cần bạn xác nhận):
biên dịch đúng `Candidate.lean` và thử các tình huống lấy từ yêu cầu công khai
(body sai trước auth → 400, thiếu auth → 401, auth hợp lệ cập nhật token
subject thay vì URL → 204 và không đổi người khác). Stub trả `{}` hay
`test -s Candidate.lean` giả làm kiểm tra sẽ bị từ chối, lỗi công khai được
đưa lại cho model sửa trong cùng giới hạn bước. Mọi task ReAct sau `finish`
đều báo `submitted`, `solved: null` — **không** báo bài đã được chấm đúng.
`python -m harness.evaluate --run <run-dir>` vẫn phải chấm trace Python
độc lập sau khi agent dừng. Không đưa trace ẩn, mô hình Lean tham khảo hoặc
kết quả chấm độc lập vào prompt sửa lỗi; public smoke có thể bị model khớp
cứng, nên vẫn cần review ngữ nghĩa.

T1 (`T1_vampi_001`) hiện chỉ xuất OpenAPI, nguồn Python, provenance và schema
(cùng dependency nguồn Python); **không xuất mô hình Lean đáp án**. Bài nộp
định nghĩa `handle : String → String`: JSON input gồm `username`, `body`,
`authorization` (ký hiệu token hoặc null), `users`, `vulnerable`; JSON output
gồm `status`, `body`, `users` sau request. Evaluator replay 8 ca quan sát
từ handler Python và so JSON/state, không import Lean model/fixture cho T1.
Tool `write_file`/`edit_file` của T1 chỉ nhận `Candidate.lean` ở gốc workspace;
ghi `handle_lean.py` dưới `data/` sẽ bị từ chối (lệnh shell vẫn cần người
duyệt riêng). Nếu model trả action JSON sai, `react-events.jsonl` ghi
`invalid_model_output` với độ dài, `finish_reason` và số token nếu provider
trả về; không ghi nguyên nội dung lỗi hay secret. `start_line` phải là số
nguyên dương, không phải chuỗi.
T1 còn rút gọn lịch sử action khi prompt dài, giữ lại đoạn nguồn công khai
đã đọc và trạng thái workspace; đọc lại cùng khoảng ba lần (kể cả xen kẽ
các action khác) sẽ dừng `stalled` thay vì tốn token vô hạn. Đây chỉ là
giảm tải phía client, **không tăng context thực của model/server**.
Sinh lại oracle (chỉ chạy ở host/evaluator, không phải trong agent):

```bash
python benchmarks/vampi/tools/verify_vampi.py \
  --email-traces benchmarks/vampi/verification/traces/T1_email.json
```

Cần dependency Python trong
`benchmarks/vampi/tools/verification-requirements.txt`.
T1 vẫn cần review: 8 trace không chứng minh tương đương mọi input, và chưa
kiểm chứng hiệu năng Regex DoS.

Với endpoint có context thực nhỏ, ReAct T1 chỉ giữ tối đa 1100 ký tự của
observation mới nhất trong hội thoại, các observation cũ rút còn 180 ký tự.
Log `react-events.jsonl` vẫn lưu observation đầy đủ; model có thể dùng
`read_file` với `start_line`/`end_line` để đọc đúng đoạn cần thiết. Đây là
giới hạn lịch sử hội thoại, **không tăng** context window của server. Nếu
provider hỗ trợ, truyền `--reasoning-effort none` cho ReAct (hoặc đặt
`endpoint.reasoning_effort: none` trong config local). Không đặt `api_key`
trong tài liệu hoặc CLI. ReAct đọc `budget.max_output_tokens` từ config,
nhưng server/gateway có thể áp giới hạn thấp hơn mức client yêu cầu.
`read_file` T1 trả tối đa 850 ký tự mỗi lần kèm `next_line` và `total_lines`:
đọc tiếp từ `next_line`, không yêu cầu toàn bộ file lặp lại. Mọi đường dẫn
tool là **tương đối** với workspace (`task.json`, `.`, `data/...`), không
dùng đường dẫn tuyệt đối hay `/workspace/...`. Ba lần gọi liên tiếp cùng
`read_file`/`list_dir` sẽ dừng với `stalled`, thay vì lặp vô hạn. Nếu run
đã thoát, không có resume từ history.
`run_command` vẫn đặt `HOME` trong workspace nhưng truyền `ELAN_HOME` của
runner và `ELAN_TOOLCHAIN` từ `lean-toolchain` trong workspace, để
`lake env lean Candidate.lean` dùng bản Lean 4.15 đã cài thay vì thử tải
từ `release.lean-lang.org`. Không dùng `cd /testbed`.

**Cảnh báo pilot:** sandbox hiện tại vẫn mount toàn repo. Việc loại đáp án
khỏi workspace và evaluator T1 không ngăn agent đọc repo gốc bằng shell.
Không dùng số liệu T1 để chấm kín cho tới khi sandbox agent chỉ nhận
workspace export (không mount repo/traces/evaluator).

**Mọi `run_command` đều hỏi `[y/N]`, mặc định từ chối.** Xem kỹ nội dung lệnh
trước khi trả lời `y`. Nếu chạy không có terminal tương tác, hành động shell
bị từ chối. Đây là kiểm soát thủ công, **không phải sandbox**: lệnh đã duyệt
vẫn chạy trên host và có thể đọc file ngoài workspace. Không duyệt lệnh
không hiểu rõ; không chạy trên máy chứa bí mật/đáp án tham chiếu nhạy cảm
cho đến khi có container cô lập cho cả agent và evaluator.

## 4. Xem kết quả

Mặc định mỗi lần chạy tạo một thư mục mới:

```text
results/raw_outputs/react/run-<id>/
├── workspace/          # input công khai và file agent viết, ví dụ Candidate.lean
├── manifest.json       # task/model/skill/hash và phiên bản controller
├── react-events.jsonl  # log Think/Action/Observation theo bước
└── summary.json        # trạng thái, bước đã chạy, modified_inputs, solved: null
```

Đường dẫn run được in ở cuối lệnh. `completed` chỉ là agent đã gọi `finish`;
`solved: null` nghĩa là **chưa được evaluator độc lập chấm**. Nếu
`modified_inputs` không rỗng, agent đã thay input công khai và run không hợp lệ.
Artifact trong `results/raw_outputs/` được Git ignore; đừng commit log hoặc
candidate. Dữ liệu ReAct không được gộp vào Pass@k của `rq1` SDK.

## 5. Chấm riêng sau khi agent kết thúc

Đọc [EVALUATION.md](EVALUATION.md) để chấm các task VAmPI T1–T5. Ví dụ:

```bash
python -m harness.evaluate --run results/raw_outputs/react/run-<id>
```

T1/T2/T4/T5 vẫn cần review ngữ nghĩa; **chỉ T3** có thể tự nhận
`verified` trên hợp đồng đã cố định. Agent summary không tự chuyển thành điểm.

## 6. Kiểm tra cài đặt và xử lý lỗi

```bash
python -m unittest harness.tests.test_react harness.tests.test_react_http -v
RUN_DSH_INTEGRATION=1 python -m unittest harness.tests.test_sdk_integration -v
```

- **Thiếu key:** kiểm tra tên `endpoint.api_key_env` và `export` trong đúng
  terminal. Không in key ra màn hình để kiểm tra.
- **Không tìm được model:** đặt `endpoint.model` hoặc `--model` bằng ID do
  `/v1/models` công bố; `auto` chỉ hoạt động nếu duy nhất một ID.
- **Lệnh bị từ chối:** chạy trong terminal tương tác và chỉ xác nhận lệnh đã
  kiểm tra. Agent nhận observation về việc từ chối và có thể đổi hướng.
- **Hết bước/thời gian:** xem `summary.json` và `react-events.jsonl`; chọn
  `--max-rounds` từ đầu nếu muốn tự tiếp tục; sau khi process đã kết thúc,
  tăng `--max-steps` hoặc `budget.wall_seconds` cho *lần chạy mới*.
- **Lean chọn nhầm phiên bản:** `lean-toolchain` của repo yêu cầu 4.15.0;
  evaluator pin `ELAN_TOOLCHAIN` cho lệnh chạy trong thư mục tạm.
