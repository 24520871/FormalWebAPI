# Điểm held-out và generalization gap (VAmPI)

Chấm lúc 2026-12-29T15:53:49+0700, bộ held-out ở commit `9edaf393b2bd`. Cách đọc số liệu: `docs/heldout.md`. PASS không phải chứng minh hình thức.

## Từng run

| Run | Phương pháp | Compile + chữ ký | Đúng hết dev | Đúng hết held-out | Pass rate dev | Pass rate held-out | Gap (điểm %) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| compiler-1 | Compiler Feedback | 14/14 | 12/14 | 11/14 | 91.2% | 90.2% | +1.0 |
| compiler-2 | Compiler Feedback | 14/14 | 8/14 | 7/14 | 84.1% | 81.1% | +3.0 |
| compiler-3 | Compiler Feedback | 14/14 | 10/14 | 9/14 | 91.1% | 89.0% | +2.2 |

## Trung bình theo phương pháp

| Phương pháp | Số run | Đúng hết held-out (từng run) | Pass rate held-out | Gap (điểm %) |
| --- | ---: | --- | ---: | ---: |
| Compiler Feedback | 3 | 11, 7, 9 | 86.8% | +2.0 |

## Endpoint đúng hết dev nhưng sai trên held-out

- compiler-1, `user_update_email`: held-out 169/200 (15 × `same status, other body`; 11 × `400 -> 500`; 5 × `204 -> external`)
- compiler-2, `user_update_email`: held-out 147/200 (27 × `500 -> 401`; 15 × `same status, other body`; 11 × `400 -> 401`)
- compiler-3, `user_update_email`: held-out 174/200 (15 × `same status, other body`; 11 × `400 -> 500`)
