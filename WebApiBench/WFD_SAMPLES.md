# Các mẫu WFD bổ sung (chưa phải bản dịch Lean)

Nguồn: [WebFuzzing/Dataset](https://github.com/WebFuzzing/Dataset), commit
`88d85509568cf542f3c72dc7a51eb5cbc086b51e` (WFD v4.4.1). URL
`WebFuzzing/Datasetm` không tồn tại. Các mẫu dưới đây được chọn từ
`dataset_selection/modules.csv`, đóng gói bằng `pipeline/scripts/package.py`,
rồi sinh scaffold bằng `gen_types.py` và `gen_router.py`.

| Mẫu | API | Lý do chọn | Giấy phép |
|---|---|---|---|
| `ProxyprintPrintingSchemaController` | `raw/proxyprint-PrintingSchemaController/` — 4 route GET/POST/PUT/DELETE của printing schemas | Auth, tham số consumer, đọc/ghi dữ liệu | Apache-2.0 |
| `TestingSystemAuthController` | `raw/testing-system-AuthController/` — POST `/auth/login` và `/auth/logout` | Luồng xác thực và session/token | MIT |

Thêm 15 module để đạt mục tiêu 20 (3 module cũ + 17 module WFD mới):

| Mẫu (`raw/<sample>/`) | Endpoint | License |
|---|---:|---|
| `proxyprint-ConsumerController` | 4 | Apache-2.0 |
| `proxyprint-ManagerController` | 5 | Apache-2.0 |
| `proxyprint-PriceTableController` | 10 | Apache-2.0 |
| `proxyprint-RegisterRequestController` | 1 | Apache-2.0 |
| `proxyprint-AdminController` | 2 | Apache-2.0 |
| `testing-system-TestEventController` | 3 | MIT |
| `testing-system-UserManagementController` | 2 | MIT |
| `pay-publicapi-PaymentsResource` | 3 | MIT |
| `pay-publicapi-PaymentRefundsResource` | 2 | MIT |
| `flight-search-api-AirportController` | 5 | MIT |
| `flight-search-api-AuthController` | 4 | MIT |
| `flight-search-api-FlightController` | 5 | MIT |
| `quartz-manager-SchedulerController` | 4 | Apache-2.0 |
| `komga-ClientSettingsController` | 6 | MIT |
| `tiltaksgjennomforing-FeatureToggleController` | 2 | MIT |

Mục tiêu hiện tại là **20 module** trong `WebApiBench/` (tính cả ba module
`HttpPatchSpring`, `SpringRestExample`, `BlogapiAlbumController` đã có trước).
Mỗi module có thể chứa nhiều endpoint; số module không phải số ứng dụng WFD.
Danh sách module và số endpoint thực tế được ghi ở `raw/<sample>/manifest.json`.

Trong mỗi `raw/<mẫu>/` có mã Java/Kotlin nguyên bản ở `source/`, OpenAPI đã lọc ở
`openapi.json`, `LICENSE`, `manifest.json` (hash file và commit nguồn),
`PROVENANCE.md` và `facts.json`. Trong `WebApiBench/<ApiId>/` có `Types.lean`,
`Impl/Router.lean` và `Impl/Handlers.lean` do **code** sinh. `Handlers.lean`
hiện là **stub trả 501**: chưa phải mã implementation do model dịch, không
được đưa vào dataset hay dùng để kết luận endpoint tương đương. Chưa có
`Spec.lean`, `Theorem.lean` hoặc kiểm thử đối chiếu cho các mẫu mới.

**Cần review trước khi dịch:** `facts.json` của mỗi mẫu ghi các cảnh báo P1;
đặc biệt, bước trích chưa nhận diện được ghi trạng thái ở POST/PUT/DELETE của
`proxyprint-PrintingSchemaController` và POST login/logout của
`testing-system-AuthController`. Proxyprint còn thiếu mapping exception
toàn cục trong một số slice. Kiểm tra hành vi framework, nguồn trạng thái và
các giả định trước khi tạo Spec/Impl qua hai session model độc lập theo pipeline.
