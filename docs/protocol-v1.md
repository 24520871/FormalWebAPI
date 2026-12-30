# Prompt protocol v1 — khóa prompt gốc T1 (30/12/2026)

## 1. Quyết định

- **Khóa nguyên văn prompt T1 hiện tại** làm **protocol v1**; không viết lại nội dung prompt lúc này.
- Các run mới dùng protocol v1. Các run cũ được giữ nguyên làm **legacy/pilot**, không trộn vào cùng
  bảng trung bình chính thức nếu cấu hình khác.
- Mọi thay đổi nội dung prompt sau này phải tạo **protocol v2** với hash mới; không sửa lặng lẽ protocol v1.
- Protocol v1 khóa **prompt gốc**; các tham số gọi model (model ID, temperature, max_tokens,
  `reasoning_effort`, ngân sách gọi model, dev set) vẫn phải được ghi trong manifest của từng run và phải
  khớp khi đặt các run cạnh nhau trong cùng một so sánh.

## 2. Prompt VAmPI (4 phương pháp)

Nguồn duy nhất: `harness/translate.py`.

- `SYSTEM`: hướng dẫn dịch một handler Flask Python sang Lean 4, giữ nguyên lỗi/hành vi; file header và
  `end` do harness sinh.
- `build_prompt(task)`: ghép handler, source phụ thuộc, OpenAPI slice, database schema và thư viện Lean
  dùng chung.
- `initial_messages(task)` trả về đúng `[system, user]` dùng chung cho cả 4 phương pháp, trước mọi
  feedback riêng của từng phương pháp.

**Định nghĩa hash:**

- `system_sha256` = SHA-256 của `SYSTEM` mã hóa UTF-8.
- `prompt_sha256(task)` = SHA-256 của `initial_messages(task)` được tuần tự hóa thành JSON chuẩn:
  `json.dumps(messages, ensure_ascii=False, separators=(",", ":"))`, mã hóa UTF-8.
- Hash này chỉ tính **prompt gốc** (system + task), không tính câu trả lời cũ hay feedback của từng vòng.

Giá trị hiện tại:

- `system_sha256`: `ecd7746b60a99f2423a5f1f91b90b38c32c69010fe47f750d64cc0099140006f`

| Endpoint | `prompt_sha256` |
| --- | --- |
| `auth_login` | `c0953691c0780262fe55481b26cd868eef341c702fb05f1e64658fa06e7e6d14` |
| `auth_register` | `4b6114f53cf0603efbbc6fbd759fdef75092f0b3c8033bc2e649870e5e5ec1a2` |
| `book_create` | `5a22e7a0e25a63c305318e770402f3020d355e9721dfc50a058f1f0c036e67f3` |
| `book_get_details` | `32b6375e8e23dd23d3cc87da218d14c66f30d9de6a1add97a59dd31cabc03bcd` |
| `book_list` | `9fc2fd015fc80eb97334f3d8c89e88a83c39f614734d1854875711daa9757fdb` |
| `database_populate` | `b4ef5a85f7f68662ef727b49ade8b05dc1defb264513de2d5efdce9c76d6195d` |
| `home` | `f1f0a6e86bb110602398875b6c335690d6f1a30021c9b6651785af799ec28283` |
| `user_debug` | `f987a964c6f85ea9a2c99db395b24ab9c0cbe2a7d7ac7f1139fe2948adcf0678` |
| `user_delete` | `9abd20178360f8d5b5fc649c1f856818b69cfa3324397652821deb68d3d6c13d` |
| `user_get_details` | `e96dfe4261b858e1e2f865219cb99f41e5c3daad21a4ec61b2fc58ef158aed8b` |
| `user_list` | `ed9c316437aef3647914ceda568108ec37b07c293d3b249928f9cf2f0c2746df` |
| `user_me` | `e630807c9d780c1e949a9a7118457b8e4f75357bda03ab8c2c2ff25757562404` |
| `user_update_email` | `5aeb34626847c7f2c76bfac676222d394937af5be88fea7fae7ebd8224ebe9b1` |
| `user_update_password` | `ae66fa882b0a84910d7a964fe3efb8dcfc063b8e349924b3f3bb0810508f03da` |

Đã đối chiếu: base messages của Direct Run 1–3 và Compiler Run 1–3 (14/14 endpoint mỗi run) khớp current
hash này; các file `messages.json` hiện có của Semantic Run 1 cũng khớp.

## 3. Prompt WFD

- Template đang dùng cho protocol v1:
  `benchmarks/wfd/prompts/impl_translator_t1_compact.md`
- SHA-256:
  `8155282b420b04d2642d225dd02ef46af3d057955ef73441fa81421a1ef2cf83`
- `harness/translate_wfd.py` đọc template này và ghi `prompt` + `prompt_sha256` (hash template) vào
  manifest của sample.
- Template cũ `benchmarks/wfd/prompts/impl_translator_v2.md` (SHA-256
  `8e97d67517128955dd5cb284786fa1435dcea4a2641b526a8ca43b4b6d293643`) đã dùng ở Compiler Run 1 cho
  `spring-rest-example` với `max_tokens=16384`; **không thuộc protocol v1**, chỉ giữ làm legacy.
- WFD hiện mới có Direct Generation và Compiler Feedback; khi bổ sung Semantic/Repeated cho WFD, phải
  dùng template compact này và ghi `prompt_sha256` theo cùng quy ước.

## 4. Ghi `prompt_sha256` vào manifest cho 4 phương pháp VAmPI

Các trường chung trong manifest của mỗi run mới:

```json
{
  "protocol": "v1",
  "prompt_source": "harness/translate.py: SYSTEM + build_prompt(task)",
  "system_sha256": "...",
  "prompt_sha256": {
    "home": "...",
    "user_me": "..."
  }
}
```

| Phương pháp | Nơi ghi manifest | Ghi chú |
| --- | --- | --- |
| Direct Generation | `harness/translate.py` (`--repairs 0`) ghi `manifest.json` ở thư mục run | Mỗi `log.json`/`summary.jsonl` của endpoint cũng có `prompt_sha256` |
| Compiler Feedback | `harness/translate.py` (`--repairs > 0`) ghi `manifest.json` | Mỗi `log.json`/`summary.jsonl` của endpoint cũng có `prompt_sha256` |
| Compiler + Semantic Feedback | `harness/verify.py` ghi `manifest.json`; `results.json` cũng chứa cùng thông tin | Các `round_<n>/<endpoint>/log.json` do `translate` ghi có `prompt_sha256` |
| Repeated Generation | `harness/repeat.py` ghi `manifest.json` | Mỗi `sample_<n>/<endpoint>/log.json` có `prompt_sha256` |

Mỗi manifest còn ghi model, temperature, max_tokens, `reasoning_effort`, config và danh sách endpoint để
đối chiếu khi so sánh các run.

Các package kết quả cũ **không bị sửa hồi tố**; thiếu trường `prompt_sha256` trong manifest cũ là một lý do
nữa để chỉ dùng chúng làm legacy hoặc tái tạo manifest khi đóng gói official.

## 5. Khác biệt lịch sử cần nhớ

- Compiler Run 1 VAmPI: cùng prompt gốc nhưng thiếu `reasoning_effort="off"` → completion token cao bất
  thường, 5 lần gọi bị cắt vì `finish_reason=length`; phải chạy lại hoặc tách khỏi trung bình chính thức.
- Compiler Run 1 WFD `spring-rest-example`: dùng template v2 và `max_tokens=16384`, không dùng compact
  như các run còn lại.
- Semantic Run 1 VAmPI dùng bộ dev riêng và ngân sách gọi khác chuẩn; cần chạy lại/bổ sung lượt trước khi
  đưa vào bảng official.
- Repeated Run 1–2 thiếu raw log `messages.json` trong package kết quả; hash prompt có thể tính lại từ
  code/task nhưng muốn audit đầy đủ phải chạy mới với log đầy đủ.

## 6. Kiểm tra và bảo trì

- Hash được ghi tự động bởi `prompt_meta()` trong `harness/translate.py`; test ở
  `harness/tests/test_translate.py` (`PromptHashTest`).
- Khi đóng gói một run mới, kiểm tra `manifest.json` có `protocol`, `system_sha256`, `prompt_sha256` cho
  mọi endpoint và khớp với `log.json` tương ứng.
- Không đưa input `inputs/frozen/` vào prompt, feedback hay bước chọn bản dịch.
- PASS trên test hành vi không phải chứng minh hình thức.
