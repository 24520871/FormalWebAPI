# DeepSeek Harness — benchmark interface

## SDK ReAct + sandbox cho T1–T5

`verify` chạy DeepSeek Harness SDK/ReAct trên host có mạng. Mỗi attempt tự tạo
**hai sandbox mới, riêng biệt**, dùng image đã pin trong
`sandbox/runtime-lock.json`: một cho agent và một cho evaluator. Cả hai bị deny
outbound TCP/UDP ngay lúc tạo, không mount host, không shared skills và không MCP.
Host giữ API key và gọi LLM; mọi action và lệnh Lean chạy trong guest.

Controller v3 dùng **native tool calling của SDK**: `list_dir`, `read_file`,
`write_file`, `edit_file`, `run_command`, `submit`. Runtime plugin nối các tool
qua Unix socket riêng vào executor sandbox; không mở tool shell/file của host.
`verify` không parse `final_response` thành JSON `{thought, action, args}` nữa.
Các run controller v2 bị `invalid_decision` là lỗi giao thức cũ, không trộn với
run v3 khi so sánh kết quả. Manifest ghi protocol và hash plugin/tool schemas.

```bash
source .venv/bin/activate
set -a
source .env
set +a
python -m harness verify --all-tasks --config harness/config.yaml
```

Chạy một task bằng `--task <task.json>` thay cho `--all-tasks`. Không truyền tên
sandbox có sẵn: runner quản lý toàn bộ vòng đời và không tái sử dụng môi trường
của attempt trước. Mỗi task có SDK session, workspace và budget riêng. Provisioning
được trừ vào deadline; cleanup được thực hiện sau thành công, lỗi, timeout hoặc
Ctrl-C, trước khi chuyển sang task tiếp theo.

### Theo dõi bằng TUI

`verify` tự mở dashboard khi chạy trong terminal tương tác. Có thể chỉ định:

```bash
python -m harness verify --all-tasks --config harness/config.yaml --tui on
```

Dashboard hiển thị task/model, step, thời gian/budget, trạng thái hai sandbox,
action và arguments, observation/stdout/stderr, từng lệnh evaluator, kết quả chấm
và token usage nếu SDK báo về. Action hiển thị **trước** khi thực thi. `r` ẩn/hiện
reasoning, Up/Down/PgUp/PgDn cuộn reasoning, `g` theo phần mới nhất; `q` hoặc
Ctrl-C yêu cầu dừng qua luồng cleanup hiện có.

Reasoning là block thực sự được API/SDK trả về; model update là phần text công khai
đi kèm native tool call, không bắt model sinh một trường `thought` riêng. TUI tách
số lượt model và số tool call vì một response có thể gọi nhiều tool.
SDK 0.2.2rc2 phát reasoning trong event assistant/message,
có thể chỉ đến sau khi response hoàn tất, nên đây không phải token stream trực
tiếp từ HTTP. Khi provider không trả reasoning, màn hình báo rõ thay vì suy diễn.

`--tui off` tắt màn hình live; không có TTY thì auto/on fallback sang progress log
trên stderr, giữ stdout cho JSON kết quả. Feed đã che known key và lọc terminal
escape được lưu trong `progress.jsonl`; raw SDK events vẫn ở `events.jsonl`.

Bên trong guest, trusted RPC cấu hình bwrap và cgroup; code của agent chạy dưới
UID 65534, không capabilities, không tăng quyền và không namespace mạng ra ngoài.
Input và toolchain được mount read-only, kể cả đối với shell. Chỉ workspace tmpfs
và `/tmp` được ghi. Mặc định mỗi sandbox có 2 CPU/2048 MiB RAM; mỗi workspace có
256 MiB, `/tmp` 64 MiB, mỗi file 8 MiB và mỗi lệnh tối đa 128 PID. Cgroup bị kill
sau mỗi lệnh, gồm cả tiến trình tự tách session. Các giới hạn có thể điều chỉnh
qua `--cpus`, `--memory-mib`, `--workspace-mib`, `--tmp-mib`, `--pids`.

Agent gọi `submit` sẽ kích hoạt evaluator trên public input sạch trong sandbox
riêng. Bài bị từ chối nhận diagnostics để sửa trong cùng SDK session. Lỗi hạ tầng
dừng run. Chỉ T3 có thể nhận `verified` theo các gate hiện có; T1/T2/T4/T5 qua gate
nhận `needs_review`. Việc bảo vệ OS không thay thế việc kiểm tra độ tin cậy của
Lean frontend đối với metaprogramming độc hại; đây chưa phải chứng nhận chống
mọi hình thức gian lận proof.

`--max-steps × --max-rounds` giới hạn tổng model steps và tool calls.
`--max-continuations` (mặc định 2) cho phép mở thêm SDK turn trong cùng session
nếu model dừng trước khi submit được chấp nhận. Diagnostics của tool/evaluator
được trả trực tiếp qua native tool results, không dùng retry parse JSON.
Sau khi submit được chấp nhận, bridge khóa mọi tool tiếp theo để bài nộp không
bị thay đổi sau khi chấm. Một final response hoặc code block riêng không được
tính là bài nộp.

Artifacts ở `results/raw_outputs/verification/run-*/`, gồm
`independent-evaluation.json`, `evaluation-history.jsonl`, log SDK/ReAct và
`sandbox-lifecycle.json`. File lifecycle lưu image, giới hạn, ID của hai sandbox
và kết quả cleanup. `summary.json` là trạng thái thực thi, không tự coi completed
là solved. Sandbox bị xóa sau khi thu artifacts; dữ liệu trên host được giữ lại.
Nếu host bị SIGKILL/mất điện, dùng `sandbox-cleanup --run <run-directory>` để dọn
những sandbox còn được ghi trong lifecycle.

```bash
# Unit tests, không gọi model:
python -m unittest harness.tests.test_sandbox_security.SandboxSecurityTests harness.tests.test_verification.VerificationTests -v
# SDK thật với endpoint giả + Lean/evaluator trong sandbox tự hủy:
RUN_DSH_INTEGRATION=1 python -m unittest harness.tests.test_native_tools -v
RUN_DSH_INTEGRATION=1 RUN_SBX_INTEGRATION=1 python -m unittest harness.tests.test_verification.VerificationCLIIntegrationTests harness.tests.test_verification.SandboxEvaluationIntegrationTests -v
# Kiểm tra read-only, offline, PID/disk và tiến trình nền:
RUN_SBX_INTEGRATION=1 python -m unittest harness.tests.test_sandbox_security.SandboxAbuseIntegrationTests -v
```

Xem `sandbox/README.MD` để chuẩn bị image. Các runner `run`/`rq1` và HTTP `agent`
bên dưới giữ protocol cũ; dùng `verify` cho đường chạy SDK ReAct đã siết isolation.

## Các runner SDK và HTTP trước đây

Interface ban đầu để chạy task Web API → Lean bằng DeepSeek Harness chính thức.
Runner không phụ thuộc nơi host model: 9router, server tự host và Modal cùng đi
qua endpoint **OpenAI Chat Completions**. Model phải hỗ trợ tool calling.

## ReAct thử nghiệm (tách khỏi SDK/RQ1)

`python -m harness run` và `python -m harness.rq1` **vẫn dùng SDK như cũ**.
Lệnh `agent` mới gọi trực tiếp OpenAI-compatible `/v1/chat/completions` và điều
phối JSON `Think → Action → Observation`. Nó dùng input public được export
riêng theo task; không tự chấm điểm chứng minh và **không** thay thế RQ1.
Sau khi agent dừng, chấm các task VAmPI T1–T5 bằng
`python -m harness.evaluate --run <run-dir>`; chi tiết từng gate và review
ở [EVALUATION.md](EVALUATION.md).

```bash
cp harness/config.example.yaml harness/config.yaml
# Chỉnh endpoint.base_url và endpoint.model trong config.yaml.
# Riêng lệnh agent: có thể bỏ model nếu /v1/models trả đúng một model.
export WEBAPI_MODEL_API_KEY='your-rotated-key'
python -m harness agent \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --max-steps 15
```

Tùy chọn `--request '...'`, `--skill-mode static --skill path/to/SKILL.md`,
`--model MODEL_ID`, `--output-dir path`. Lệnh shell **luôn yêu cầu xác nhận
[y/N]** trên terminal; không có terminal thì bị từ chối. `MAX_STEPS` mặc định
15; mỗi lệnh có timeout 60 giây và toàn trajectory bị giới hạn bởi
`budget.wall_seconds`. Các lần sửa JSON tối đa 2 lần/bước; mỗi call dùng
temperature 0.1 và max_tokens 8192. Có thể set `endpoint.model: auto` cho
`agent` nếu `/v1/models` chỉ công bố một model; SDK `run` vẫn cần ID tường minh.

Kết quả lưu tại `results/raw_outputs/react/run-*/` (Git ignored):
`workspace/`, `manifest.json` (controller version/model/settings), `summary.json`
(`solved: null`) và `react-events.jsonl`. Các lượt ReAct **không** dùng làm
Pass@k RQ1 hay so sánh trực tiếp với lượt SDK. Không chạy agent trên repo gốc:
quy tắc đường dẫn chỉ áp dụng cho tool file; shell vẫn chạy trên host và có thể
đọc ngoài workspace. Xác nhận lệnh **không phải sandbox**. Cần container riêng
cho agent và evaluator trước khi chấm benchmark chính thức. Nếu
`/home/seno/apik/chat.py` từng chứa key thực mặc định, hãy thu hồi/đổi key;
ReAct không import file đó hoặc đọc key từ nó.

SDK và bundled runtime được khóa ở **0.2.2rc2**. Không cần cài Node hoặc `dsh`
global. Phiên bản này đang là prerelease; nâng SDK/runtime phải chạy lại smoke test.

## Cài đặt và kiểm tra

Từ root repository, Python 3.10 trở lên:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r harness/requirements.txt
python -m harness doctor
```

Lean 4.15.0/Lake cần có trong PATH khi muốn agent tự build/check code. Dry-run và
smoke test SDK không cần Lean hoặc model thật.

Có thể cài toolchain được khóa trong `lean-toolchain` vào riêng dự án bằng
[elan chính thức](https://github.com/leanprover/elan):

```bash
bash harness/setup-lean.sh
source harness/env.sh
lake --version
lake build
python -m harness doctor
```

Compiler và elan nằm trong `.tools/` (Git ignore). Script không sửa shell profile;
chạy `source harness/env.sh` trong mỗi Bash shell mới. PATH và `ELAN_HOME` được
worker/agent kế thừa, kể cả khi compiler chạy trong workspace của trajectory.
Cài toolchain chỉ cung cấp compiler; workspace của harness chưa phải sandbox OS.

Để dựng executor Docker + gVisor có khóa phiên bản, xem
[sandbox/README.md](../sandbox/README.md). Bộ này có setup host, image, offline
smoke test và lệnh compile public task/candidate trong container riêng. CLI harness
hiện chưa tự chuyển sang executor đó.

## Chuẩn bị một trajectory, không gọi model

```bash
python -m harness run \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --dry-run
```

Cả năm task seed VAmPI T1–T5 đều export được. Đây là adapter export VAmPI ban đầu;
khi thêm API khác cần khai báo cách resolve Lean imports/dependency của API đó.

Một lần thử tạo một `run_id`, session, Harness home và workspace mới. Export chỉ
lấy các trường public và input của task, dependency Lean bắc cầu, cùng dependency
nguồn trong provenance. Không export trường `ground_truth`, reference proofs,
fixtures, root `VampiFormal` module hoặc cache `.lake` của repo.

Task T4 chỉ có V1 + property nên không nhận V2. T3/T5 có V2 nếu nó thuộc input
được chỉ định của task. Prompt và từng input được ghi SHA-256 để đối chiếu.

## Cấu hình endpoint và chạy

```bash
cp harness/config.example.yaml harness/config.yaml
# Sửa model/base_url/context_window theo deployment thật.
export WEBAPI_MODEL_API_KEY='your-key'
python -m harness run \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --attempts 3
```

| Deployment | `base_url` ví dụ | `model` |
|---|---|---|
| 9router | `http://localhost:20128/v1` | ID chính xác mà gateway phục vụ |
| Self-hosted | `http://127.0.0.1:8000/v1` | ID được serving engine công bố |
| Modal | `https://YOUR-APP.modal.run/v1` | ID được endpoint Modal phục vụ |

Đặt key ở biến môi trường được `api_key_env` chỉ định, hoặc thêm
`endpoint.api_key: 'your-key'` vào `harness/config.yaml` (đã được Git ignore).
`api_key_env` luôn là tên biến, ví dụ `WEBAPI_MODEL_API_KEY`, không phải key thật.
Nếu có `api_key`, loader nạp giá trị này vào biến môi trường của process, ghi đè
giá trị cũ; key không được đưa vào Settings, manifest hoặc runtime patch.
Không cần `export` khi dùng `api_key` trong YAML. Với server không yêu cầu
auth, có thể dùng giá trị không bí mật, ví dụ `local-unused`; không bỏ biến này.
Không tự thêm `/v1` trong runner: `base_url` phải đúng prefix của deployment.
Không fallback sang model khác hoặc tự đổi endpoint.

Nếu SDK báo `TRANSPORT` do timeout khi thử các địa chỉ IPv4/IPv6, có thể tăng
thời gian chờ mỗi lần kết nối từ mặc định của Node lên 2 giây trong YAML:

```yaml
endpoint:
  # Các trường model/base_url/api_key_env như cấu hình hiện tại.
  connect_attempt_timeout_ms: 2000
```

Các lệnh SDK `verify`, `run` và `harness.rq1` truyền giá trị này qua
`NODE_OPTIONS=--network-family-autoselection-attempt-timeout=2000` cho runtime.
Các Node options khác được giữ lại. Đây là timeout thử một địa chỉ mạng;
`budget.wall_seconds` vẫn giới hạn tổng thời gian chạy trajectory.

### Ollama local: Qwen3 4B

Mẫu `harness/config.ollama.example.yaml` dùng model `qwen3:4b-q4_K_M` tại
`http://localhost:11434/v1`. Harness gọi LLM từ host, nên dùng được Ollama
trên localhost khi tools chạy trong sandbox.

```bash
cp harness/config.ollama.example.yaml harness/config.yaml
.venv/bin/python -m harness chat --config harness/config.yaml --prompt 'Hello'
.venv/bin/python -m harness verify --all-tasks --config harness/config.yaml
```

Mẫu đã đặt `api_key: local-unused` để đáp ứng yêu cầu của harness; không cần
export key cho Ollama local. `api_key_env: OLLAMA_API_KEY` là tên biến môi trường.
Budget là 600 giây mỗi trajectory và tối đa 8192 output token mỗi request.
`context_window` chỉ là budget phía harness; cần cấu hình context phục vụ ở
Ollama riêng. Mẫu không gửi `reasoning_effort`.

### UIT Hacking: Qwen và output stream dạng văn bản

Copy `harness/config.uithacking.example.yaml` sang `harness/config.yaml` để dùng
`https://llm.uithacking.club/v1`, model `qwen3.5-9b`, reasoning `medium` và
giới hạn output 8192 token.
Đặt `UITHACKING_API_KEY` trong file `.env` đã được Git ignore rồi nạp vào shell:

```bash
source .venv/bin/activate
set -a
source .env
set +a

python -m harness chat --config harness/config.yaml --prompt 'What is 17 * 23?'
```

Lệnh chat gửi `stream: true`, đọc các frame SSE và nối `choices[0].delta.content`
thành văn bản. Nó không in JSON cho từng token. `delta.reasoning` và
`delta.reasoning_content` được ghép riêng, không trộn vào câu trả lời.
Để nhận **một JSON hoàn chỉnh** với `choices[0].message.content` là một chuỗi:

```bash
python -m harness chat --prompt 'What is 17 * 23?' --json
```

`--json` giữ reasoning ở `message.reasoning_content`, finish reason, usage nếu
server gửi, và các tool-call argument fragments. Nếu stream bị ngắt hoặc JSON
không hợp lệ, client báo lỗi thay vì coi response thiếu là hoàn chỉnh.

Reasoning cũng dùng output budget. API có thể dùng hết 2048 token để suy luận
và trả `finish_reason: length` với `content` rỗng. Ở chế độ văn bản, lệnh báo lỗi
rõ trường hợp này. Có thể thay budget cho riêng request, không sửa config:

```bash
python -m harness chat --prompt 'What is 17 * 23?' --max-tokens 16384
# Hoặc chọn effort thấp hơn nếu serving engine hỗ trợ:
python -m harness chat --prompt 'What is 17 * 23?' --reasoning-effort low
```

Các lệnh `harness run` và `harness.rq1` cũng dùng `endpoint.reasoning_effort`;
SDK giữ native streaming/tool loop. `response.md` là final text do SDK ghép,
còn `events.jsonl` vẫn là log event có cấu trúc. `harness chat` là kiểm tra API
trực tiếp, chưa phải chạy agent trong Docker Sandboxes.

### Modal: model `formal`

Có sẵn cấu hình cho deployment Modal phục vụ model `formal`:

```bash
source .venv/bin/activate
source harness/env.sh  # Sau khi chạy bash harness/setup-lean.sh.
cp harness/config.modal.example.yaml harness/config.yaml
# Đặt WEBAPI_MODEL_API_KEY trong .env tại root repository.
set -a
source .env
set +a
python -m harness doctor
python -m harness run \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --dry-run
```

Bỏ `--dry-run` để chạy agent thật. Loader không tự đọc `.env`; cần nạp biến môi
trường như trên trong mỗi shell mới. File mẫu chỉ chứa URL/model và tên biến
token; token thật nằm trong `.env` đã được Git ignore.

`max_output_tokens` được đặt là 2048 như request mẫu. Harness dùng native tool
loop của SDK; các tham số `temperature`, `top_p` và `stream` trong lệnh curl
không được tự động áp dụng từ cấu hình này. Có thể khai báo `reasoning_effort`
trong `endpoint` nếu deployment hỗ trợ. Giới hạn context
32768 là budget của harness, cần đối chiếu với deployment trước thực nghiệm.

SDK dùng profile `sdk-minimal`, chèn plugin chính thức `dsh-llm-pi-ai`, tạo route
`webapi-model` với protocol `openai-completions`. Route DeepSeek gốc bị tắt vì
transport của nó dùng Messages. Profile tối thiểu không mount skill discovery;
agent nhận skill qua interface của benchmark. Auto-compaction, session-title
generation và LLM retry bị tắt để tránh các lần gọi model phụ không khai báo.

## Interface skill

| Điều kiện | Bản đầu hỗ trợ |
|---|---|
| `none` | Không inject skill; CLI từ chối `--skill` |
| `static` | Inject các file instruction cố định, giữ thứ tự và snapshot/hash |
| `skillnet` | `harness/skillnet_adapter.py`: `search` (catalog công khai, đóng băng vào cache) hoặc `route` (corpus + index local); ghi trace vào manifest và `skillnet_routing.jsonl` |

```bash
python -m harness run \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --skill-mode static --skill /path/to/approved-skill/SKILL.md \
  --dry-run
```

Static mode hiện chỉ inject nội dung instruction; chưa đóng gói script/resource
của skill hoặc thực hiện retrieval. Corpus được người chạy chuẩn bị; runner
chưa tự đánh giá contamination của nội dung skill.

Repo có sẵn [skill Web API → Lean](../skills/webapi-lean-method/SKILL.md) áp dụng
dependency modeling → contracts → state properties → prove/check/repair theo
phạm vi từng task. Xem [hướng dẫn phương pháp](../docs/lean-method.md) để chạy,
phân biệt phản ví dụ với proof failure và chọn hướng nâng cấp controller.

```bash
python -m harness run \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --skill-mode static --skill skills/webapi-lean-method/SKILL.md \
  --dry-run
```

`SkillProvider.select(public_task) -> list[Skill]` là interface chung. Có thể nối
SkillNet bằng Python, sau khi adapter thực sự được triển khai:

```python
from pathlib import Path
from harness.config import load_settings
from harness.runner import DeepSeekRunner, prepare
from harness.skills import SkillNetSkills

# route_with_skillnet là adapter của experiment, trả list[harness.interfaces.Skill].
# Adapter phải ghi nhận corpus/index snapshot, selection trace và routing cost.
settings = load_settings(Path("harness/config.yaml"))
provider = SkillNetSkills(route_with_skillnet)
prepared = prepare(Path("benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json"), settings, provider)
result = DeepSeekRunner().run(prepared, settings)
```

Cài: `pip install -r harness/requirements-skillnet.txt`. Có hai phương thức chọn skill
(`--skillnet-method`, mặc định `search`):

**search** (catalog công khai, không cần khóa API): `SkillNetClient.search` rồi `download`.
Kết quả tìm và skill đã tải được đóng băng trong `--skillnet-cache`, nên chạy lại sẽ
phát lại đúng lựa chọn cũ, không gọi mạng. Skill chứa từ khóa cấm (tên benchmark,
tên định lý đáp án) bị loại và ghi vào trace (`rejected`).

```bash
python -m harness run --task <task.json> --skill-mode skillnet \
  --skillnet-cache <cache_dir> --skillnet-k 3 --dry-run
```

**route** (corpus local, cần khóa LLM/embedding/explorer theo README SkillNet):

```bash
skillnet analyze <corpus_dir> --output-dir <index_dir>   # một lần, rồi đóng băng
python -m harness run --task <task.json> --skill-mode skillnet --skillnet-method route \
  --skillnet-corpus <corpus_dir> --skillnet-index <index_dir> --skillnet-k 3 --dry-run
```

Không có fallback sang static retrieval: lỗi routing thì dừng. Mỗi lượt ghi trace
vào manifest (`skill_routing`) và `skillnet_routing.jsonl`. Cả hai phương thức mới
được kiểm thử với client giả; chưa chạy `download`/`route` thật.
Protocol thích nghi v1→v2, cập nhật skill và tính budget cho routing/adaptation
chưa được triển khai trong bản interface này.

## Budget và vòng lặp

- `wall_seconds`: deadline cho **toàn bộ trajectory**, tính cả khởi động SDK.
  Parent giám sát worker; khi timeout dừng process group trên POSIX và ghi
  `timed_out`. Windows hiện chỉ dừng worker process.
- `max_output_tokens`: cap output **mỗi lần gọi model**, truyền qua SDK. Đây
  không phải cap tổng token input/output của trajectory; reasoning phụ thuộc
  serving engine/model.
- `--attempts`: tạo các trajectory độc lập với context mới, mỗi trajectory có
  cùng budget. Tổng ngân sách có thể tăng theo số attempts.

DeepSeek Harness quản lý native agent/tool loop. Agent được hướng dẫn dùng Lean
diagnostics để sửa code. Chưa có bộ đếm repair `r`, aggregate token cap, LLM
reviewer hay vòng evaluator–repair độc lập ở bên ngoài runtime.

## Artifacts và aggregation

### Pilot RQ1 có chấm độc lập

```bash
python -m harness.rq1 --config harness/config.yaml --attempts 1 --max-repairs 2
```

Pilot hiện chỉ chạy seed `T3_proof_bola_001` cho `none` và `static`; chưa chấm
toàn bộ T1–T5 hoặc giả lập SkillNet. Mỗi attempt có session mới, budget wall-clock
theo config và tối đa `r` lần sửa sau khi bộ chấm từ chối final submission.
Các lần agent tự gọi Lean trong native tool loop không tính là outer repair.

Mỗi submission được compile và audit trên bản public input sạch. Auditor kiểm
tra dependency axioms và type của theorem phải definitionally equal với
`PasswordOwnerOnly V2.handleUpdatePassword`, không chỉ kiểm tên declaration.
Input bị agent sửa làm attempt không đạt. Evaluator không dùng reference proof.

`results/raw_outputs/rq1/<experiment>/report.json` chứa ba metrics RQ1:
task-level Pass@k quan sát được (`k = attempts`), Δ theo điểm phần trăm so với
`none`, và trung bình outer repair của các attempt giải được. Với một seed,
Pass@k chỉ nhận 0 hoặc 1 và không đại diện toàn benchmark. Không có bài giải
được thì mean repair là `null`, không phải 0. Lỗi hạ tầng là `null`, không bị
đánh đồng với model giải sai; hết budget của attempt đang chạy là thất bại.
SkillNet và Δ không đủ dữ liệu cũng để `null`.

Artifact mỗi run thêm `response-<round>.md`, `evaluations.json`, và
`evaluation/round-<index>/` chứa input sạch/candidate/diagnostics. Đây là pilot
chức năng; giới hạn OS isolation của runner bên dưới vẫn áp dụng.

Mặc định: `results/raw_outputs/harness/run-<uuid>/` (Git ignore).

| Artifact | Nội dung |
|---|---|
| `manifest.json` | Task/model/config, phiên bản SDK/runtime, git revision/dirty, input và skill hashes |
| `workspace/` | Task public, input/dependency, cấu hình Lake, file agent tạo |
| `prompt.md`, `skills/` | Prompt và instruction skill đã snapshot |
| `runtime.patch.yaml` | Cấu hình runtime, endpoint và tên biến môi trường chứa key |
| `events.jsonl` | Notification/event stream từ SDK, flush trong lúc chạy |
| `worker.log` | Diagnostics runtime/worker |
| `response.md` | Final response của agent |
| `submission.lean` | Lean block cuối trong final response, nếu có |
| `summary.json` | Execution status, wall time, event count, input bị sửa |
| `dsh-home/` | Profile/session persistence riêng cho trajectory |

Key không được serialize vào manifest/runtime patch/argv. Known key được che khỏi
events, final response và worker diagnostics. Không commit run artifacts; chúng
có thể chứa source/prompt/candidate.

```bash
python -m harness aggregate results/raw_outputs/harness
```

Aggregation hiện nhóm theo `model × skill_mode × task_type` và đếm trạng thái
thực thi. `completed` nghĩa là runtime kết thúc bình thường, không có nghĩa giải
đúng task. `solved` luôn là `null` cho đến khi có evaluator độc lập; chưa tính
Pass@k/Δ/transfer từ dữ liệu này. File `submission.lean` chưa được tự động chấm.

Workspace riêng là cơ chế đóng gói input, **chưa phải OS/container isolation**.
Profile đặt `workspace-write`, nhưng bản đầu chưa ngăn mọi đường đọc filesystem,
network, hoặc metaprogramming của candidate. Cần thêm isolation và evaluator
trước thực nghiệm chính thức. Không đưa cả repo/reference answers vào container
agent khi bổ sung bước đó.

## Kiểm thử

```bash
python -m unittest discover -s harness/tests -v
RUN_DSH_INTEGRATION=1 python -m unittest discover -s harness/tests -v
```

Integration test chạy **SDK và bundled runtime thật**, với HTTP endpoint giả lập
trên localhost. Nó kiểm tra custom model ID, OpenAI request/output cap, native
bash tool loop, artifacts và credential redaction; không gọi model bên ngoài.
Code Lean trong test chỉ là fixture, không phải dataset hay kết quả benchmark.
CI có job riêng chạy bộ test này.

## Tài liệu upstream

- [Python SDK](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk/README.md)
- [Multi-provider adapter](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/llm/llm-pi-ai/README.md)
- [Runtime wheel](https://github.com/deepseek-ai/deepseek-harness/blob/master/python/sdk-runtime/README.md)
