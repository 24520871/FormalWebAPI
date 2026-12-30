# Compiler Feedback Run 1 rerun (VAmPI, 30/12/2026)

Chạy lại **Compiler Feedback Run 1** trên VAmPI với cấu hình chuẩn
(`harness/config.qwen4.yaml`, `qwen4-35b-a3b-agx`, temperature 0.2, max_tokens 16384,
`reasoning_effort="off"`, `--repairs 2`) để thay thế lần chạy cũ bị thiếu `reasoning_effort=off`.

- Run directory: `vampi/compiler-feedback-r2-rerun1-20261230T080350Z/`
- Kết quả compile + chữ ký: **14/14 PASS** (16 lượt gọi model, 155.326 prompt token, 3.897 completion token).
- `book_create` bị lỗi DNS tạm thời ở lần chạy đầu và được chạy bù; manifest ghi
  `retried_endpoints: ["book_create"]`.
- Manifest protocol v1 có `protocol`, `prompt_source`, `system_sha256`, `prompt_sha256` cho 14 endpoint.
- Điểm hành vi held-out/dev: xem `results/heldout_compiler_rerun1/`.
- Lần chạy cũ ở `results/compiler_feedback_run_1/` vẫn được giữ nguyên để đối chiếu.
