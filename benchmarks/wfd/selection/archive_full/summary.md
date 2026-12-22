# Tóm tắt lọc API từ WebFuzzing Dataset (EMB)

Nguồn: `WebFuzzing/EMB` (commit 88d8550, 2026-11-18). Số liệu app lấy từ `statistics/data.csv`; license từ README + file LICENSE trong SUT; OpenAPI từ `openapi/`; auth từ OpenAPI, annotation và cấu hình Spring Security trong mã nguồn. Chỉ đọc file, không build/chạy.

## Số lượng sau mỗi tầng

| Tầng | App | Endpoint | Luồng |
|---|---|---|---|
| Ban đầu (data.csv) | 68 (58 REST) | - | - |
| Sau Tầng 1 | 18 (giữ 8, cân nhắc 3, chỉ lấy module 7) | 2522 (theo CSV) / 2507 (thao tác trong OpenAPI, không tính HEAD/OPTIONS) | - |
| Sau Tầng 2 | 18 | giữ 2049, loại 177, không rõ 281 | - |
| Sau Tầng 3 | 15 app có luồng | - | 121 |

## Tầng 1: kết quả theo app

| app | license | verified | LOC | #ep | trạng thái | ghi chú |
|---|---|---|---|---|---|---|
| tiltaksgjennomforing | MIT | yes | 27316 | 79 | giữ | đạt tất cả tiêu chí |
| blogapi | AGPL | yes | 4787 | 52 | cân nhắc | license copyleft AGPL |
| familie-ba-sak | MIT | yes | 143556 | 183 | chỉ lấy module | LOC 143556 > 40000: chỉ lấy module |
| pay-publicapi | MIT | yes | 34576 | 16 | giữ | đạt tất cả tiêu chí |
| ocvn | MIT | yes | 45521 | 258 | chỉ lấy module | LOC 45521 > 40000: chỉ lấy module |
| proxyprint | Apache-2.0 | yes | 8338 | 115 | giữ | đạt tất cả tiêu chí |
| quartz-manager | Apache-2.0 | yes | 5068 | 11 | giữ | đạt tất cả tiêu chí |
| scout-api | MIT | no | 9736 | 49 | cân nhắc | license chỉ theo README/CSV, không tìm thấy file LICENSE trong SUT |
| market | MIT | yes | 9861 | 13 | giữ | đạt tất cả tiêu chí |
| microcks | Apache-2.0 | yes | 66186 | 88 | chỉ lấy module | LOC 66186 > 40000: chỉ lấy module |
| webgoat | GPL | yes | 27638 | 204 | cân nhắc | license copyleft GPL |
| commafeed | Apache-2.0 | yes | 21287 | 44 | giữ | đạt tất cả tiêu chí |
| jasper | MIT | yes | 46791 | 61 | chỉ lấy module | LOC 46791 > 40000: chỉ lấy module |
| komga | MIT | yes | 62303 | 174 | chỉ lấy module | LOC 62303 > 40000: chỉ lấy module |
| testing-system | MIT | yes | 3692 | 11 | giữ | đạt tất cả tiêu chí |
| traccar | Apache-2.0 | yes | 141962 | 117 | chỉ lấy module | LOC 141962 > 40000: chỉ lấy module |
| flight-search-api | MIT | yes | 14440 | 40 | giữ | đạt tất cả tiêu chí |
| gravitee | Apache-2.0 | yes | 886852 | 1007 | chỉ lấy module | LOC 886852 > 40000: chỉ lấy module |

App bị loại (đếm theo lý do ĐẦU TIÊN được ghi; một app có thể có nhiều lý do, xem `apps.csv`): license Not known / không rõ: 16, không có authentication: 11, không phải REST: 10, license copyleft AGPL: 3, app nhân tạo: 3, license chỉ theo README/CSV, không tìm thấy file LICENSE trong SUT: 2, license copyleft LGPL: 2, không có mã nguồn công khai: 2, license Confluent / không rõ: 1.

## Tầng 2: endpoint theo app

| app | tổng | giữ | loại | không rõ | auth yes | auth no | auth không rõ | không khớp controller |
|---|---|---|---|---|---|---|---|---|
| tiltaksgjennomforing | 79 | 75 | 4 | 0 | 71 | 7 | 1 | 1 |
| blogapi | 52 | 42 | 10 | 0 | 32 | 20 | 0 | 0 |
| familie-ba-sak | 183 | 164 | 5 | 14 | 153 | 9 | 21 | 20 |
| pay-publicapi | 16 | 16 | 0 | 0 | 15 | 1 | 0 | 0 |
| ocvn | 258 | 237 | 21 | 0 | 86 | 172 | 0 | 0 |
| proxyprint | 110 | 67 | 43 | 0 | 53 | 57 | 0 | 37 |
| quartz-manager | 11 | 11 | 0 | 0 | 10 | 0 | 1 | 7 |
| scout-api | 49 | 35 | 14 | 0 | 34 | 15 | 0 | 0 |
| market | 13 | 11 | 0 | 2 | 8 | 0 | 5 | 2 |
| microcks | 86 | 62 | 24 | 0 | 32 | 54 | 0 | 0 |
| webgoat | 196 | 196 | 0 | 0 | 196 | 0 | 0 | 16 |
| commafeed | 44 | 42 | 2 | 0 | 39 | 5 | 0 | 0 |
| jasper | 61 | 60 | 1 | 0 | 51 | 10 | 0 | 7 |
| komga | 174 | 169 | 5 | 0 | 168 | 5 | 1 | 4 |
| testing-system | 11 | 11 | 0 | 0 | 11 | 0 | 0 | 0 |
| traccar | 117 | 112 | 5 | 0 | 107 | 10 | 0 | 47 |
| flight-search-api | 40 | 15 | 25 | 0 | 11 | 29 | 0 | 25 |
| gravitee | 1007 | 724 | 18 | 265 | 278 | 0 | 729 | 590 |

## Tầng 3: luồng

| app | số luồng | loại luồng |
|---|---|---|
| blogapi | 13 | crud:8, transition:5 |
| familie-ba-sak | 6 | crud:3, transition:3 |
| flight-search-api | 3 | auth:1, crud:2 |
| gravitee | 30 | crud:19, transition:11 |
| jasper | 2 | crud:2 |
| komga | 19 | crud:9, transition:10 |
| microcks | 5 | crud:2, transition:3 |
| pay-publicapi | 8 | auth:1, crud:3, transition:4 |
| proxyprint | 3 | auth:1, crud:2 |
| quartz-manager | 1 | auth:1 |
| scout-api | 9 | crud:7, transition:2 |
| testing-system | 2 | auth:1, crud:1 |
| tiltaksgjennomforing | 4 | crud:1, transition:3 |
| traccar | 15 | auth:1, crud:12, transition:2 |
| webgoat | 1 | auth:1 |

Dịch được theo luồng (từ Tầng 2b; yes nếu mọi bước yes, khó nếu có bước khó, không rõ nếu có bước không rõ): yes 25, khó 53, no 0, không rõ 43. Luồng yes theo app: blogapi 13, microcks 4, flight-search-api 3, pay-publicapi 3, familie-ba-sak 1, komga 1. `slice_loc_sum_upper_bound` là tổng slice các bước (các bước dùng chung code nên là cận trên).

## App > 40.000 LOC: chỉ lấy module

Danh sách controller/module có thể cắt riêng (kèm số endpoint giữ lại) nằm ở `modules.csv`. Ứng viên module độc lập gợi ý:
- **familie-ba-sak**: ForvalterController (15), FagsakController (11), BehandlingStegController (9), OppgaveController (8), SatsendringController (7), VilkårController (6)
- **gravitee**: (không khớp controller) /organizations/environments (316), (không khớp controller) /organizations/configuration (50), UserResource (40), ApiResource (34), ApisResource (22), ApiAlertsResource (18)
- **jasper**: BackupController (8), TaggingController (7), UserController (6), RefController (6), ExtController (6), TemplateController (5)
- **komga**: BookController (32), SeriesController (25), ReadListController (18), UserController (13), ReferentialV1Controller (12), SeriesCollectionController (12)
- **microcks**: RestController (11), JobController (10), ServiceController (9), SecretController (7), DynamicMockRestController (5), AICopilotController (4)
- **ocvn**: CorruptionRiskDashboardIndicatorsStatsController (22), TenderPercentagesController (14), TenderPercentagesExcelController (10), OcdsController (10), AverageTenderAndAwardPeriodsController (8), FundingByLocationController (8)
- **traccar**: ReportResource (15), ServerResource (7), (không khớp controller) /commands (5), (không khớp controller) /orders (5), (không khớp controller) /groups (5), PermissionsResource (5)

## Các trường hợp không chắc chắn (cần người xác nhận)

1. **Auth suy luận từ nhiều nguồn, không phải chạy thật.** Thứ tự ưu tiên: annotation trên method/class (`@Unprotected`, `@Protected*`, `@PreAuthorize`, `@Permissions`, `@Auth`, `@PermitAll`) → `@PreAuthorize` ở lớp service (jasper) → `security` trong OpenAPI → luật cấu hình security của từng app (đã đọc tay, file:dòng ghi ở cột `auth_evidence`). Luật Ant-pattern được tái hiện bằng regex đơn giản, có thể lệch ở case đặc biệt (thứ tự matcher, path con, context path).
2. **`requires_auth = không rõ`**: 758 endpoint (gravitee 729, familie-ba-sak 21, market 5, tiltaksgjennomforing 1, quartz-manager 1, komga 1). Gồm gravitee (không có `@Permissions` trên method khớp được), familie-ba-sak (không có annotation), market (cấu hình chỉ khai báo `/customer**`), quartz-manager/tiltaks/komga 1 endpoint. Không đoán; ghi `không rõ`. Endpoint `không rõ` mà không có tiêu chí giữ nào khác đã được gán `decision = không rõ` (không tính vào giữ hoặc loại).
3. **Cấu hình có điều kiện**: microcks chỉ bật auth khi `keycloak.enabled=true` (SecurityConfiguration.java:80-102); ocvn có thể tắt bảo vệ `/api/**` lúc runtime qua `SecurityUtil.getDisabledApiSecurity` và có danh sách `allowedApiEndpoints.properties` được bỏ qua auth; jasper cho `permitAll` ở filter-chain, quyền thực nằm ở `@PreAuthorize` lớp service. Cột `requires_auth` phản ánh cấu hình mặc định đọc được trong mã.
4. **Khớp OpenAPI ↔ controller là heuristic** (verb + path chuẩn hóa, hậu tố, operationId). Số endpoint không khớp ở bảng Tầng 2; lớn nhất ở gravitee (sub-resource JAX-RS lồng nhau), traccar (CRUD kế thừa từ `BaseObjectResource`), flight-search-api/proxyprint (phần lớn là `/actuator`, đã loại). Các dòng này có `source_files = controller: không khớp được từ mã nguồn`; quyết định giữ/loại vẫn dựa trên OpenAPI.
5. **`has_constraints`** lấy từ OpenAPI (required query/header/body, min/max/pattern/enum…) và annotation validation / `throw BadRequest…` trong controller. `ownership_check`: `yes` = có id trong path/query và controller dùng thông tin người dùng hiện tại (Principal/Auth/userId…); `possible` = có id + yêu cầu auth nhưng kiểm tra quyền sở hữu (nếu có) nằm ở lớp service/ngoài controller, chưa đọc từng service; `no` = không có dấu hiệu. Đây là dấu hiệu để duyệt, chưa phải kết luận BOLA.
6. **Loại endpoint "tĩnh/hằng số"** chỉ bắt mẫu `return <literal/hằng>` đơn giản trong controller; có thể sót.
7. **Giấy phép**: scout-api và blogapi: scout-api không có file LICENSE/pom trong bản vendored, license MIT chỉ theo README/CSV → `cân nhắc`. blogapi (AGPL), webgoat (GPL) → `cân nhắc` copyleft (đã xác nhận bằng file LICENSE). Cần kiểm tra thêm với repo gốc nếu muốn công bố lại.
8. **Tầng 3 là gợi ý theo cấu trúc REST** (POST collection → `{id}` → PUT/PATCH/DELETE, hành động con `/{id}/<verb>`, đăng nhập → endpoint cần auth). Nguồn của `id` lấy từ response OpenAPI của POST; nhiều app không khai báo (`không rõ`). Luồng của gravitee bị cắt tối đa 30/150. Không ghép được luồng tự động cho: commafeed (API kiểu RPC `/rest/<obj>/<verb>`), ocvn (chủ yếu đọc thống kê), market, webgoat (1 luồng, endpoint bài lab). Bất biến là mẫu gợi ý (401, 404 sau DELETE, owner-only, ràng buộc payload…), cần người xác nhận với mã nguồn trước khi đưa vào spec.
9. **OpenAPI của EMB do công cụ sinh tự động** và có thể thiếu endpoint thật (ví dụ blogapi không có `/api/auth/signin` trong OpenAPI dù có trong `SecutiryConfig`). Chỉ phân tích endpoint có trong OpenAPI.

## File đầu ra

- `apps.csv`, `endpoints.csv`, `workflows.csv`, `modules.csv`, `summary.md`; JSON trung gian `_apps.json`, `_endpoints.json`, `_workflows.json`.
- Script tái lập: `scripts/tier1.py` → `tier2.py` → `tier3.py` → `finalize.py` (đều dùng `python -I -X utf8 <script> <EMB_DIR> <OUT_DIR>`; `finalize.py` chỉ nhận `<OUT_DIR>`). `scan_sources.py` là module quét controller.

## Tầng 2b: khả năng dịch sang Lean

Phân tích tĩnh bằng regex (`scripts/tier2b.py`), không build/chạy. Lát cắt = handler + lời gọi bắc cầu trong code của app (method-level cho service/util/repository; cả file cho DTO/entity/enum/constant và security config áp lên endpoint), đếm dòng không trống/không comment. `slice_loc` có thể bị chặn: nếu vượt 5000 thì dừng mở rộng và giá trị là cận dưới (ghi ở `ghi_chu`).

Tổng 2049 endpoint đã giữ: yes 517, khó 1036, no 0, không rõ 496 (không rõ = không khớp được handler trong mã nguồn, **không** tự quy thành "no").

### Theo language / framework

| language | framework | yes | khó | no | không rõ | tổng |
|---|---|---|---|---|---|---|
| Java | Dropwizard (JAX-RS/Jersey) | 13 | 80 | 0 | 0 | 93 |
| Java | JAX-RS (Jersey/RESTEasy) | 9 | 56 | 0 | 0 | 65 |
| Java | JAX-RS (Jersey/RESTEasy) trên Spring | 75 | 216 | 0 | 0 | 291 |
| Java | Spring Boot | 322 | 425 | 0 | 0 | 747 |
| Java | Spring MVC (không thấy spring-boot trong build) | 4 | 30 | 0 | 0 | 34 |
| Java | không rõ | 0 | 0 | 0 | 486 | 486 |
| Kotlin | Spring Boot | 94 | 229 | 0 | 0 | 323 |
| Kotlin | không rõ | 0 | 0 | 0 | 10 | 10 |

### Theo app

| app | framework (đa số) | yes | khó | no | không rõ | has_tests=yes | runnable |
|---|---|---|---|---|---|---|---|
| tiltaksgjennomforing | Spring Boot | 4 | 70 | 0 | 1 | 56 | yes |
| blogapi | Spring Boot | 42 | 0 | 0 | 0 | 0 | yes |
| familie-ba-sak | Spring Boot | 16 | 141 | 0 | 7 | 119 | yes |
| pay-publicapi | Dropwizard (JAX-RS/Jersey) | 12 | 4 | 0 | 0 | 16 | yes |
| ocvn | Spring Boot | 69 | 168 | 0 | 0 | 157 | yes |
| proxyprint | Spring Boot | 40 | 23 | 0 | 4 | 6 | yes |
| quartz-manager | không rõ | 4 | 0 | 0 | 7 | 4 | yes |
| scout-api | Dropwizard (JAX-RS/Jersey) | 0 | 35 | 0 | 0 | 1 | yes |
| market | Spring Boot | 1 | 8 | 0 | 2 | 9 | yes |
| microcks | Spring Boot | 35 | 27 | 0 | 0 | 15 | yes |
| webgoat | Spring Boot | 107 | 73 | 0 | 16 | 65 | yes |
| commafeed | Dropwizard (JAX-RS/Jersey) | 1 | 41 | 0 | 0 | 8 | yes |
| jasper | Spring Boot | 0 | 53 | 0 | 7 | 37 | yes |
| komga | Spring Boot | 78 | 88 | 0 | 3 | 117 | yes |
| testing-system | Spring Boot | 8 | 3 | 0 | 0 | 0 | yes |
| traccar | JAX-RS (Jersey/RESTEasy) | 9 | 56 | 0 | 47 | 0 | yes |
| flight-search-api | Spring Boot | 15 | 0 | 0 | 0 | 15 | yes |
| gravitee | không rõ | 76 | 246 | 0 | 402 | 198 | yes |

### Phân bố slice_loc theo language (chỉ endpoint khớp được handler)

| language | n | min | trung vị | max | n vượt 1500 |
|---|---|---|---|---|---|
| Java | 1230 | 5 | 1162 | 6185 | 571 |
| Kotlin | 323 | 5 | 1769 | 7135 | 195 |

### Lý do "khó" phổ biến nhất

- vượt ngưỡng 1500 dòng: 766 endpoint
- SQL/ORM phức tạp (join/subquery/aggregate/native): 511 endpoint
- Redis/Elasticsearch/MQ/cache phân tán: 476 endpoint
- logic phụ thuộc thời gian thực: 302 endpoint
- Java/Kotlin: @Async/@Scheduled/reflection/AOP/coroutine/reactive: 236 endpoint
- file/email/ảnh/tài liệu: 188 endpoint
- gọi HTTP/RPC sang dịch vụ khác: 104 endpoint
- dùng ngẫu nhiên: 95 endpoint

### Endpoint vượt ngưỡng 1500 dòng

766 endpoint (xếp "khó", không bị loại). Danh sách đầy đủ ở `slice_over_1500.csv`. Theo app: gravitee 240, ocvn 138, familie-ba-sak 122, komga 73, tiltaksgjennomforing 70, jasper 41, traccar 41, microcks 24, proxyprint 10, commafeed 4, pay-publicapi 3. Phần lớn slice lớn do kéo theo mô hình dữ liệu (entity/DTO) tham chiếu bắc cầu tới độ sâu 2, không chỉ logic nghiệp vụ.

### Ghi chú về ngôn ngữ ít "yes"


Runnable: cả 18 app đều có `dockerfiles/<app>.dockerfile` + `<app>.yaml` trong EMB. has_tests: dò bằng tên controller/handler, service.method hoặc path literal trong test của app (cột `test_files` ghi kiểu khớp); là heuristic, chưa mở từng test để xác nhận.

### Hạn chế cần biết (không đoán)

- Tiêu chí 2–3 (logic nằm trong app, truy cập dữ liệu CRUD đơn giản) chỉ kiểm bằng regex lên lát cắt, chưa duyệt tay. "yes" nghĩa là không thấy dấu hiệu khó trong danh sách đã cho, không phải đã xác nhận dịch được.
- Lát cắt là xấp xỉ tĩnh: không theo receiver dạng chuỗi `a.b().c()`, không theo reflection, tối đa 6 implementation cho một interface; DI/bean qua tên chỉ xử lý được `@PreAuthorize("@bean.method(..)")`. Có thể thiếu hoặc thừa file.
- Endpoint không khớp được handler (chủ yếu gravitee sub-resource, traccar CRUD kế thừa) ghi "không rõ", `slice_loc` rỗng.
- `auth_location`: `annotation` (annotation trên method/class hoặc service), `framework_config` (chỉ cấu hình security; file config và các lớp *Filter/*Provider tìm thấy được tính vào lát cắt), `none`, `+code` khi controller có dấu hiệu dùng người dùng hiện tại; `không rõ (chỉ thấy trong OpenAPI)` khi chỉ OpenAPI nói có auth.
