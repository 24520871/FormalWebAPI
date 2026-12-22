# Java → Lean cho FormalWebAPI

Ngày 21/12/2026 · Khảo sát ở commit `6e008c4` · Đề xuất thí nghiệm

**Mục tiêu** là so sánh hai cách sinh cùng một handler Lean từ Java/Spring. Track LLM dùng mô hình để viết handler. Track transpiler dùng trình biên dịch Java và quy tắc do nhóm viết trước. Cả hai cùng được đối chiếu với Java thật. Kết quả đo trong báo cáo này chỉ gồm khảo sát mã nguồn bằng javac.

## 1. Những hướng có thể dùng

| Công trình | Kết quả có ích cho repo | Giới hạn cần giữ khi trích dẫn |
|---|---|---|
| [leanfran cho Java 21, 17/12/2026](https://s.conao3.com/blog/2026/47c295) | Dùng JavacTask, dịch hàm Java đánh dấu `@Model` và sinh mệnh đề để so sánh với hàm Lean đích. Thử làm mốc đối chiếu trên các hàm thuần. | Bài giới thiệu công cụ. Chiều Java → Lean giới hạn hàm đầu vào public static không overload, helper static, không dùng trạng thái chia sẻ thay đổi, I/O hay reflection. Các chứng minh còn tin cậy bước dịch. |
| [PastaLean, 25/10/2026](https://arxiv.org/abs/2610.34205) và [mã nguồn](https://github.com/siddhartha-gadgil/PastaLean) | Python AST → IR dạng JSON có thông tin kiểu và hiệu ứng → bộ sinh Lean cho từng loại nút và thư viện mô hình hóa Python. Tách bản dễ chứng minh với bản chạy nhanh. | Kết quả thực nghiệm trên Python. Với repo này nên sinh một bản Lean vừa chạy vừa chứng minh được trước để tránh thêm nghĩa vụ nối hai bản. |
| [Singavarapu & Bhatt, 28/09/2026](https://arxiv.org/abs/2609.38237) | Trên SQLite có 60,7% hàm được dịch hết phần thân, chỉ 24,8% đủ cả chuỗi hàm được gọi. Tách từ chối dịch, dịch thiếu và dịch ra kết quả sai. | Bài nghiên cứu về C. Các tỷ lệ này đo cấu trúc, không phải tỷ lệ đúng hành vi hay kết quả của Java. |
| [Aeneas](https://arxiv.org/abs/2206.07185) và [báo cáo Rust → Lean, 2026](https://arxiv.org/abs/2605.30106) | Tách lấy chương trình từ biểu diễn trung gian của compiler, sinh hàm thuần và giải nghĩa vụ chứng minh. Có thể dùng AI cho phần proof độc lập. | Rust có mô hình sở hữu riêng. Java có thể có nhiều tham chiếu đến cùng một đối tượng. |
| [Autoform](https://github.com/mbhatt1/autoform) | Dùng Joern → đồ thị chương trình → AST dạng dữ liệu Lean → trình thông dịch viết bằng Lean. Dự án liệt kê Java/Kotlin và đối chiếu JVM. Đáng thử khi cần nhiều ngôn ngữ hoặc muốn chứng minh về trình thông dịch. | Đây là mô tả của dự án. Cần kiểm chứng riêng mức hỗ trợ Spring, ánh xạ trạng thái và giao diện `step`. |
| [Thử nghiệm công nghiệp RPG và Java → Lean](https://tomassetti.me/idiomatic-and-proven-correct/) | Xây thư viện Lean mô hình hóa các phép toán trước, sau đó sinh lời gọi từ AST. | Demo tập con nhỏ của Java. Phần dịch bằng quy tắc, phần chứng minh dùng LLM. |

**Lựa chọn cho Java trước** là dùng [JavacTask](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.compiler/com/sun/source/util/JavacTask.html) và [Trees](https://docs.oracle.com/en/java/javase/21/docs/api/jdk.compiler/com/sun/source/util/Trees.html) để tạo IR có kiểu, sau đó sinh trực tiếp `def` Lean. IR là danh sách các thao tác mà backend hiểu, gồm kiểu, vị trí source và các nhánh thoát do lỗi. Backend sinh lời gọi đến [WebApiBench.Common](../../../WebApiBench/Common). Cách này giữ được chữ ký handler hiện có, dễ đọc và có thể thay backend bằng trình thông dịch khi cần.

## 2. Khảo sát đầu vào

Dùng JDK 27.0.1.1 với classpath ứng dụng rỗng và `-proc:none` để đo riêng lượng thông tin có trong `raw/*/source`. Không dùng kết quả này để kết luận dự án gốc lỗi build.

| Module | File Java | Handler trong router | Lời gọi trong thân handler | Chưa tìm được khai báo phương thức | Handler có ít nhất một lời gọi như vậy |
|---|---:|---:|---:|---:|---:|
| http-patch-spring | 27 | 7 | 43 | 17 | 7 |
| spring-rest-example | 31 | 9 | 66 | 16 | 3 |
| blogapi-AlbumController | 34 | 5 | 6 | 0 | 0 |
| **Tổng** | **92** | **21** | **115** | **33** | **10** |

Cả 92 file đều parse được. Sau `analyze()`, 33 vị trí gọi hàm chưa trả về `ExecutableElement`. Ví dụ có `ResponseEntity.ok` và getter Lombok. Đếm mỗi nút `MethodInvocationTree` trong thân handler một lần, kể cả lời gọi lồng nhau. Chưa tính constructor, method reference, annotation, thân hàm ở tầng dưới hay đích thực thi do Spring inject. Có khai báo vẫn có thể thiếu kiểu, thiếu implementation hoặc hiểu sai hành vi.

Mẫu số pilot là **21 handler đã đăng ký**, phân biệt cả hai PATCH cùng đường dẫn theo `consumes`. [AlbumController.java](../../../raw/blogapi-AlbumController/source/src/main/java/com/sopromadze/blogapi/controller/AlbumController.java#L62) còn khai báo GET theo ID nhưng [OpenAPI của mẫu](../../../raw/blogapi-AlbumController/openapi.json) và [router](../../../raw/blogapi-AlbumController/router.json) chỉ có PUT và DELETE tại đường dẫn đó. Ghi nhận chênh lệch khi kiểm kê. Chốt danh sách mục tiêu trước khi chạy hai track, tránh gọi 21 là toàn bộ API Java.

## 3. Từ một request đến hàm Lean

1. **Chuẩn bị chung.** Cố định revision, source, profile Spring, dependency, mã được sinh khi build, OpenAPI, `Types.lean`, router, chữ ký và tập request hợp lệ. Phục hồi dự án Maven theo PROVENANCE của mỗi mẫu, dùng JDK tương thích. Cho hai track cùng quyền đọc thông tin source. Đóng băng đặc tả và dữ liệu chấm riêng.
2. **Tách hai cách dịch.** Giữ P3 và P4 của [pipeline LLM](../../../pipeline/scripts/translate.py) cho track hiện tại. Track transpiler dùng P0/P1 để chọn phạm vi, dùng P2/P5 làm hợp đồng chung. Đọc lại Java bằng javac để xác định kiểu và overload. Không dùng `hidden.json` do LLM sinh, bản Lean của track kia, kết quả test ẩn hay lời giải từ spec.
3. **Lần theo lời gọi.** Với [GET /contacts/{id}](../../../raw/http-patch-spring/source/java/com/cassiomolin/patch/web/controller/ContactController.java#L57), compiler xác định khai báo `ContactService.findContact(Long)`. Việc tìm bean thực thi cần thêm cấu hình Spring. [DefaultContactService](../../../raw/http-patch-spring/source/java/com/cassiomolin/patch/service/impl/DefaultContactService.java#L35) duyệt danh sách tĩnh theo thứ tự và lấy phần tử đầu tiên có ID bằng giá trị yêu cầu.
4. **Áp dụng quy tắc.** Nhận diện đúng mẫu `stream().filter(...).findFirst()`, bảo toàn thứ tự và so sánh giá trị. Dịch `orElseThrow` thành rẽ nhánh. Đọc [@ResponseStatus](../../../raw/http-patch-spring/source/java/com/cassiomolin/patch/web/exception/ResourceNotFoundException.java#L6) và kiểm tra handler ưu tiên cao hơn. Nếu tìm thấy, theo [MapStruct mapper](../../../raw/http-patch-spring/source/java/com/cassiomolin/patch/web/mapper/ContactMapper.java) rồi đến `ResponseEntity.ok`. Cần đọc mã mapper được sinh hoặc dùng mô hình đã kiểm tra, kể cả quy tắc Jackson.
5. **Sinh Lean.** Đặt bản dịch mỗi track trong workspace riêng, giữ chữ ký `State → Request → PathParams → State × Response`. Mỗi thao tác ghi vị trí Java, quy tắc, giả định và vị trí Lean sinh ra. Nếu chưa giải được bean, thiếu hành vi mapper hoặc có thay đổi qua tham chiếu chưa mô hình hóa được thì dừng handler với lý do cụ thể. Không mặc định trả 501 hoặc bỏ qua lệnh.
6. **Đánh giá.** Chạy P6 trước. [Kiểm tra hiện tại](../../translation-design.md#L337) chấp nhận status trong khoảng 100–599 khi smoke test, kể cả [stub 501](../../../WebApiBench/HttpPatchSpring/Impl/Handlers.lean). Thêm bước loại stub và đối chiếu với Java cho cả hai track.

Ví dụ IR rút gọn cho handler đọc một contact

```text
id ← bindPathLong("id")                 -- lỗi định dạng hoặc tràn miền đi theo Spring
contact ← first(contacts, c => equalsLong(id, c.id))
if absent(contact) then raise ResourceNotFoundException
dto ← mapContactOutput(contact)
return ok(serialize(dto)), unchangedState
```

[Types.lean](../../../WebApiBench/HttpPatchSpring/Types.lean) lưu khóa contact bằng `Nat`. Java [Long có dấu 64 bit](https://docs.oracle.com/javase/specs/jls/se21/html/jls-4.html). Với ID lưu trong bảng luôn dương, có thể giữ khóa Nat và so sánh sau khi nâng khóa sang số nguyên có dấu trong miền. Request `-1` hợp lệ về kiểu Long, không được tự chuyển thành 0 hoặc báo lỗi cú pháp. Phân biệt với `abc` hay `9223372036854775808` nằm ngoài miền. Chạy Java để lấy body lỗi thực tế. Không suy diễn body từ status.

## 4. Chạy differential testing

Dùng một bộ case tạo độc lập từ source Java, OpenAPI và các tình huống biên. Chuẩn bị bản ghi có ID 7, thử `7`, một ID vắng, `-1`, `abc` và giá trị vượt Long. Thêm DELETE rồi GET cùng ID để phát hiện lỗi cập nhật trạng thái. Một case có thể là chuỗi request và phải khớp ở từng bước.

1. Reset từng môi trường về cùng dữ liệu, ID tiếp theo, thời gian, người dùng và quyền. Với mẫu contacts cần reset cả danh sách static và AtomicLong. Với JPA cần quan sát trạng thái sau commit hoặc rollback.
2. Chạy request trên Java bằng [MockMvc](https://docs.spring.io/spring-framework/reference/testing/mockmvc.html) với context, converter, filter và advice của ứng dụng. Nếu cần hành vi của servlet container như error dispatch thật thì dùng server test. Ghi status, JSON, header thuộc hợp đồng và trạng thái sau từng bước. Nếu chỉ gọi method, báo riêng kết quả ở mức method.
3. Chạy từng `Impl.step` từ trạng thái riêng của nó. Chỉ chia sẻ đầu vào ngoại sinh đã định trước. Không truyền kết quả tìm contact, status hay body do Java tính cho bản dịch.
4. So sánh JSON theo cấu trúc, giữ thứ tự mảng trừ khi hợp đồng cho phép, phân biệt null, thiếu field và body rỗng. Kiểm tra `Location` nếu có. So trạng thái quan sát được kể cả trên lỗi. Lưu counterexample gồm revision, fixture, request, hai kết quả, vùng source và quy tắc liên quan.
5. Dùng dev để sửa quy tắc, thư viện, prompt hoặc candidate. Tái sinh tất cả handler phụ thuộc sau mỗi lần đổi quy tắc. Chốt version trước khi chạy frozen. Khi dùng kết quả frozen để cải tiến, cần một tập giữ lại mới cho tuyên bố đánh giá độc lập tiếp theo.

## 5. Mười tiêu chí được vận hành thế nào

Cố định danh sách handler, tập case, danh sách nghĩa vụ và phạm vi quan sát trước khi đo. Với từng phép đo báo cả tử số và mẫu số. Mẫu số bằng 0 ghi N/A. Việc chưa có công cụ đo hoặc chưa chạy ghi **chưa đánh giá**. Tách lỗi hạ tầng, lỗi bản dịch, timeout và trường hợp từ chối dịch.

| # | Tiêu chí | Cách đo và bằng chứng |
|---|---|---|
| 1 | Syntactic Correctness | Tỷ lệ candidate sinh ra, không phải stub, qua `lake build` và đúng chữ ký trên số candidate thật được sinh. Ghi thêm số build thành công trên tổng mục tiêu. Lưu compiler diagnostics và kết quả P6 riêng. Build là kiểm tra cả cú pháp lẫn kiểu Lean. |
| 2 | Type Compatibility | Kiểm kê các vị trí kiểu nguồn và trường dữ liệu qua biên Java–Lean. Ghi từng ánh xạ là chính xác, chỉ đúng dưới điều kiện đã nêu, mất thông tin hoặc chưa biết. Báo số ánh xạ chính xác trên tổng và thử biên âm, overflow, null, thiếu trường, ngày giờ. Hai track cùng thừa hưởng giới hạn của Types.lean. |
| 3 | Translation Completeness | Báo số handler có thân đầy đủ, số dịch được cả chuỗi phụ thuộc, số cần mô hình thư viện và số còn thiếu trên tổng mục tiêu. Kiểm tra cả validation, binding, xử lý lỗi và auth. Dùng danh sách hành vi nguồn độc lập cho cả hai track. Bản đồ AST → Lean là chẩn đoán bổ sung, không bắt LLM phải sinh cùng cấu trúc. |
| 4 | Semantic Equivalence | Đổi tên phép đo thực nghiệm thành **Observed Behavioral Agreement**. Một case đạt nếu toàn bộ đầu ra đã quy định và trạng thái khớp Java ở mọi bước. Báo số khớp trên số case so được, số so được trên số dự kiến và số handler qua toàn bộ suite. Không suy rộng thành tương đương mọi đầu vào. |
| 5 | Behavioral Coverage | Đo số nhánh Java đã chạy trên số nhánh đã định phạm vi bằng [JaCoCo](https://www.jacoco.org/jacoco/trunk/doc/counters.html). Bổ sung ma trận tình huống ngoại lệ, quyền, binding và trạng thái vì JaCoCo không tính exception handling là branch. Đây là chất lượng bộ test chung. Báo thêm độ phủ của phần thực sự so được cho từng track. |
| 6 | State Transition Equivalence | Số case khớp trạng thái quan sát được tại mọi bước trên số case so được trạng thái. Báo riêng luồng ghi, luồng đọc không được thay đổi dữ liệu và rollback. Lưu khác biệt theo bảng, khóa, trường, bộ đếm và phiên nếu có. |
| 7 | Exception Equivalence | Trên hợp các case một trong hai bên phát sinh lỗi nghiệp vụ hoặc lỗi HTTP, đo tỷ lệ khớp cách xử lý lỗi, status, body, header và rollback. Báo riêng lỗi thừa và thiếu. Muốn nói khớp lớp exception bên trong phải ghi trace trước khi Spring xử lý và có nhãn tương ứng phía Lean. |
| 8 | Formal Equivalence | Số nghĩa vụ tương đương được Lean kiểm chứng trên tổng nghĩa vụ đã định. Ghi rõ đối tượng và giả định. Chứng minh `∀ s r, P s r → evalIR program s r = Impl.step s r` chỉ nối IR với Lean. Muốn kết luận từ Java cần thêm lập luận bảo toàn nghĩa Java → IR và mô hình framework. |
| 9 | Formal Correctness | Với thuộc tính độc lập, báo số đã chứng minh đúng, đã chứng minh sai bằng phản ví dụ và chưa giải quyết. Ví dụ GET không thay đổi contacts. Kiểm tra Lean kernel, giả định được phép, không có sorry, tiền điều kiện có thể xảy ra. Chứng minh phủ định giải quyết câu hỏi nhưng thuộc tính vẫn bị vi phạm. |
| 10 | Regression Preservation | Trên tập cũ từng pass với cùng source, fixture và oracle, đo số vẫn pass trên số từng pass. Tách pass → fail, pass → không còn sinh được và pass → chưa chạy lại. Bản đầu chưa có baseline ghi N/A. Nếu source thay đổi có chủ đích, phiên bản hóa kỳ vọng. |

### Chỉ số chính để so hai track

Một handler đạt khi có bản dịch đầy đủ trong phạm vi đăng ký, các mô hình thư viện nằm trong danh sách cho phép, qua kiểm tra build và P6, có ít nhất một case frozen và mọi case bắt buộc đều khớp Java. **Tỷ lệ đạt trên toàn bộ mục tiêu** dùng mẫu số cố định. Khi một phần bộ chấm hỏng, ghi rõ số chưa chấm và coi tỷ lệ này là cận dưới tạm thời. Đừng tính lỗi oracle thành sai hành vi của candidate.

Ví dụ giả định trên 21 handler, nếu 8 handler được dịch đầy đủ và build được, cả 8 đều chấm được và 7 khớp hết, báo **7/21 = 33,3%** trên toàn tập, **7/8 = 87,5%** trên phần chấm được và **1/8** có phản ví dụ. Phân loại 13 handler còn lại theo giai đoạn dừng. Không gộp trung bình 10 tiêu chí vì #6 và #7 đã nằm trong #4, #5 đo bộ test, #8 và #9 cần chứng cứ khác.

So một lần sinh cố định của transpiler với một candidate LLM đã chốt theo chính sách dev. Báo ngân sách sinh, số lần sửa, thời gian và công xây quy tắc riêng. Nếu lấy nhiều mẫu LLM độc lập có thể báo thêm pass@k ở thí nghiệm riêng. Chạy lại một transpiler xác định với cùng đầu vào chỉ kiểm tra tính tái lập.

## 6. Trình tự làm thử

- Khôi phục dependency và generated source theo [PROVENANCE](../../../raw/http-patch-spring/PROVENANCE.md). Xác nhận binding từ controller đến đúng service và mapper, lấy trace Java cho GET có và không có dữ liệu.
- Làm trước phép tìm kiếm thuần và một chứng minh IR → Lean cho nó. Mở rộng tới GET qua Spring MVC rồi DELETE → GET. Đóng băng danh sách quy tắc, kiểm tra cả lỗi đọc Long, trường null và thay đổi thứ tự.
- Sau đó mới mở rộng sang JPA của spring-rest-example, auth của blogapi và hai loại PATCH. Dành riêng một số controller chưa dùng để phát triển quy tắc nhằm đo khả năng áp dụng cho source mới.
- Nếu dùng LLM điền phần transpiler từ chối, công bố kết quả thành track hybrid riêng.

## Phụ lục tái lập phép đo ở mục 2

Chạy từ thư mục gốc repo với JDK 27 và Python 3. [Probe.java](Probe.java) chỉ dùng API compiler để đọc và phân tích source, không chạy ứng dụng. Lệnh dưới đây đưa các vị trí đã đăng ký trong router vào probe.

```bash
python3 - <<'PY'
import json, pathlib, subprocess, tempfile
with tempfile.TemporaryDirectory() as empty:
    for path in sorted(pathlib.Path("raw").glob("*/router.json")):
        handlers = json.loads(path.read_text())["handlers"]
        keys = [f"{h['file']}:{h['lines'][0]}:{h['java_method']}" for h in handlers]
        subprocess.run(["java", "docs/reports/2026-12-21/Probe.java",
                        str(path.parent / "source"), empty],
                       input="\n".join(keys), text=True, check=True)
PY
```
