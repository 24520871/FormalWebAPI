# Dịch VAmPI theo từng endpoint

Kiểm tra toàn bộ metadata và file đầu vào trước khi gọi model (không cần API key):

```bash
/home/agent/formalwebapi-venv/bin/python -m harness.translate --check-tasks
```

Lệnh dịch cũng tự kiểm tra **tất cả endpoint được chọn** trước khi tạo run
hoặc gọi model. Điều này chỉ phát hiện lỗi cấu hình/đầu vào, không chứng minh
bản dịch Lean đúng hành vi.

Trong `sbx` (không chạy mã Lean do model sinh ngoài sandbox), từ thư mục repo:

```bash
/home/agent/formalwebapi-venv/bin/python -m harness.translate \
  --config harness/config.qwen4.yaml \
  --only user_list,user_me \
  --instruction-file harness/prompts/translate_one_endpoint.md \
  --repairs 4 \
  --out results/raw_outputs/vampi_translate
```

Mỗi lần gọi tạo một thư mục mới, ví dụ:

```text
results/raw_outputs/vampi_translate/
├── run-20261216T010203000000Z-a1b2c3d4/
│   ├── user_list/Impl.lean
│   ├── user_list/log.json
│   ├── user_list/rounds/round-000.lean
│   ├── user_me/Impl.lean
│   ├── user_me/log.json
│   └── summary.jsonl
└── run-20261216T010501000000Z-e5f6a7b8/
    └── ...
```

`--out` là **thư mục gốc**, không phải thư mục của một lần chạy. Các kết quả cũ
(kể cả `pilot-home-2/`) được giữ nguyên. Mỗi `rounds/` lưu bản Lean sau từng
lần model trả lời; `Impl.lean` là bản cuối của endpoint trong lần chạy đó.
`ok=true` chỉ có nghĩa là biên dịch Lean qua, **không phải** kiểm tra đối chiếu
với VAmPI thật.
