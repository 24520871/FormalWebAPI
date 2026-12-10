# SDK ReAct trong sandbox sạch

Host chạy DeepSeek Harness SDK và ReAct, giữ API key và gọi endpoint LLM.
Guest chỉ chạy action và Lean; không cần SDK hoặc quyền mạng tới LLM.

```text
Host: SDK/ReAct + LLM + quản lý budget/artifacts
  ├── Agent sandbox mới: public inputs → Candidate.lean
  └── Evaluator sandbox mới: input gốc + candidate → diagnostics/report
        Cả hai: offline, không host mount, input/toolchain read-only
```

## Chuẩn bị

Cần `sbx`, `.venv` đã cài `harness/requirements.txt` trên host và image khớp
`sandbox/runtime-lock.json` trong local image store. Image hiện pin theo SHA-256,
Lean 4.15.0; không dùng tag mutable hay tự tải image lúc chạy benchmark.

Image phải có Python 3, sudo không tương tác, bwrap hỗ trợ user/PID/network
namespace và bounded tmpfs; guest phải hỗ trợ cgroup v2 với pids/memory/cgroup.kill.
`provision.sh` là script chuẩn bị image, cần chạy lúc build image có mạng, trước
khi snapshot. Nó không chạy trong attempt. Nếu thiếu bất kỳ cơ chế nào, runner
dừng thay vì fallback sang shell ít hạn chế hơn.

Nếu cần nạp lại archive local, chạy `make setup`. `sandbox/templates/` là backup
image đã ignore, không đưa vào Git. `sandbox/wheelhouse/` là cache tùy chọn cho
SDK trên host; không phải dependency của guest. Không xóa image/template còn
được runtime lock tham chiếu.

## Chạy trên host

```bash
source .venv/bin/activate
set -a
source .env
set +a
python -m harness verify --all-tasks --config harness/config.yaml
```

Trong terminal tương tác, runner tự mở TUI hiển thị reasoning API/rationale,
action, observation, evaluator và cleanup. Dùng `--tui on` để yêu cầu TUI hoặc
`--tui off` để tắt; không có TTY thì fallback sang progress log. `q`/Ctrl-C dừng
run qua cùng cơ chế hủy sandbox. Xem phần TUI trong `harness/README.md`.

Để chạy một seed, thay `--all-tasks` bằng `--task <task.json>`. LLM endpoint,
model và budget dùng cấu hình hiện có; không ghi credential vào file versioned.

Không chuẩn bị hay truyền tên sandbox lâu dài. Runner tự tạo hai sandbox tên
`fwa-<run-uuid>-agent` và `fwa-<run-uuid>-eval`, với `--deny-network '**'`,
`--skills off`, `--static-mcp none`, không host mount và không publish port.
Nó kiểm image digest và scoped network deny trước khi gửi task. Sandbox cũ
`formalwebapi` không được sử dụng hoặc tự sửa policy.

## Các giới hạn được cưỡng chế

| Tài nguyên/ranh giới | Mặc định |
|---|---|
| CPU/RAM mỗi sandbox | 2 CPU, 2048 MiB |
| Workspace tmpfs | 256 MiB |
| Tmpfs `/tmp` mỗi lệnh | 64 MiB |
| Kích thước mỗi file | 8 MiB |
| PID mỗi lệnh | 128, cgroup riêng |
| Export artifacts | Tối đa 16 MiB và 2048 file |
| Input và toolchain | Read-only bind mounts |
| Quyền code do agent sinh | UID 65534, capabilities bị bỏ, no-new-privileges |
| Network | Scoped deny TCP/UDP + network namespace riêng |
| Host access | Không mount, không MCP, không Docker socket |

Trusted RPC chạy với root trong guest để cấu hình namespace/cgroup/mount. Mọi
shell command do model yêu cầu chạy bên trong bwrap với filesystem tối thiểu;
không nhìn thấy guest management state. Chỉ `/work` và `/tmp` được ghi.
Public input được mount read-only theo top-level path, nên shell cũng không sửa,
xóa hay thay thế chúng được. Các thư mục con đã cung cấp không phải nơi agent
viết patch: bài nộp đặt trong `Candidate.lean` hoặc output mới theo task contract.

Sau mỗi lệnh, runner kill cả cgroup, gồm cả process đã setsid. Sau mỗi attempt,
controller hủy cả hai sandbox dù thành công, lỗi, timeout hoặc Ctrl-C. Cleanup
chỉ tác động đến tên/ID do run đó tạo. File `sandbox-lifecycle.json` ghi kết quả;
cleanup lỗi được báo ra thay vì coi là đã dọn xong.

## Thu artifacts và phục hồi

Artifacts được giữ trên host ở `results/raw_outputs/verification/run-*/` trước
khi sandbox bị hủy. Dữ liệu thí nghiệm không bị xóa tự động. Nếu host bị tắt đột
ngột hoặc process quản lý bị SIGKILL, chạy:

```bash
python -m harness sandbox-cleanup --run results/raw_outputs/verification/run-<uuid>
```

Lệnh đối chiếu tên và ID trong lifecycle, không xóa sandbox khác. Không dùng
`sbx rm --all` để dọn benchmark.

## Giới hạn của kết quả

T3 có thể nhận `verified` theo kernel/dependency/task-statement gates hiện có.
T1/T2/T4/T5 vẫn cần semantic review. Cô lập OS và mount read-only không chứng minh
rằng Lean frontend/receipt protocol chống mọi candidate metaprogramming độc hại;
không coi các integration test chức năng là chứng nhận chống gian lận proof.
