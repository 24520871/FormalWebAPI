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
`invalid_model_output` với độ dài, `finish_reason`, số token (nếu có) và
metadata cấu trúc JSON (thiếu/khác khóa, action có hợp lệ không); không ghi
nguyên nội dung lỗi, code hoặc secret. Lỗi cú pháp JSON còn ghi tên lỗi của
parser và vị trí ký tự, **không ghi ký tự gây lỗi**. Các phản hồi sai không được đưa lại
nguyên văn vào hội thoại để tránh làm prompt dài thêm. `start_line` phải là số
nguyên dương, không phải chuỗi.
T1 đưa nguyên handler Python và OpenAPI **đã xuất trong workspace** vào prompt
đầu tiên (không đưa Lean tham khảo), để model không phải đọc từng mảnh 850 ký
tự. Khi prompt dài, harness rút gọn lịch sử action nhưng giữ nguyên yêu cầu
đầu tiên, phần nguồn công khai và một trích đoạn Candidate.lean hiện tại.
T1 ưu tiên **một khối ` ```lean ` duy nhất** để ghi/sửa toàn bộ
`Candidate.lean`, tránh phải escape mã Lean dài bên trong JSON.
File rỗng hoặc chỉ chứa khoảng trắng bị từ chối ngay khi ghi/sửa và
`check_candidate` không biên dịch file rỗng đã có sẵn trong workspace.
Action JSON thiếu `path`, `content` hoặc tham số sửa file sẽ được báo rõ
tên trường còn thiếu thay vì chỉ báo lỗi `KeyError`.
Để tương thích prompt cũ yêu cầu mọi lượt JSON, T1 cũng nhận action
`write_file`/`edit_file` JSON hợp lệ cho `Candidate.lean`; vẫn áp dụng
kiểm tra file, mã bị cấm và quyền thực thi như cũ. Sau khi ghi thành công,
hội thoại chỉ giữ bản code dạng khối Lean, không giữ JSON chứa code để
tránh model học định dạng sai ở lượt sau. Các action không phải ghi code
vẫn dùng JSON; task khác không nhận khối Lean. Không cần yêu cầu
“mọi lượt đều JSON” trong `--request` khi chạy T1.
T1 tự gọi `check_candidate` ngay sau **mỗi** lần ghi/sửa `Candidate.lean`
thành công; người chạy vẫn phải đồng ý trước khi Lean chạy. Harness gọi
**đúng** `lake env lean Candidate.lean` bằng argv cố định (không
qua shell). Lệnh shell khác vẫn phải duyệt riêng. Lệnh bị từ chối không
được tính là đã biên dịch và không đặt lại giới hạn số lượt sửa.
Khi Lean báo lỗi, event log giữ diagnostic gốc (trong giới hạn log hiện
có), nhưng observation gửi model ưu tiên **lỗi đầu tiên**, tối đa vài dòng
ngữ cảnh và số lỗi tiếp theo để tránh model sửa theo lỗi dây chuyền.
Prompt T1 hướng dẫn xây cùng một `Candidate.lean` qua các checkpoint có
logic thật: parse/serialize JSON và giữ toàn bộ users, validation body,
rồi auth theo token subject/cập nhật state. Mỗi bản được biên dịch; bản
chưa đầy đủ không được `finish` hay coi là đạt T1. Public behavior check
vẫn chạy khi `finish`.
Kết quả compile được cache theo nội dung `Candidate.lean` trong một run:
gọi lại khi file không đổi chỉ trả lỗi/kết quả trước đó, không biên dịch
lần nữa. Ghi đè nội dung y hệt bị từ chối; sau ba lần vẫn yêu cầu compile
trùng, run dừng `stalled` để tránh vòng lặp.
Nếu model nộp lại mã từng biên dịch lỗi (kể cả khi workspace đang chứa
bản khác), harness trả về lỗi Lean đã cache **trước khi ghi**, giữ nguyên
file đang có. Ba lần lặp bản lỗi dừng với lý do `previously failing
Candidate.lean`, không bị tính nhầm là ba lần người chạy từ chối duyệt.
T1 cũng chặn lỗ trống term `_` và các thân `handle` chỉ là chuỗi rỗng/
`"placeholder"` trước khi chạy Lean; `_` trong pattern, tên biến, comment
và chuỗi vẫn hợp lệ. Đây không thay thế kiểm tra hành vi công khai.
Ba lần liên tiếp gửi cùng nội dung `Candidate.lean` cũng dừng `stalled`.
T1 từ chối `sorry`, `admit`, `axiom`/khai báo `constant` ngay trước khi
ghi/sửa file (bỏ qua comment và chuỗi), và kiểm lại trước khi biên dịch hoặc
finish. Ba lần nộp mã bị cấm cũng dừng `stalled`, không chạy Lean với mã đó.
Prompt T1 cũ gọi `run_command` với **đúng** `lake env lean Candidate.lean`
cũng được chuyển vào action biên dịch cố định này; compile lỗi vẫn mở lại
quyền sửa file. Các lệnh shell khác không được tính là kiểm tra T1.
Nếu đọc lại đúng khoảng đã đọc hai lần,
harness **không mở file lại** mà trả tóm tắt các khoảng đã đọc, nhắc model
viết `Candidate.lean`; sau tối đa hai cảnh báo như vậy mà vẫn đọc lặp, run
dừng `stalled`. Đọc `Candidate.lean` sau khi viết/sửa vẫn được phép;
viết/sửa **không đặt lại** cảnh báo đọc lại input. Kết quả biên dịch
(bao gồm lỗi) được gửi về cùng observation của lượt ghi/sửa để model
thay toàn bộ file đã sửa. Nếu không được duyệt, bản mới vẫn ở workspace
nhưng không được đánh dấu đã kiểm tra và không thể `finish`; run dừng
`stalled` nếu cứ lặp. Các task khác vẫn yêu cầu model tự gọi check.
Đây chỉ là giảm tải phía client, **không tăng context thực của model/server**.
Sinh lại oracle (chỉ chạy ở host/evaluator, không phải trong agent):

```bash
python benchmarks/vampi/tools/verify_vampi.py \
  --email-traces benchmarks/vampi/verification/traces/T1_email.json
```

Cần dependency Python trong
`benchmarks/vampi/tools/verification-requirements.txt`.
T1 vẫn cần review: 8 trace không chứng minh tương đương mọi input, và chưa
kiểm chứng hiệu năng Regex DoS.

ReAct T1 giữ tối đa 1800 ký tự của observation thông thường trong hội thoại;
riêng kết quả `read_file` hợp lệ giữ tới 6000 ký tự để không giả vờ file bị
cắt giữa (dòng in trên terminal vẫn rút gọn để dễ đọc). Các observation cũ
rút còn 180 ký tự. Giới hạn rút gọn lịch sử T1 là 24000 **ký tự**, không phải
24000 token; không suy ra context thực của gateway từ giá trị này.
Log `react-events.jsonl` vẫn lưu observation đầy đủ; model có thể dùng
`read_file` với `start_line`/`end_line` để đọc đúng đoạn cần thiết. Đây là
giới hạn lịch sử hội thoại, **không tăng** context window của server.
Gateway Qwen hiện trả `qwen3.5:9b-16k`: probe 18.000 từ bị cắt còn
16.383 prompt token. Riêng alias `qwen3.5-9b`, harness giới hạn
`context_window=16384`, `max_tokens<=8192` và bật `reasoning_effort=medium`
cho T1 khi chưa đặt rõ; `--reasoning-effort none` vẫn tắt theo ý người dùng.
Probe cho thấy `medium` trả trường `reasoning` và dùng 164 completion token
cho câu đáp 1 ký tự (thay vì 2 với `none`), nhưng **không bảo đảm chất lượng
formalization**. Tham số hiệu dụng được ghi trong manifest; không ghi
nguyên nội dung reasoning. Không đặt `api_key` trong tài liệu hoặc CLI.
Tất cả lượt phản hồi model trong ReAct (kể cả action hợp lệ, sai định dạng
hoặc content rỗng) đều ghi metadata allowlist trong `react-events.jsonl`:
model yêu cầu, model gateway báo đã trả lời (nếu có), số token,
`finish_reason`, effort và **độ dài** reasoning; không ghi prompt hay
nguyên văn reasoning. Request lỗi HTTP chỉ ghi loại lỗi, không gán
nhầm usage của lượt trước. Controller version 23.
Qwen4 cần `--reasoning-effort off|low|high|xhigh` (hoặc bỏ qua để
gateway chọn mặc định); `none` của Qwen 9B bị từ chối sớm cho Qwen4.
Hạn mức 16k/8192 quan sát được chỉ áp dụng alias `qwen3.5-9b`, không
suy ra context thực của Qwen4 từ model card.
Để dùng Qwen4 qua nhà cung cấp OpenAI-compatible khác: copy
`harness/config.qwen4.example.yaml` thành `harness/config.qwen4.yaml`
(đã ignore), điền **base URL `/v1` và model ID chính xác do nhà cung cấp
cấp**, rồi nạp `QWEN4_API_KEY` vào môi trường của sandbox; không ghi key
vào template, CLI hoặc log. Kiểm tra nhà cung cấp hỗ trợ
`/chat/completions` và `max_tokens`; `/models` chỉ cần khi dùng model
`auto`. Chỉ bật `reasoning_effort: low` hoặc `off` sau khi kiểm tra provider
có hỗ trợ, và đo context/output thực trước khi nâng ngân sách.
`read_file` T1 trả tối đa 4000 ký tự mỗi lần kèm `next_line` và `total_lines`:
đọc tiếp từ `next_line`, không yêu cầu toàn bộ file lặp lại. Mọi đường dẫn
tool là **tương đối** với workspace (`task.json`, `.`, `data/...`), không
dùng đường dẫn tuyệt đối hay `/workspace/...`. Ba lần `list_dir` liên
tiếp giống nhau sẽ dừng với `stalled`; các task khác vẫn chặn cả
`read_file` liên tiếp như trước. Nếu run đã thoát, không có resume từ
history.
`run_command` vẫn đặt `HOME` trong workspace nhưng truyền `ELAN_HOME` của
runner, thêm `$ELAN_HOME/bin` vào `PATH` nếu shell tương tác thiếu đường
dẫn này, và đặt `ELAN_TOOLCHAIN` từ `lean-toolchain` trong workspace, để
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
