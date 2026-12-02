# Thiết kế cơ chế dịch Web API (Java/Kotlin) → Lean 4 — v2

Trạng thái: **bản nháp v2 để nhóm góp ý**. P1 đã cài (`pipeline/scripts/facts.py`), các bước còn lại chưa cài.
Phạm vi: bước dịch Impl của giai đoạn 1 cùng phần hạ tầng mà Spec và Impl dùng chung.
Việc sinh Spec (session A) và kiểm spec (Model 2) giữ nguyên theo CLAUDE.md.

Điều kiện hiện tại: **tạm chưa dùng 9router**. Trước mắt làm mọi bước chạy bằng code. Các bước gọi model
chỉ chuẩn bị prompt và kiểm tra bằng `--dry-run`.

## 1. Vấn đề cần giải

`pipeline/scripts/convert.py` (v1) dịch bằng **một lần gọi model**: đưa toàn bộ mã nguồn vào
`impl_translator.md`, nhận về `Impl.lean`, rồi lặp vòng sửa theo lỗi `lake build`. Cách này thiếu bốn thứ:

| Thiếu | Hậu quả với dataset Java/Kotlin |
|---|---|
| Thông tin endpoint phụ thuộc gì (entity, repository, service) | Model bịa hoặc bỏ sót định nghĩa. Slice dài thì bị cắt |
| Quy ước biểu diễn DB, auth, kết quả handler dùng chung | Mỗi mẫu một kiểu, không so sánh được. Spec và Impl có thể không khớp kiểu, làm `Theorem.lean` không type-check |
| Mô hình hóa hành vi framework (auth, `@Valid`, exception handler) | Nhánh 400/401/403/404 bị mất hoặc sai thứ tự |
| Phân loại lỗi dịch | Không biết pipeline hỏng ở đâu |

## 2. Mục tiêu, không mục tiêu, ràng buộc

**Mục tiêu**
- Dịch **trung thực** (giữ cả bug) một module (một controller) sang Lean thuần, tổng (total), `#eval` được.
- Một quy ước biểu diễn chung cho mọi API, để Spec do session A viết khớp kiểu với Impl.
- Mỗi bước ghi log đủ để tái lập: model, temperature, phiên bản prompt, token, số vòng sửa.

**Không mục tiêu (để sau):** dịch cả ứng dụng; mô hình hóa đồng thời hoặc giao dịch DB thật;
mô hình hóa dịch vụ ngoài (HTTP gọi ra ngoài, email, file); tự động quyết định bug gốc.

**Ràng buộc từ CLAUDE.md (giữ nguyên)**
- Session dịch **không thấy** Spec; Model 2 **không thấy** Impl.
- Không sửa Spec cho khớp Impl (hoặc ngược lại) khi chưa qua bước người xử lý mâu thuẫn.
- Nội dung `Spec.lean`/`Impl.lean` của dataset do model sinh qua pipeline. Claude chỉ viết code pipeline
  và hạ tầng chung (`WebApiBench/Common/`), cộng tối đa một ví dụ mẫu được ghi rõ là ví dụ.
- Model 1 = `deepseek-v4-pro` (dịch), Model 2 = `deepseek-v4-flash` (kiểm spec). Bài báo dùng qwen-max,
  nhưng đó là lựa chọn của nhóm tác giả, không phải một phần của phương pháp.

## 3. Ý tưởng kế thừa (có trích dẫn)

Phương pháp lấy cảm hứng từ Xu, Luo, Yuan, Yao, *Towards Automated Formal Verification of Backend Systems
with LLMs* (arXiv:2506.10998, v1). Chúng ta **tự viết lại** cho Java/Kotlin + Spring và không dùng code của họ.

Stage 1 (formalize implementation) của bài:
1. LLM phân tích dependency gồm table↔table (khóa ngoại), API→table (đọc/ghi), API→API (gọi nhau).
2. Dịch theo **thứ tự topo**: bảng trước, API sau, API phụ thuộc trước. Prompt của mỗi API gồm code gốc,
   Lean của các bảng nó dùng, và Lean của các API phụ thuộc đã dịch xong.
3. Bảng (schema YAML) thành `structure`. SQL thành phép toán trên structure.
4. **State DB là tham số vào và giá trị trả về**, không phải biến toàn cục.
5. Bỏ monad, thay bằng **kiểu trả về `inductive` tường minh**: một nhánh thành công và nhiều nhánh lỗi.
6. Dịch trung thực: model được cảnh báo về bug nhưng không được sửa.
7. Nhãn lỗi dịch: semantic/logic mismatch, return-type mismatch, syntax error.

Số liệu của bài (đọc từ bản HTML v1):
- Dịch bảng đúng 100%, dịch API đúng 96,2%.
- Chứng minh được 59,5% API theorem và 57,6% table theorem.
- **Lưu ý khi trích dẫn:** phần lời nói "8/11 bug phát hiện nhờ phản ví dụ", nhưng Bảng 5 chỉ cho thấy
  5 bug phát hiện ở bước proof search. Đầu vào mỗi stage đã được người kiểm tay, nên các số này không phải
  kết quả end-to-end. Bài chỉ đánh giá trên 4 project Scala nhỏ do AI sinh.

**Khác biệt của đề tài này**
- Java/Kotlin + Spring. Schema không có sẵn dạng YAML mà phải rút từ `@Entity` + Repository.
  Truy vấn ẩn trong tên phương thức (`findByCode`). Auth nằm ở annotation, filter hoặc cấu hình framework.
- Tách hai session Spec/Impl để chống thiên vị. Bài không tách, định lý được dựng từ chính Impl.
  Hệ quả: cần **file kiểu dùng chung** (mục 5.3) thì `Theorem.lean` mới type-check được.
- Việc xác định được thì để **code** làm (P1, P2, P5), không giao cho LLM như bài.

## 4. Kiến trúc: ai làm gì

Nguyên tắc: **việc xác định được thì để code làm; chỉ việc cần hiểu ngữ nghĩa mới để model làm.**

```
dataset_selection (modules.csv, endpoints.csv, raw_slices) + EMB (openapi, file thiếu trong slice)
  │
  ├─[CODE] P0  Đóng gói mẫu      → raw/<app>-<controller>/: source, openapi (lọc theo path),
  │                                 PROVENANCE.md, manifest.json
  ├─[CODE] P1  Trích facts       → facts.json: endpoint, đồ thị phụ thuộc, thứ tự topo, entity,
  │                                 repository, kho in-memory, đọc/ghi state, exception, oracle  ✅
  ├─[CODE] P2  Sinh Types.lean   → Row/Table/State/Oracle của mẫu (đóng băng; session A và B cùng import)
  │
  │        ┌── Session A (không đổi) ── Spec.lean ──► Model 2 kiểm spec
  │        │   thấy: OpenAPI + mô tả + code + Types.lean (+ suggested_properties của workflows.csv)
  │        │
  │        └── Session B (Model 1, không thấy Spec):
  ├─[LLM]  P3  Hành vi ẩn        → hidden.json: auth, @Valid, exception→status, cascade, unique…
  ├─[LLM]  P4  Dịch theo topo    → Impl/<Unit>.lean; mỗi đơn vị: lake build + sửa ≤ N vòng;
  │                                 đơn vị hỏng thì dừng các đơn vị phụ thuộc
  ├─[CODE] P5  Sinh router       → Impl.lean: step = định tuyến (method, path) → handler → Response
  ├─[CODE] P6  Kiểm máy          → lake build, chặn sorry/axiom/partial/unsafe/panic!, #eval thử
  └─[CODE] P7  Log + metadata    → dataset.jsonl (+ đơn vị, nhãn lỗi, ASSUMPTION, token từng bước)
```

`suggested_properties` trong `workflows.csv` là gợi ý cho Spec. Nó **chỉ** được đưa vào session A,
không bao giờ vào session B.

### P0. Đóng gói mẫu (code) — đã cài
`pipeline/scripts/package.py` đóng gói một dòng của `modules.csv` (`<app>:<Controller>`) từ EMB thành
`raw/<app>-<Controller>/`:

| File | Nội dung |
|---|---|
| `source/` | file **copy nguyên văn** (giữ số dòng), đường dẫn tính từ `source_dir` của app: hợp các slice của endpoint trong module, cộng **mọi exception handler và security config của app** (chúng áp dụng toàn cục và thường không có trong `raw_slices`) |
| `openapi.json` | OpenAPI upstream (`EMB/openapi/<app>.json`) chỉ giữ các operation của module, cùng các `$ref` mà chúng dùng (lấy bao đóng bắc cầu) và `securitySchemes` |
| `LICENSE` | file license upstream; license copyleft (GPL/AGPL) có cảnh báo |
| `manifest.json` | endpoint kèm metadata đầy đủ từ `endpoints.csv`; danh sách file (vai trò, sha256, số dòng); commit EMB, cờ `dirty`; license; tên `lean_api_id` |
| `PROVENANCE.md` | bản tóm tắt cho người đọc |
| `facts.json` | P1 chạy lại trên chính mẫu đã đóng gói |

- Chọn file nào là do P1 quyết định, bằng cách chạy P1 trên toàn bộ app ở EMB. Vì vậy mẫu **tự đủ**:
  với blogapi, P1 chạy trên mẫu cho cùng slice, cùng nhãn đọc/ghi, cùng 23 đơn vị như P1 chạy trên EMB.
- Ở chế độ `--raw`, P1 đọc `manifest.json` để giữ metadata chọn dataset và đúng danh sách endpoint.
- `convert.py` v1 đọc được mẫu P0 (`openapi.json` + `source/`). Các file `manifest.json`, `facts.json`
  không được gửi cho model.

Chạy:
```
python pipeline/scripts/package.py --module blogapi:AlbumController --emb <EMB> [--force] [--out-dir DIR]
```

Đã thử trên 5 module: `blogapi:AlbumController` (Spring, JPA, auth), `komga:ClientSettingsController` (Kotlin),
`traccar:ServerResource` (JAX-RS), `pay-publicapi:PaymentsResource` (Dropwizard, 24 `ExceptionMapper`),
`testing-system:AuthController` (auth ở cấu hình framework). Chỉ `blogapi-AlbumController` được đưa vào
`raw/` (mẫu thử D6); các mẫu khác chỉ dùng để kiểm.

Lý do phải lấy thêm file từ EMB: với blogapi, chỉ khi đọc EMB mới thấy `RestControllerExceptionHandler`.
Lớp này map `AccessDeniedException` → **403**, trái với `@ResponseStatus(401)` khai báo trên chính
exception đó.

Giới hạn hiện tại:
- Chỉ đọc được OpenAPI dạng JSON.
- Chưa sinh `description.md`.
- Khi state nằm ngoài Repository (DAO riêng, gọi HTTP sang dịch vụ khác, session/token, lệnh hệ thống),
  P1 sẽ báo lệch với cột `state_changing`. Đây là cảnh báo đúng: P3 phải mô hình hóa phần state này,
  hoặc đánh dấu là ngoài phạm vi.

### P1. Trích facts (code) — đã cài
`pipeline/scripts/facts.py` dùng bộ cắt slice chung `pipeline/scripts/jslice.py`
(chuyển từ `dataset_selection/scripts/tier2b.py`; tier 2b giờ import lại từ đây). Đầu ra `facts.json`:

| Trường | Nội dung |
|---|---|
| `endpoints` | verb, path, tham số (`@PathVariable`/`@RequestBody`…), `@PreAuthorize`, slice, metadata từ `endpoints.csv`, `state_access` (repository/kho nào, phương thức nào, đọc hay ghi), `writes_state` |
| `nodes` | từng file: loại (controller/service/repository/entity/dto/exception/…), stage (P2/P3/P4), các phương thức thuộc slice |
| `edges`, `method_edges` | cạnh `calls`/`uses_type`/`secured_by` giữa các file (cạnh tới repository có nhãn đọc/ghi); cạnh giữa các phương thức |
| `units` | đơn vị dịch theo thứ tự topo; vòng phụ thuộc gộp thành một đơn vị |
| `entities`, `repositories`, `in_memory_stores` | trường + `@Id`/`@Column`/constraint/quan hệ/cascade; `@Query`, query dẫn xuất; collection `static` và bộ đếm id |
| `exceptions`, `exception_handlers`, `security_configs` | `@ResponseStatus`; mapping exception → status; file cấu hình bảo mật |
| `oracles`, `warnings` | chỗ dùng thời gian/ngẫu nhiên/UUID; thông tin thiếu hoặc lệch |

Chạy:
```
python pipeline/scripts/facts.py --raw spring-rest-example
python pipeline/scripts/facts.py --module blogapi:AlbumController [--emb <EMB>]
```

### P2. Sinh `Types.lean` (code) — đã cài
`pipeline/scripts/gen_types.py` đọc `raw/<sample>/facts.json` và sinh `WebApiBench/<ApiId>/Types.lean`
(namespace `WebApiBench.<ApiId>`), kèm bảng ánh xạ tên Java → Lean ở `raw/<sample>/types.json`.

File chỉ chứa **dữ liệu, không có hàm hành vi**, nên session A và B cùng import được mà không rò rỉ:
`inductive` cho enum, `structure` cho entity/embeddable/DTO, instance khóa (`AutoId`/`HasKey`) và `State`.

Quy tắc (ghi thành `ASSUMPTIONS` ở đầu file sinh ra):
- **Kiểu:**
  - số nguyên → `Int`; khóa và khóa ngoại → `Nat` (hoặc `String`); Boolean → `Bool`; String/UUID → `String`;
  - số thập phân → `Int` (không mô hình hóa chính xác); ngày/giờ → `Nat` (epoch ms);
  - `List/Set<X>` → `List X`; `Map<K,V>` → `List (K × V)`;
  - enum của mẫu → `inductive`; kiểu không có trong mẫu → `JVal`.
- **Nullable:** kiểu tham chiếu Java là `Option`, trừ khi có `@Id`, `@NotNull`/`@NotBlank`/`@NotEmpty`,
  `nullable=false` hoặc `optional=false`. Kiểu nguyên thủy không `Option`. Kotlin theo dấu `?`.
  Collection không bao giờ `Option` (null coi như rỗng).
- **Quan hệ:**
  - `@ManyToOne`/`@OneToOne` phía sở hữu → khóa ngoại `<field>Id`. Nếu `@JoinColumn(referencedColumnName)`
    trỏ tới cột khác thì dùng đúng cột đó, ví dụ `projectCode : String -- foreign key -> Project.code`
    ở spring-rest-example.
  - `@ManyToMany` → `<field>Ids : List Nat`.
  - Phía `mappedBy` bị bỏ (suy ra được từ khóa ngoại). Nhờ vậy 8 entity tham chiếu vòng của blogapi
    không cần structure lồng nhau.
- **Thừa kế:** trường của `@MappedSuperclass` và lớp cha DTO được gộp vào lớp con.
- **Khóa:** `@Id` + `@GeneratedValue` → `AutoId` (0 = chưa gán); row của kho in-memory dùng trường `id`.
- **Vòng/tự tham chiếu** giữa structure (ví dụ `CacheNode` chứa `List CacheNode`): trường gây vòng thành `JVal`.
- **Không sinh** (có ghi lý do): `@MappedSuperclass`, lớp generic, lớp không có trường.
- **Tên** không phải ASCII (ví dụ `Satskjøring`) được chuyển thành ASCII (`Satskjoring`); tên trùng `Common`
  thêm hậu tố `Row`.
- `State` = một `Table` cho mỗi entity + các kho in-memory + `sessions : Sessions` + `oracle : Oracle`.

P1 được bổ sung cho P2:
- hằng số enum (`enums`); `extends`; `@JoinColumn`;
- **bao đóng kiểu dữ liệu**: kéo vào mẫu, ở mọi độ sâu, các enum/embeddable/DTO/lớp cha mà trường của data
  class dùng tới (entity khác thì không, vì đã thành khóa ngoại);
- chỉ mục `include_enums`, vì chỉ mục gốc của `jslice` không index `enum` Java.

Đã thử trên 9 mẫu (3 mẫu trong `raw/` và 6 module thử: Kotlin, JAX-RS, Dropwizard, microcks…): cả 9
`Types.lean` đều build qua.

Chạy:
```
python pipeline/scripts/gen_types.py --raw blogapi-AlbumController --build
```

### P3. Hành vi ẩn (Model 1, session B; JSON có schema)
Model nhận facts cùng code và cấu hình liên quan, rồi liệt kê những hành vi **không thấy trong thân hàm
nhưng ảnh hưởng kết quả**. Mỗi mục ghi nơi khai báo, ảnh hưởng, và nhánh status nào bị tác động.
Ví dụ thật trong `spring-rest-example`:
- `saveProject` bắt mọi exception rồi trả `e.getMessage()`, nên controller trả 400. Vi phạm `unique` của
  `code` vì vậy ra 400 chứ không phải 500.
- `CascadeType.REMOVE` + `orphanRemoval`: xóa Project kéo theo xóa các Problem.
- Controller kiểm tra `code.length() < 6` **trước** khi tìm trong bảng, nên 400 đứng trước 404.

Mục nào không xác định được thì ghi `ASSUMPTION`, nhất là khi auth nằm ở cấu hình framework mà file
cấu hình không có trong mẫu. Bước này cũng xác nhận hoặc sửa đồ thị phụ thuộc của P1 (heuristic, có thể sai).

**Đã chuẩn bị** (chưa gọi model vì chưa dùng 9router):
- **Prompt** `pipeline/prompts/hidden_behavior.md` (`hidden_behavior/v1`) gồm:
  - vai trò và đầu vào; những gì cần báo cáo cho từng endpoint (`auth`, `checks_in_order` đúng thứ tự thực
    thi, `status_codes`, `state_effects` kể cả gián tiếp, `external`) và cho cả module (`global`,
    `dependency_corrections`, `assumptions`);
  - bảng mặc định của Spring (401/403/400/404/405/415/500…);
  - schema `hidden/v1`, kèm một ví dụ few-shot viết tay về một API **hư cấu**, ghi rõ không thuộc dataset.
- **`pipeline/scripts/hidden.py`:**
  - **Ráp prompt:** OpenAPI của module, `facts.json` rút gọn (cạnh gộp theo file), tên trường `State`
    (`types.json`), tên handler (`router.json`), và mọi file nguồn có đánh số dòng để model trích bằng chứng.
  - **Cách ly:** prompt không được chứa `Spec.lean` của mẫu, cũng không được chứa `suggested_properties` của
    `workflows.csv` (gợi ý cho Spec). Có kiểm cả trước khi gửi lẫn mỗi vòng sửa.
  - **Bộ kiểm `hidden.json`:**
    - schema: khóa, kiểu, giá trị cho phép, status 100..599;
    - đối chiếu với mẫu: phủ đủ mọi handler của `router.json` (mỗi handler đúng một lần, đúng endpoint);
      `state_effects.target` phải là trường của `State`; bằng chứng phải trỏ tới file và dòng có thật
      (hoặc `framework`, dòng 0); `dependency_corrections` phải nêu file có thật.
  - **Vòng sửa:** lỗi kiểm được gửi lại cho model, tối đa `max_repair_rounds` vòng. Kết quả `hidden.json`
    kèm `provenance` (prompt version, model yêu cầu và model đã trả lời, temperature, token, số vòng sửa,
    hợp lệ hay không).
  - **`--dry-run`:** ghi toàn bộ prompt ra `pipeline/logs/<sample>/hidden_prompt.dryrun.md` và ước lượng
    token đầu vào: khoảng 18k (http-patch-spring), 24k (spring-rest-example), 33k (blogapi).
- **Test** `pipeline/tests/test_hidden.py` (19 test, chạy trong CI, không gọi model):
  - bộ kiểm chấp nhận câu trả lời tổng hợp và bắt đúng 15 loại lỗi;
  - phần cách ly bắt được gợi ý spec hoặc Spec bị chèn vào;
  - vòng sửa với **model giả** (không phải JSON → sai trường State → hợp lệ) cho kết quả hợp lệ sau 2 vòng.
  - Câu trả lời dùng trong test là **dữ liệu tổng hợp do code sinh**, không phải phân tích thật, không thuộc dataset.

Chạy:
```
python pipeline/scripts/hidden.py --raw blogapi-AlbumController --dry-run
python pipeline/scripts/hidden.py --raw blogapi-AlbumController     # cần 9router + NINEROUTER_API_KEY
```

### P4. Dịch theo topo (Model 1, session B)
- Đơn vị theo `facts.json/units` (D3). Đơn vị có stage P2/P3 (entity, dto, exception) không dịch ở đây.
- Prompt của mỗi đơn vị gồm: code đơn vị, `Types.lean`, chữ ký Lean (đã build qua) của các đơn vị
  phụ thuộc, mục hidden liên quan, và quy ước mục 5.
- Phương thức chuẩn của `JpaRepository` **không** cho model dịch mà dùng `Common/Table.lean`.
  Model chỉ dịch `@Query` và query dẫn xuất.
- Mỗi đơn vị có vòng sửa riêng (tối đa N vòng, lấy từ config). Đơn vị hỏng sau N vòng thì đánh dấu
  thất bại và không dịch các đơn vị phụ thuộc vào nó.
- Ngữ cảnh vượt ngân sách token thì chia theo phương thức (`method_edges`). Nếu vẫn vượt thì đánh dấu
  `budget_exceeded`, không cắt ngầm. **Hiện mới đánh dấu, chưa chia theo phương thức.**

**Đã chuẩn bị** (chưa gọi model vì chưa dùng 9router):
- **Prompt** `pipeline/prompts/impl_translator_v2.md` (`impl_translator/v2`; bản v1 giữ nguyên cho lần chạy mốc):
  - model **chỉ viết phần thân**; pipeline tự thêm phần đầu (import Common, Types và các đơn vị phụ thuộc;
    namespace `WebApiBench.<ApiId>.Impl`), nên model không tự import được gì khác;
  - quy tắc đặt tên `<JavaClass>.<method>`; handler đúng tên và chữ ký trong hợp đồng;
  - 12 quy tắc mô hình hóa: luồng State, `inductive` kết quả cộng `toResponse`, exception thành
    `Except <Class>Error`, thứ tự kiểm theo P3, auth qua `authenticate`, đọc body `JVal`, oracle, `null`,
    totality, ưu tiên hàm rút gọn được trong kernel, `ASSUMPTION`/`NOTE`;
  - ví dụ few-shot về API hư cấu, đã kiểm biên dịch được với `Common` thật và có `decide` cho 4 nhánh status.
- **`pipeline/scripts/translate.py`:**
  - **Kế hoạch đơn vị:** chỉ đơn vị P4. **Bỏ qua** repository không có query riêng (CRUD chuẩn là
    `Common.Table`) và interface **có lớp triển khai trong mẫu**. Interface không có lớp triển khai, ví dụ
    `@Mapper` của MapStruct (code sinh lúc compile), **vẫn được dịch**. Import = các đơn vị đã dịch
    tới được qua phụ thuộc, kể cả qua interface bị bỏ qua.
  - **Prompt mỗi đơn vị:** code đơn vị, `Types.lean`, API của `Common` (chữ ký kèm docstring, tên đầy đủ),
    chữ ký của các đơn vị phụ thuộc đã dịch, `hidden.json`, hợp đồng handler. Kiểm cách ly như P3.
  - **Kiểm từng đơn vị:** `lake build` module; quét cấu trúc cấm của P6; với đơn vị có handler, kiểm
    **chữ ký từng handler đúng hợp đồng** (`example : State → Request → PathParams → State × Response := …`).
    Lỗi kèm nhãn mục 6 và **số dòng tính theo phần thân** được gửi lại để sửa.
  - **Thất bại:** file của đơn vị được chuyển sang `pipeline/logs/` (giữ `lake build` xanh); các đơn vị phụ
    thuộc bị `blocked`.
  - **`Handlers.lean`** được sinh lại: import các đơn vị đã dịch; handler nào chưa có thì giữ **placeholder 501**
    có đánh dấu, để Router vẫn build. Cuối cùng chạy P6 cho cả mẫu và ghi `raw/<sample>/translation.json`
    (mỗi đơn vị: trạng thái, số vòng, nhãn từng vòng, token, model đã trả lời, số `ASSUMPTION`/`NOTE`).
  - **`--dry-run`:** 19 đơn vị cần dịch trên 3 mẫu. Mỗi đơn vị khoảng 7–11k token đầu vào; tổng vòng đầu
    khoảng 33k (http-patch-spring), 68k (blogapi), 69k (spring-rest-example).
- **Bổ sung `Common`:** `parseNat?`, `parseInt?`, `PathParams.getNat?` rút gọn được trong kernel
  (`String.toNat?` thì không), có test `decide`.
- **Test** `pipeline/tests/test_translate.py` (7 test):
  - kế hoạch đơn vị, cách ly, chữ ký `Common`;
  - chạy thật với `lake` bằng **model giả** trả phần thân tổng hợp: một đơn vị qua sau 2 vòng sửa
    (`syntax` → `return_type_mismatch` → đúng), P6 OK;
  - nhánh thất bại: đơn vị lỗi mãi thì bị cách ly, controller bị `blocked`, 7 handler giữ placeholder 501.
  - Test khôi phục mọi file đã chạm. Trong CI (không có `lake`) phần chạy thật được bỏ qua.

Chạy:
```
python pipeline/scripts/translate.py --raw blogapi-AlbumController --dry-run
python pipeline/scripts/translate.py --raw blogapi-AlbumController   # cần hidden.json (P3), 9router + NINEROUTER_API_KEY
```

### P5. Sinh router (code) — đã cài
`pipeline/scripts/gen_router.py` đọc `facts.json` và sinh, trong namespace `WebApiBench.<ApiId>.Impl`:

| File | Nội dung |
|---|---|
| `WebApiBench/<ApiId>/Impl/Router.lean` | bảng `routes : List (Route State)` và `step := Route.dispatch routes`; luôn sinh lại |
| `WebApiBench/<ApiId>/Impl/Handlers.lean` | **stub**: mỗi handler trả 501, state giữ nguyên, có đánh dấu "STUB … NOT part of the dataset". Chỉ ghi khi file chưa có hoặc vẫn là stub; P4 sẽ thay bằng bản dịch |
| `raw/<sample>/router.json` | **hợp đồng cho P4**: mỗi endpoint một handler, gồm tên Lean, chữ ký `State → Request → PathParams → State × Response`, route, `consumes`, vị trí trong code |

- **Thứ tự route** theo kiểu Spring "cụ thể nhất thắng": ở vị trí khác nhau đầu tiên, segment cố định
  đứng trước `{biến}`; route có `consumes` đứng trước route nhận mọi media type. `dispatch` lấy route khớp đầu tiên.
- Path của route lấy theo OpenAPI nếu endpoint đến từ `dataset_selection` (trace và Spec dùng path này),
  nếu không thì lấy path trong code. Khi hai path lệch nhau thì có cảnh báo.
- `@RequestMapping` không có `method` → đăng ký cho GET/POST/PUT/PATCH/DELETE.
- Tên handler là tên phương thức Java; overload được tách bằng hậu tố (`updateContact_patch`, `updateContact_patch2`).
- **Kiểm định tuyến** (`--build`): với mỗi route, sinh một request cụ thể và kiểm rằng `dispatch` đưa nó đến
  đúng route đó. Bước này bắt được lỗi thật ở `http-patch-spring`: có hai `PATCH /contacts/{id}` mà Spring
  phân biệt bằng `Content-Type`. Vì vậy đã thêm `consumes`:
  - `Route.consumes`, `Request.contentType`, và 415 khi path và method khớp nhưng media type không khớp
    (mặc định của Spring);
  - P1 trích `consumes`/`produces` từ `@XxxMapping`/`@Consumes`/`@Produces`, và tra ra giá trị thật của hằng
    (bảng hằng `MediaType` của Spring/JAX-RS, rồi đến hằng của app như `PatchMediaType.APPLICATION_JSON_PATCH_VALUE`).
- Mapping exception → status **không** nằm trong router: exception là nhánh của `inductive` kết quả trong
  handler (quy ước 5.1(3), (7)), còn `@ControllerAdvice` được đưa vào P3.

Đã thử trên 9 mẫu (3 mẫu trong repo và 6 module thử): build và kiểm định tuyến đều qua.

**Thứ tự chạy lại:** `package.py --force` (P0) xóa và tạo lại `raw/<sample>/`, nên sau đó phải chạy lại
`gen_types.py` (P2) và `gen_router.py` (P5).

Chạy:
```
python pipeline/scripts/gen_router.py --raw blogapi-AlbumController --build
```

### P6. Kiểm máy (code) — đã cài
`pipeline/scripts/check.py` kiểm các file Lean của một mẫu và ghi `raw/<sample>/check.json`
(file này không commit vì có dấu thời gian; P7 sẽ chép kết quả vào metadata). Có 4 lớp, từ nông đến sâu:

| Lớp | Kiểm gì |
|---|---|
| build | `lake build` cho `Types`, `Impl.Handlers`, `Impl.Router`. Mỗi lỗi kèm file/dòng và **nhãn** theo mục 6, ví dụ `unknown identifier` → `missing_dep` |
| lexical | trên mã nguồn đã bỏ comment và chuỗi (trừ `Theorem.lean`, vốn để `sorry` có chủ đích): `sorry`, `admit`, `axiom`, `partial`, `unsafe`, `opaque`, `noncomputable`, `panic!`, `native_decide`, `implemented_by`, `@[extern]`, `IO`, `#eval`, `run_cmd`, `dbg_trace`, `macro`/`elab`/`syntax`… |
| meta | chạy trong Lean: `collectAxioms step` chỉ được gồm `propext`, `Classical.choice`, `Quot.sound`. Không hằng nào (trừ hằng nội bộ do trình biên dịch sinh) trong `WebApiBench.<ApiId>` được là `axiom`, `opaque` (dạng biên dịch của `partial def`) hay `unsafe`. Lớp này bắt được cả trường hợp quét chữ bỏ sót |
| smoke | `step` chạy từ `State` rỗng trên một request cho mỗi route. Path param điền theo kiểu trong OpenAPI, body JSON dựng từ schema, `Content-Type` theo `consumes`. Phải dừng (có timeout, giết cả cây tiến trình) và trả status trong 100..599. Ghi thêm status, và cảnh báo nếu một GET làm đổi state |

`ok` = build qua, không có cấu trúc cấm, không có axiom hay hằng lạ, và mọi smoke đều trả status hợp lệ.
Handler còn là stub thì vẫn `ok` nhưng được đánh dấu `stub: true`.

**Đã kiểm âm tính** (cố tình viết `Handlers.lean` sai):
- `sorry`/`axiom`/`partial`/`IO`/`native_decide` đều bị phần quét chữ bắt.
- Khi build vẫn qua, phần meta bắt `sorryAx`, axiom tự khai báo, và hàm `partial` (dưới dạng `opaque`).
- Một handler `partial` không dừng → smoke timeout và **chỉ đúng route bị treo** (tiến độ được ghi ra file,
  flush sau mỗi dòng).
- Gọi tên không tồn tại → lỗi build có nhãn `missing_dep`.

Chạy:
```
python pipeline/scripts/check.py --raw blogapi-AlbumController [--timeout 600]
```

Kiểm thử đối chiếu với `traces.json` thật để sau (cần lấy test từ EMB; `raw_slices` không có `src/test`).

### P7. Metadata và nối pipeline (code) — đã cài
**`pipeline/scripts/metadata.py`** dựng một dòng `metadata/dataset.jsonl` (`metadata/v2`) cho mỗi mẫu, chỉ từ
artifact (không gọi model). Dòng gồm:
- **nguồn**: dataset, repo, commit, app/controller, ngôn ngữ/framework, license, số endpoint/file/dòng;
- **phiên bản**: facts/types/router/check và 4 prompt;
- **model**: model 1/2 đã **yêu cầu** và đã **thực sự trả lời**; temperature; số vòng sửa tối đa; harness;
- **P3**: hợp lệ hay không, số vòng sửa, token, số `assumptions`;
- **P4**: số đơn vị ok/bỏ qua/hỏng/bị chặn, tổng số vòng sửa, **nhãn lỗi đã sửa được** và **nhãn lỗi cuối
  của đơn vị hỏng** (mục 6), token, số `ASSUMPTION`/`NOTE`, handler còn placeholder;
- **P6**: ok, stub, axiom, problem, smoke;
- **Spec**: build, số vòng sửa; verdict của Model 2; Theorem build;
- **token**: theo từng bước và tổng;
- **trường cho người review**: `review_status: pending`, `conflict`, `false_theorem` (CLAUDE.md §3);
- `machine_status`: `complete` chỉ khi P3 hợp lệ, mọi đơn vị P4 qua, không còn placeholder, P6 ok,
  Spec và Theorem build qua.

`python pipeline/scripts/metadata.py --raw <sample> --preview` chỉ in dòng ra, không ghi vào dataset.

**`convert.py` (pipeline v2, mặc định):**
- Thứ tự: P1 → P2 → P5 (chỉ chạy lại khi thiếu output, hoặc khi có `--refresh`) → P3 (bỏ qua nếu đã có
  `hidden.json` hợp lệ, trừ khi `--redo`) → P4 (+P6) → **session A** Spec → **Model 2** kiểm spec →
  Theorem → dòng P7.
- **Session A** dùng `spec_writer/v2` và cũng chỉ viết phần thân. Phần đầu do pipeline sinh: import `Common`
  và `Types` của mẫu, nên `Theorem.lean` = `Spec (WebApiBench.<ApiId>.Impl.step)` type-check được.
  - Đầu vào: OpenAPI, mô tả, code, `Types.lean`, API của `Common`, và `suggested_properties` của các luồng
    chạm tới module. Đây là gợi ý cho Spec nên **chỉ** đưa vào session A.
  - Spec có vòng sửa theo `lake build` và theo quét cấu trúc cấm.
- **Model 2** đọc Spec, OpenAPI, code và `Types.lean`; không đọc Impl. Báo cáo được ghi vào `raw/<sample>/spec_check.md`.
- **Cách ly 2 chiều**: prompt của session A và Model 2 không được chứa dòng nào của `Impl/*.lean` hay
  `hidden.json` (đầu ra của session B). P3/P4 thì không được chứa Spec hay gợi ý cho Spec.
- Spec/Theorem không build được thì được chuyển sang `pipeline/logs/`, như ở v1.
- `--offline`: chạy các bước code, chạy dry-run các bước model kèm kiểm cách ly, chạy P6, và ghi dòng
  metadata xem trước vào `pipeline/logs/<sample>/row.preview.json`, **không** ghi vào dataset.
- `--pipeline v1`: đường cũ (dịch một lần, `State` chung), giữ nguyên để chạy mốc.

**Test** `pipeline/tests/test_convert_v2.py` chạy **toàn tuyến** với model giả:
- dòng metadata `complete`;
- Spec qua sau 1 vòng sửa (`sorry` bị từ chối);
- Model 2 được gọi đúng bằng `model2`;
- không dòng Impl hay `hidden.json` nào lọt vào session A/Model 2, và Spec không lọt vào P3/P4.

Tổng cộng 27 test của pipeline đều qua.

## 5. Quy ước biểu diễn Lean

### 5.1 Quy ước cho bản dịch
1. Entity → `structure`; bảng → `Table Row` (mục 5.2). Repository → hàm trên bảng, trả `Option` hoặc bảng mới.
2. State của mẫu nằm trong `Types.lean`. Đọc/ghi DB là hàm thuần trên State. Kho in-memory
   (ví dụ `CONTACTS`, `ID_GENERATOR`) cũng là một bảng và một bộ đếm trong State.
3. Kết quả handler là `inductive` liệt kê đủ nhánh (`ok … | badRequest | unauthorized | forbidden | notFound …`),
   không dùng `Except` chung chung. Một hàm riêng map `inductive` sang `Response`.
4. **Thứ tự kiểm tra giữ nguyên như code** (auth → validation → tồn tại → sở hữu…), kể cả khi sai.
5. Auth mô hình hóa tường minh bằng `Common/Auth.lean`, theo hidden của P3. Không chắc thì ghi `-- ASSUMPTION:`.
6. Tổng và thuần: không `partial`, `unsafe`, `sorry`, `axiom`. Vòng lặp dùng `List.foldl` hoặc đệ quy có `fuel`.
7. Exception Java (NPE, `orElseThrow`…) → nhánh lỗi trong `inductive`, không `panic!`.
8. Thời gian, ngẫu nhiên, UUID → oracle trong State (`Common/Oracle.lean`), ghi `ASSUMPTION`.
9. Chỉ dùng Lean core, không Mathlib.
10. Ưu tiên hàm rút gọn được trong kernel (đệ quy cấu trúc, hàm của `Common`), tránh `String.splitOn`,
    `startsWith`, `toLower`… trong logic quyết định status. Lý do ở mục 5.2.

Ví dụ minh họa kiểu trả về (viết tay, **không thuộc dataset**):
```lean
inductive GetProjectResult where
  | ok (p : Project)
  | badFormat
  | notFound
```

### 5.2 Hạ tầng chung `WebApiBench/Common/` — đã cài (Claude viết, kiểm bằng `lake build`)

`Spec.lean`, `Impl.lean` và `Types.lean` chỉ cần `import WebApiBench.Common`.

| File | Nội dung |
|---|---|
| `Json.lean` | `JVal`: null/bool/num/str/arr/obj, trong đó object là danh sách cặp khóa/giá trị. `DecidableEq` viết tay (Lean 4.15 không tự sinh được cho kiểu lồng). Có `field?`, `fieldStr?`, `fieldInt?`, `setField`, `removeField` |
| `Request.lean`, `Response.lean` | `Method`; `Request` gồm method, path (không có query), query, headers, token, `contentType`, `body : Option JVal`; `Response` gồm status, `body : Option JVal`, headers; `Response.empty`, `Response.json` |
| `Status.lean` | hằng số status code đặt tên; `isSuccess`, `isClientError`… |
| `Route.lean` | `matchPath` khớp template `/api/project/{code}` (bỏ qua `{x:regex}`); `Route σ` (có `consumes`); `Route.dispatch routes`: route khớp đầu tiên (method, path, media type) xử lý; khớp method và path nhưng sai media type → 415; path khớp nhưng sai method → 405; không khớp → 404; state giữ nguyên. **`step` của mọi Impl có dạng này** (P5 sinh bảng route) |
| `Table.lean` | `Table α` = các row + `nextId`; `HasKey`, `AutoId`; `findByKey?`, `findBy`, `findFirstBy?`, `existsBy`, `countBy`, `upsert`, `update`, `insertAuto`, `save` (kiểu JPA: key 0 thì thêm mới với id sinh ra), `deleteBy`, `deleteByKey`, `modifyBy`, `clear`. Không gắn riêng với ORM nào |
| `Auth.lean` | `Principal {id, name, roles}`, `hasRole` (khớp cả dạng có tiền tố `ROLE_`), `Sessions` (login/logout), `authenticate` |
| `Oracle.lean` | `now`, dãy `randoms`, dãy `uuids`; `nextRandom`, `nextBelow`, `nextUuid`, `tick` |
| `JsonParse.lean` | chuyển `JVal` ↔ `Lean.Json`, `parse`, `render`; công cụ để replay trace, không dùng trong Spec/Impl |
| `State.lean` | **giữ nguyên, chỉ dùng cho v1**: prompt v1 của lần chạy mốc còn tham chiếu. v2 dùng `State` riêng của từng mẫu trong `Types.lean` |
| `Tests.lean` | `decide`/`example` và `#eval check` cho từng module, kèm một API đồ chơi chạy qua `dispatch`. Check sai thì `lake build` hỏng |

**D4 đã cài theo hướng kiểu JSON riêng (`JVal`)**, không dùng `Lean.Json` cũng không dùng `String`. Lý do:
- `Lean.Json` lưu object bằng cây đỏ-đen, nên hai object bằng nhau chưa chắc `=`, và kiểu này không có
  `DecidableEq`.
- `String` buộc Spec/Impl phải tự parse.
- Hạn chế của `JVal`: số thập phân biểu diễn bằng mantissa/exponent, chưa chuẩn hóa (`25e-1` khác `250e-2`).

**Ràng buộc "rút gọn được trong kernel".** Các hàm của `Common` mà Spec/Impl dùng được viết để `decide`/`rfl`
tính được trong kernel: tách path trên `List Char` bằng đệ quy cấu trúc, so role chỉ dùng `==` và `++`.
`String.splitOn`, `startsWith`, `drop`, `toLower` không rút gọn được trong kernel. Nếu dùng chúng thì định lý
về `step` trên path cụ thể chỉ chứng minh được bằng `native_decide`, tức phải thêm axiom.
`Request.header?`/`Response.header?` (dùng `toLower`) và `Route.parseQuery` hiện chưa thỏa ràng buộc này.

### 5.3 Vì sao cần `Types.lean` dùng chung
Session A và B không thấy nhau. Nếu mỗi bên tự định nghĩa `State` hay `Request`, định lý
`Spec step` trong `Theorem.lean` sẽ không type-check. `Types.lean` (P2) cùng `Common/` là phần
"hình dạng dữ liệu" chung. Hai session dùng chung nó nhưng không chung hành vi.

## 6. Vòng sửa và phân loại lỗi

Phản hồi cho model gồm: lỗi `lake build` (cắt hợp lý), vị trí lỗi, và đơn vị đang dịch.
Mỗi lần thất bại ghi một nhãn:

| Nhãn | Ý nghĩa |
|---|---|
| `syntax` | Lỗi cú pháp/kiểu Lean |
| `missing_dep` | Dùng định nghĩa chưa dịch (đồ thị dependency thiếu cạnh) |
| `return_type_mismatch` | Kiểu trả về không phủ hết nhánh status của code |
| `logic_mismatch` | Lệch hành vi (phát hiện bằng trace hoặc người) |
| `hidden_behavior_missed` | Bỏ sót auth/validation do framework |
| `budget_exceeded` | Ngữ cảnh vượt ngân sách |

`logic_mismatch` và `hidden_behavior_missed` không phát hiện được bằng `lake build`, nên bước người
review (đợt thử 30 module) và kiểm thử đối chiếu là bắt buộc để đo tỷ lệ dịch đúng.

## 7. Quyết định (đề xuất, chưa chốt)

| # | Quyết định | Đề xuất |
|---|---|---|
| D1 | Đơn vị mẫu | **1 module = 1 controller** (208 module), không phải 1 endpoint. Định lý `Spec step` khi đó có tính chất nhiều bước (POST rồi GET, DELETE rồi 404, BOLA) |
| D2 | Ai sinh `Types.lean` | **Code** từ facts (tái lập được); model chỉ làm dự phòng |
| D3 | Đơn vị dịch | **1 lớp** theo `units`; vượt ngân sách mới chia theo phương thức |
| D4 | Body của Request/Response | **Đã cài: kiểu `JVal` riêng** (mục 5.2), không dùng `Lean.Json` hay `String`; có thể xem lại |
| D5 | Auth | `Common/Auth.lean` dùng chung cho Spec và Impl |
| D6 | Mẫu thử | `spring-rest-example` (JPA, không auth), `http-patch-spring` (in-memory, PATCH), `blogapi-AlbumController` (auth + sở hữu); sau đó mở rộng lên 30 module |

## 8. Trạng thái và kế hoạch

| Bước | Ai làm | Trạng thái |
|---|---|---|
| P1 trích facts + nhãn đọc/ghi + cạnh mức phương thức | code | ✅ `3c70a99`, `610771e` |
| P0 đóng gói mẫu (`package.py`), mẫu thử `raw/blogapi-AlbumController` | code | ✅ |
| Hạ tầng `Common/` (mục 5.2) | Claude | ✅ |
| P2 `Types.lean` (`gen_types.py`), 3 mẫu thử trong `WebApiBench/` | code | ✅ |
| P5 router (`gen_router.py`), stub handler cho 3 mẫu | code | ✅ |
| P6 kiểm máy (`check.py`), có kiểm âm tính | code | ✅ |
| P3: prompt `hidden_behavior/v1`, `hidden.py` (ráp prompt, cách ly, bộ kiểm, vòng sửa, `--dry-run`), test | prompt + code | ✅ (chưa gọi model) |
| P4: prompt `impl_translator/v2`, `translate.py` (kế hoạch đơn vị, kiểm từng đơn vị, vòng sửa, `Handlers.lean`, `--dry-run`), test | prompt + code | ✅ (chưa gọi model) |
| P7 metadata (`metadata.py`), pipeline v2 trong `convert.py` (`--offline`, `--pipeline v1`), Spec v2, test toàn tuyến | code | ✅ |
| Chạy mốc v1 trên 3 mẫu; chạy thật P3–P4; so sánh v2 với mốc | cần 9router | ⏸ |
| Đợt thử 30 module | cần 9router | ⏸ |
| Kiểm thử đối chiếu (`traces.json`), test mutant | để sau tuần này | ⏸ |
| Hỗ trợ stack ngoài Java/Kotlin: P1 cắm được, backend `llm` (mục 10) | LLM + code | ⏸ để sau |

Mọi bước làm được mà không cần model đã xong. Bước tiếp theo cần 9router:
1. chạy mốc v1 trên 3 mẫu: `convert.py --pipeline v1`;
2. chạy v2 trên 3 mẫu: `convert.py --api <sample>`;
3. người review (và LLM kiểm tra) đọc kết quả;
4. so sánh v2 với mốc;
5. mở rộng lên đợt thử 30 module.

Còn thiếu trong code: chia đơn vị theo phương thức khi vượt ngân sách; đóng gói hàng loạt 30 module.

So sánh v2 với mốc v1 trên cùng 3 mẫu theo: tỷ lệ build qua, số vòng sửa, token, và kết quả người đọc.

## 9. Phát hiện khi cài P1

- **`raw_slices` thiếu exception handler và security config.** Cả `raw_slices` chỉ có 1 file
  `@ControllerAdvice` và khoảng 5 file `*SecurityConfig*`, trong khi 198 endpoint có auth nằm ở cấu hình
  framework. P0 phải lấy thêm các file này từ EMB.
- **Tier 2b không tất định.** Slicer duyệt `set` chuỗi, nên các slice vượt `STOP_AT = 5000` dòng phụ thuộc
  vào hash randomization: khoảng 5–15/2507 endpoint đổi `slice_loc`/`hard_reasons` giữa các lần chạy.
  Cột `translatable` không bị ảnh hưởng. `facts.py` tự chạy với `PYTHONHASHSEED=0`.
  Việc tách slicer được kiểm bằng cách so tier 2b gốc và mới với cùng seed: kết quả giống nhau từng byte.
- **`scan_sources.py` đếm cả handler đã bị comment out** (ví dụ `getSubProblem`). Không endpoint nào
  trong 517 endpoint của dataset bị ảnh hưởng. `facts.py` có lọc riêng.
- **Hai giới hạn của slicer gốc, sửa sau cờ (mặc định tắt để tier 2b không đổi):**
  - `lower_types`: lớp tên viết thường (`subProblem`) bị bỏ sót.
  - `skip_signature`: tên của chính phương thức trong chữ ký bị coi là lời gọi, kéo theo mọi overload cùng
    tên. Ở `http-patch-spring`, slice của PUT từng lẫn `add` của POST.
  - `include_enums` (chỉ mục kiểu): `enum` Java không được index, nên slice không bao giờ chứa enum Java.
- Slice đi theo kiểu dữ liệu tối đa 2 mức, nên có thể sót entity ở xa (ví dụ `Category`, `Tag` của blogapi).
  Với P2, việc này được bù bằng bao đóng kiểu dữ liệu: enum/DTO được kéo vào ở mọi độ sâu, còn entity ở xa
  chỉ cần xuất hiện dưới dạng khóa ngoại.

## 10. Thiếu sót: kiến trúc hiện chỉ hỗ trợ Java/Kotlin (để sau, chưa chốt)

Mục tiêu của đề tài là **đa dạng loại API**, không chỉ Spring. Ví dụ: Flask/FastAPI (BaxBench, VAmPI),
Express, ASP.NET… Thiết kế hiện tại chưa đáp ứng được mục tiêu này:

- **P1 phụ thuộc JVM.** `jslice.py` + `facts.py` trích bằng regex viết riêng cho Java/Kotlin
  (Spring, JAX-RS). Mỗi stack mới sẽ cần một bộ trích riêng, nên cách này không mở rộng được.
- **Quy ước và hạ tầng thiên về Spring.** `Common/Table.lean` được nghĩ theo `JpaRepository`; P3 liệt kê
  hành vi ẩn theo annotation của Spring.
- **Nguồn dataset chỉ có Java/Kotlin.** `dataset_selection/` (WFD/EMB) chỉ chọn app JVM. Nguồn khác cần
  quy trình chọn riêng.

**Hướng xử lý đề xuất:**

1. **Tách "trích xuất" khỏi "sinh/kiểm".**
   - Trích xuất (đọc code gốc → JSON) phụ thuộc ngôn ngữ, nên giao cho **LLM**.
   - Sinh/kiểm (JSON → Lean, kiểm bằng máy) không phụ thuộc ngôn ngữ, nên **giữ là code**:
     P2 `Types.lean`, P5 router, P6 kiểm máy.
2. **`facts.json` thành hợp đồng chung, trung lập ngôn ngữ**, có phiên bản schema. Mọi stack đổ về cùng
   schema: route table, đồ thị phụ thuộc, bảng/cột/khóa/ràng buộc, đọc/ghi state, exception→status.
3. **P1 thành bộ trích xuất cắm được:**
   - backend `llm` là mặc định cho mọi stack: agent có công cụ đọc file/grep (dùng lại `harness/`), vì
     app lớn không nhét vừa context;
   - backend `jvm` (`jslice` hiện có) giữ cho Java/Kotlin, đồng thời **làm mốc đo độ chính xác** của
     backend `llm`: chạy cả hai trên cùng mẫu Spring rồi so độ khớp endpoint, cạnh, nhãn đọc/ghi.
4. **Code vẫn kiểm sau LLM:**
   - mọi file/symbol được nêu phải có thật trong code;
   - symbol được dùng nhưng nằm ngoài slice → `missing_dep`;
   - mâu thuẫn hiển nhiên (gọi `save`/`delete` nhưng bị gắn nhãn chỉ đọc) → cảnh báo;
   - sắp topo từ danh sách cạnh vẫn do code làm.
5. **Tổng quát hóa `Common/`:** phép toán bảng chung (find/insert/update/delete) cho mọi ORM, không
   mô phỏng riêng `JpaRepository`. Auth và oracle giữ dạng trung lập.

**Ràng buộc khi giao trích xuất cho LLM:**
- Phiên trích xuất là **vai riêng ("session 0")**, độc lập với session A và B. Nó chỉ đọc code và chỉ
  xuất cấu trúc/hình dạng dữ liệu, **không xuất tính chất hay spec**. Nếu không, facts thành kênh rò rỉ
  Spec sang session B.
- Đầu ra LLM không tất định: `facts.json` phải được **đóng băng** cho từng mẫu và ghi log
  (model, prompt version, temperature).
- Thêm một lượt gọi agent cho mỗi mẫu, nên phải tính vào ngân sách.
- Cần 9router. Trước đó chỉ làm được: chốt schema trung lập, viết prompt trích xuất + `--dry-run`,
  chuyển `jslice` thành backend `jvm` xuất theo schema mới.

## 11. Rủi ro

- **`Types.lean` sai** thì cả Spec và Impl sai theo. Người review `Types.lean` trước khi chạy session A/B ở đợt thử.
- **Auth ở cấu hình framework** khó thấy. P0 bổ sung file cấu hình; thiếu thì ghi `ASSUMPTION`, không đoán.
- **Ghi gián tiếp** (cascade, dirty checking của JPA) không thấy được qua lời gọi `save`. P1 có thông tin
  cascade; việc suy luận để P3 làm.
- **Chi phí token** tăng vì gọi nhiều lần theo đơn vị. Đo ở 3 mẫu trước khi mở rộng; ngân sách $5–15/30 API có thể phải xem lại.
- **Dịch sai nhưng build qua** (`logic_mismatch`) chỉ phát hiện được bằng trace hoặc người. Đây là rủi ro chính về chất lượng.
- **Thiên vị:** Impl và Spec đều do DeepSeek sinh. Nếu DeepSeek được đánh giá ở giai đoạn 2 thì phải ghi nhận (CLAUDE.md mục 7).

## 12. Câu hỏi mở

- D4 đã cài theo hướng `JVal`. Có cần chuẩn hóa số thập phân không? Có cần làm `header?` rút gọn được trong kernel không?
- Đa dạng loại API (mục 10): stack nào ưu tiên sau Java/Kotlin, lấy từ nguồn nào? Khi nào chuyển P1 sang
  bộ trích xuất cắm được (backend `llm`)?
- Kotlin (94 endpoint): slicer regex hiện xử lý được ở mức cơ bản. Có cần Tree-sitter không?
- Cách đo `logic_mismatch` khi chưa có `traces.json`: review toàn bộ hay lấy mẫu?
- Có dùng `workflows.csv` (25 luồng) làm mẫu nhiều bước riêng, hay chỉ làm gợi ý cho Spec?

## 13. Tài liệu tham khảo

- Xu, Luo, Yuan, Yao. *Towards Automated Formal Verification of Backend Systems with LLMs.* arXiv:2506.10998 (v1, bản HTML).
