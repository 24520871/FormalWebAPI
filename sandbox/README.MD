# Chạy LLM trong Docker Sandbox (Kali Linux)

`sandbox/wheelhouse/` và `sandbox/templates/` là artifact local, không lưu trong
Git. Khi cần chuẩn bị wheel để cài offline, chạy từ root repository bằng Python
đúng phiên bản và nền tảng của sandbox đích:

```bash
python -m pip download -r sandbox/requirements-harness.txt -d sandbox/wheelhouse
```

Hướng dẫn này chạy **harness ReAct** trong Docker Sandboxes (`sbx`), không chạy
`chat.py`. LLM ở endpoint HTTPS; chỉ client, công cụ và mã Lean chạy trong
sandbox. Để chạy benchmark qua DeepSeek SDK (`python -m harness run`), xem
`harness/README.md` thay vì gộp kết quả SDK và ReAct.

## 1. Điều kiện trước khi chạy

- Linux có `/dev/kvm` và tài khoản có quyền truy cập thiết bị đó. Nếu Kali nằm
  trong VMware, phải bật nested virtualization ở máy chủ VMware.
- Đã cài `sbx`, đăng nhập bằng `sbx login`, và có template
  `formalwebapi-v1.0.0.tar` cùng file `.sha256` tương ứng.
- Đủ chỗ trống cho image, sandbox và kết quả. VM thử nghiệm dùng sandbox
  **2 GiB RAM**; `sandbox/sbxenv.yaml` trong repo mặc định **4 GiB** và
  **không mount workspace**, nên không dùng nguyên file đó cho các lệnh bên dưới.

Từ terminal **Kali, ngoài sandbox**, kiểm tra và nạp template (đổi đường dẫn
archive nếu cần):

```bash
ls -l /dev/kvm
sbx version
sbx login
cd ~/Downloads
sha256sum -c formalwebapi-v1.0.0.tar.sha256
sbx template load formalwebapi-v1.0.0.tar
```

`sbx` có image store riêng: `docker load` không thay thế `sbx template load`.
Kiểm tra image với `sbx template ls`.

## 2. Cấu hình sandbox cho repo local

Đặt **file môi trường ngoài repo được mount** để agent không sửa được file
điều khiển các lần chạy sau. Ví dụ repo nằm ở `~/FormalWebAPI`, tạo
`~/FormalWebAPI.sbxenv.yaml`:

```yaml
schemaVersion: "1"
name: formalwebapi
agent: shell
workspace: ./FormalWebAPI

sandboxOptions:
  template: formalwebapi:v1.0.0
  pullPolicy: never
  cpus: 2
  memory: 2g
  skills: "off"
  gpu: false
  fuse: false
  display: false
  writableEnvFiles: false

env:
  PYTHONUNBUFFERED: "1"
  PROJECT_NAME: FormalWebAPI
```

`workspace` ở đây là **cả repo, mount read-write**; đây chỉ là cấu hình thử
nghiệm, chưa cô lập proof tham khảo/evaluator khỏi agent. Không đưa API key
thật vào file YAML.

Trên host Kali:

```bash
sbx env plan ~/FormalWebAPI.sbxenv.yaml
sbx env create ~/FormalWebAPI.sbxenv.yaml
sbx ls
```

Xem kỹ workspace và các mục trong plan trước khi chấp thuận. Khi `sbx` yêu
cầu khởi tạo network policy lần đầu, có thể chọn `sbx policy init deny-all`.
Đây là **chính sách toàn cục cho các sandbox local**; chỉ cho phép endpoint
cần dùng ở bước tiếp theo.

## 3. Cho phép đúng endpoint và cấp key qua proxy

Ví dụ endpoint `https://llm.uithacking.club/v1`. Nếu dùng nhà cung cấp khác,
thay **host** ở cả policy lẫn secret. Trên **host Kali**:

```bash
sbx policy allow network llm.uithacking.club:443 --sandbox formalwebapi
sbx policy check network --sandbox formalwebapi llm.uithacking.club:443
```

Tạo **key mới** tại nhà cung cấp trước; không dùng key từng ghi cứng trong
`/home/seno/apik/chat.py`. Nhập key qua prompt, không dán vào lệnh hoặc repo:

```bash
bash -c 'read -r -s -p "New API key: " KEY; printf "\n"; printf %s "$KEY" | sbx secret set-custom --sandbox formalwebapi --host llm.uithacking.club --env WEBAPI_MODEL_API_KEY --header Authorization --value-stdin'
```

Lệnh in ra `Generated placeholder: sbx-cs-...`. **Đó không phải key thật.**
Thêm chính giá trị placeholder vừa nhận vào phần `env:` của file
`~/FormalWebAPI.sbxenv.yaml` (file này ở ngoài repo):

```yaml
  WEBAPI_MODEL_API_KEY: sbx-cs-EXAMPLE
```

Thay **toàn bộ** `sbx-cs-EXAMPLE` bằng chuỗi `Generated placeholder` CLI
vừa in, không thêm một tiền tố `sbx-cs-` nữa. Không viết nguyên key vào YAML,
shell history, log hoặc `harness/config.yaml`.
Áp dụng thay đổi bằng `sbx env run ~/FormalWebAPI.sbxenv.yaml --detach` sau
khi xem/duyệt plan. Nếu đang ở một shell sandbox cũ, `exit` rồi vào lại để
nhận biến môi trường mới. Có thể kiểm tra **không in giá trị**:

```bash
sbx env exec ~/FormalWebAPI.sbxenv.yaml -- bash -lc \
  'test -n "$WEBAPI_MODEL_API_KEY" && echo placeholder_present'
```

Nếu nhà cung cấp thu hồi/đổi key, chạy lại `sbx secret set-custom` với key
mới; không dùng key cũ từng để plaintext trong `chat.py`.

## 4. Cấu hình model và chạy agent

Tạo `harness/config.yaml` từ `harness/config.example.yaml` trong repo; file
này được Git ignore. Ví dụ **không chứa secret**:

```yaml
endpoint:
  model: qwen3.5-9b
  base_url: https://llm.uithacking.club/v1
  api_key_env: WEBAPI_MODEL_API_KEY
  context_window: 32768

budget:
  wall_seconds: 900
  max_output_tokens: 4096

output_dir: results/raw_outputs/react
```

Đặt `model` thành **ID thực tế** do `/v1/models` công bố. Chỉ dùng `auto`
cho lượt thử khi endpoint công bố đúng **một** model; ReAct sẽ báo lỗi nếu
có nhiều model. `base_url` là prefix `/v1`, không thêm `/chat/completions`.
`budget.max_output_tokens` là trần output mỗi lần gọi của cả runner SDK
và ReAct; không tăng context thực của server.

Mở shell sandbox từ **host Kali**:

```bash
sbx env run ~/FormalWebAPI.sbxenv.yaml
```

Trong shell sandbox (workspace là repo đã mount):

```bash
pwd
lean --version                 # phải là 4.15.0
lake build
/home/agent/formalwebapi-venv/bin/python -m harness agent \
  --config harness/config.yaml \
  --task benchmarks/vampi/benchmark_tasks/T3_proof_generation/task_proof_bola_001.json \
  --skill-mode none \
  --max-steps 40 --max-rounds 3 --max-model-retries 2
```

Ví dụ cho tối đa 3 khối × 40 bước **trong cùng một lượt**, không reset
workspace; mỗi bước được retry thêm tối đa 2 lần nếu model trả rỗng hoặc
JSON sai. Tổng thời gian vẫn bị giới hạn bởi `budget.wall_seconds`.
Nếu process đã dừng, lệnh mới tạo run khác, **không** resume từ log.

Venv `/home/agent/formalwebapi-venv` được cài **riêng trong sandbox** từ
`harness/requirements.txt`; nếu sandbox mới chưa có venv này, cần cài các
dependency Python trước. Mạng sandbox có thể đang `deny-all`, nên không thể
`pip install` từ PyPI nếu chưa cấp quyền; đừng mở toàn bộ Internet chỉ để
cài dependency. Agent hỏi `[y/N]` trước mỗi `run_command`: đọc kỹ rồi mới
duyệt. Chạy trong terminal tương tác, không chạy ReAct bằng
`sbx env exec --no-input`.

Mỗi lượt tạo `results/raw_outputs/react/run-<id>/` (Git ignored):

- `workspace/Candidate.lean`: bài nộp nếu agent đã viết;
- `react-events.jsonl`: các bước Think/Action/Observation;
- `manifest.json`, `summary.json`: model, trạng thái và metadata.

CLI không chấp nhận `finish` nếu thiếu `Candidate.lean` (T4/T5 còn có file
bổ sung). Nó sẽ yêu cầu agent làm tiếp trong cùng lượt, nhưng **chỉ kiểm tra
sự hiện diện** với T2–T5; không xác nhận bài giải đúng. Vẫn phải chạy evaluator.
Riêng T1, `finish` còn yêu cầu bạn chấp thuận preflight công khai: biên dịch
Candidate và thử ba hành vi cơ bản. Stub trả `{}` sẽ bị từ chối và model có
thể sửa trong cùng run. `submitted` luôn có `solved: null`; vẫn phải chạy
evaluator độc lập để so trace Python. Không dùng các run pilot này để chấm
kín vì sandbox hiện vẫn mount toàn repository.

`max_steps`, `invalid_decision` hoặc `failed` **không** phải giải được bài.
`solved: null` nghĩa là chưa chấm. Nếu model dùng hết output token cho
reasoning hoặc không trả JSON action hợp lệ, **đừng đặt reasoning sát
trần output thực của server**; giảm reasoning và xem lỗi response/provider
trước khi chạy lại.
Mỗi lượt mới tiêu thụ thêm token API.

## 5. Chấm độc lập sau khi có bài nộp

Vẫn trong sandbox, **sau khi** `Candidate.lean` đã được tạo:

```bash
/home/agent/formalwebapi-venv/bin/python -m harness.evaluate \
  --run results/raw_outputs/react/run-<id>
```

Kết quả ở `run-<id>/independent-evaluation.json`; dữ liệu kiểm tra ở
`run-<id>/independent-evaluation/`. Chỉ T3 có thể được máy tự đánh dấu
`verified`; T1/T2/T4/T5 còn cần review ngữ nghĩa.

**Giới hạn an toàn:** `skills: "off"` và `--skill-mode none` không xóa file
`skills/` khỏi repo mount. Agent có `run_command` vẫn có thể đọc/sửa repo,
proof tham khảo, tests và evaluator nếu bạn duyệt lệnh; agent và evaluator
đang ở cùng một sandbox. Do đó đây là môi trường **pilot**, chưa phải quy
trình benchmark kín/độc lập. Cần tách workspace agent khỏi proof/evaluator
và dùng sandbox khác để chấm chính thức. `harness/react.py` hiện còn ghi
chuỗi `isolation: none` vào manifest theo code mặc định; đừng dùng trường
đó để chứng nhận mức cô lập thực tế của sandbox.
