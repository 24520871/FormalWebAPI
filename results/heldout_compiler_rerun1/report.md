# Điểm held-out và generalization gap (VAmPI)

Chấm lúc 2026-12-30T02:26:12-0600, bộ held-out ở commit `9edaf393b2bd`. Cách đọc số liệu: `docs/heldout.md`. PASS không phải chứng minh hình thức.

## Từng run

| Run | Phương pháp | Compile + chữ ký | Đúng hết dev | Đúng hết held-out | Pass rate dev | Pass rate held-out | Gap (điểm %) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| compiler-1-rerun | Compiler Feedback | 14/14 | 9/14 | 8/14 | 91.1% | 87.6% | +3.5 |

## Trung bình theo phương pháp

| Phương pháp | Số run | Đúng hết held-out (từng run) | Pass rate held-out | Gap (điểm %) |
| --- | ---: | --- | ---: | ---: |
| Compiler Feedback | 1 | 8 | 87.6% | +3.5 |

## Endpoint đúng hết dev nhưng sai trên held-out

- compiler-1-rerun, `user_update_email`: held-out 147/200 (27 × `500 -> 401`; 15 × `same status, other body`; 11 × `400 -> 401`)
