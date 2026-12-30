# Compiler Feedback trên bộ held-out (VAmPI, 29/12/2026)

Chấm hành vi 3 lượt Compiler Feedback đã có (`qwen4-35b-a3b-agx`) trên bộ dev và bộ held-out bằng cùng verifier. Không gọi model, không dịch lại.
Bộ held-out ở commit `9edaf39`. Cách tính và cách đọc: `docs/heldout.md`. PASS không phải chứng minh hình thức.

```bash
python -m harness.heldout score --only compiler-1,compiler-2,compiler-3 --out results/heldout_compiler
```

## Kết quả

Cả 3 lượt đều compile và đúng chữ ký 14/14 endpoint.

| Lượt | Đúng hết dev | Đúng hết held-out | Pass rate dev | Pass rate held-out | Gap (điểm %) |
| --- | ---: | ---: | ---: | ---: | ---: |
| compiler-1 | 12/14 | 11/14 | 91.2% | 90.2% | +1.0 |
| compiler-2 | 8/14 | 7/14 | 84.1% | 81.1% | +3.0 |
| compiler-3 | 10/14 | 9/14 | 91.1% | 89.0% | +2.2 |
| Trung bình lượt 2, 3 | | | 87.6% | 85.0% | +2.6 |
| Trung bình cả 3 lượt | | | 88.8% | 86.8% | +2.0 |

## Từng endpoint (số case đúng / số case tới được handler)

| Endpoint | 1: dev | 1: held-out | 2: dev | 2: held-out | 3: dev | 3: held-out |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `user_update_email` | 116/116 | 169/200 | 116/116 | 147/200 | 116/116 | 174/200 |
| `auth_login` | 129/129 | 188/188 | 129/129 | 188/188 | 129/129 | 188/188 |
| `auth_register` | 115/115 | 194/194 | 115/115 | 194/194 | 115/115 | 194/194 |
| `book_create` | 108/141 | 157/200 | 101/141 | 147/200 | 96/141 | 116/200 |
| `book_get_details` | 122/122 | 189/189 | 110/122 | 163/189 | 110/122 | 163/189 |
| `book_list` | 139/139 | 119/119 | 74/139 | 85/119 | 74/139 | 85/119 |
| `database_populate` | 0/146 | 0/112 | 0/146 | 0/112 | 94/146 | 48/112 |
| `home` | 143/143 | 23/23 | 143/143 | 23/23 | 143/143 | 23/23 |
| `user_debug` | 142/142 | 105/105 | 142/142 | 105/105 | 142/142 | 105/105 |
| `user_delete` | 130/130 | 196/196 | 130/130 | 196/196 | 130/130 | 196/196 |
| `user_get_details` | 143/143 | 198/198 | 123/143 | 160/198 | 143/143 | 198/198 |
| `user_list` | 138/138 | 105/105 | 138/138 | 105/105 | 138/138 | 105/105 |
| `user_me` | 132/132 | 163/163 | 132/132 | 163/163 | 132/132 | 163/163 |
| `user_update_password` | 121/121 | 185/185 | 92/121 | 92/185 | 121/121 | 185/185 |

## Nhận xét

- **Compile được chưa phải là dịch đúng:** 14/14 endpoint compile, nhưng chỉ 7–11 endpoint đúng hết case held-out.
- **`user_update_email`** đúng hết 116/116 case dev ở cả 3 lượt nhưng sai trên held-out ở cả 3 lượt (73,5–87%). Bộ dev không có case nào làm lộ lỗi này.
- **`book_create` và `database_populate`** sai ở cả 3 lượt trên cả hai bộ. `database_populate` sai toàn bộ case ở lượt 1 và 2.
- **Gap +1,0 đến +3,0 điểm không phải là overfit:** Compiler Feedback không dùng input dev nào để sửa. Gap này cho biết phần chênh độ khó giữa hai bộ, dùng làm
  mốc khi đọc gap của Compiler + Semantic Feedback. Với từng endpoint, chênh lệch có cả hai chiều (`book_list` lượt 2, 3 đúng nhiều hơn trên held-out).

## Lưu ý khi dùng số liệu

- **Lượt 1 không cùng điều kiện sinh với lượt 2, 3:** 5 lần gọi đầu bị cắt vì hết độ dài, completion token gấp khoảng 6–10 lần. Có thể do bật reasoning, nhưng log
  không ghi. Không coi 3 lượt là 3 lần lặp cùng cấu hình khi chưa xác nhận. Lượt 1 có điểm cao nhất, nên tách nó ra làm trung bình thấp đi.
- **Cần thêm ít nhất 1 lượt** cùng cấu hình với lượt 2, 3 để đủ 3 lần lặp.
- **Chưa phân loại nguyên nhân:** một số loại sai lệch có số lượng giống hệt nhau ở cả 3 lượt (vd. 15 case `same status, other body` của `user_update_email`).
  Có thể do model lặp cùng một lỗi, hoặc do thư viện Lean chung hay verifier. Chưa kiểm tra.
- Điểm held-out đã được xem: từ đây không chỉnh prompt, phương pháp hay bản dịch rồi chấm lại trên cùng bộ này.

## File

`report.md`: bảng do công cụ sinh. `results.json`: số liệu và loại sai lệch từng endpoint, không có request hay giá trị trả về.
