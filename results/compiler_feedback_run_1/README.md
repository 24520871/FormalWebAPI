# Compiler Feedback — Run 1 (22/12/2026)

Bản tổng hợp kết quả lượt dịch **Compiler Feedback** cho 3 hệ thống. Các run gốc vẫn được giữ nguyên dưới `results/raw_outputs/`.

## Kết quả

| Hệ thống | Endpoint | Kết quả | Prompt token | Completion token | Model calls |
| --- | ---: | --- | ---: | ---: | ---: |
| VAmPI (compile + chữ ký) | 14 | 14/14 PASS | 164.857 | 38.680 | 22 |
| VAmPI (dev oracle replay) | 14 | 14/14 PASS | — | — | — |
| spring-rest-example | 9 | 8/9 PASS | 124.458 | 5.915 | 10 |
| blogapi | 42 | 31/42 PASS | 807.076 | 68.561 | 92 |

- VAmPI mới chỉ **compile + đúng chữ ký** trên `main`; bản **dev oracle replay** (1.033/1.033 ca dev) là bundle riêng từ lượt trước.
- `spring-rest-example`: `createProject` FAIL (Lean compile + gateway HTTP 400 ở vòng sửa).
- `blogapi`: 31 PASS, 11 FAIL (Lean compile); chi tiết trong `reports/wfd-blogapi-results.md`.
- Không có kết quả frozen hay chứng minh hành vi Java/Spring trong run này.

## Nội dung thư mục

```text
vampi/main-full-20261222/                 # 14 Impl.lean + summary/log từ main
vampi/verified-dev-20261220/              # bản dev oracle replay đã gom, có manifest.json
spring-rest-example/spring-rest-example-20261222T141236Z-ae4482/
blogapi/blogapi-all-20261222T152429Z-ff2132/
reports/                                  # báo cáo markdown/JSON đã lưu
```

Run blogapi có 8 thư mục controller; mỗi handler có `Impl.lean`, `result.json`, trạng thái nằm trong `summary.jsonl` của controller.
