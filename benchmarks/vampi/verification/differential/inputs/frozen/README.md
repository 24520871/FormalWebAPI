# Bộ held-out của VAmPI: đọc file này trước khi đụng vào thư mục

Thư mục này chứa input dùng để **chấm điểm cuối** các bản dịch Lean do LLM sinh ra. Giải thích đầy đủ: [docs/heldout.md](../../../../../../docs/heldout.md).

## Đang ở bước nào

Nhìn vào các file trong thư mục này:

| Có gì | Trạng thái | Việc tiếp theo |
|---|---|---|
| Không có `*.jsonl` | Chưa có bộ held-out | Viết bộ sinh: docs/heldout.md, mục 4 |
| Có `*.jsonl`, không có `MANIFEST.json` | Đã sinh, chưa đóng băng | Kiểm tra rồi đóng băng: mục 5 |
| Có `MANIFEST.json` | Đã đóng băng, **không được sửa** | Chấm điểm: mục 6 |

## Quy tắc cho người và agent

1. Có `MANIFEST.json` thì không sửa, thêm, xóa hay sinh lại `*.jsonl`, kể cả khi thấy một case sai. Ghi lại case đó trong báo cáo.
2. Không đưa nội dung ở đây vào prompt, feedback hay ví dụ cho model dịch. Không dùng để sửa hoặc chọn bản dịch.
3. Đang viết bộ sinh thì chỉ đọc các file trong bảng "What you may read" của [BRIEF.md](../../handoff/BRIEF.md). Đã đọc bản dịch Lean
   hoặc `results/` thì không được viết: báo lại cho người dùng.
4. Đang sửa prompt, phương pháp hay bản dịch thì không mở các file `*.jsonl` ở đây.
