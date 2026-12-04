# Flow đề xuất: Web API → Lean 4

## Mục tiêu

Chuyển hành vi Web API gốc thành mô hình Lean 4 **mà không làm mất bug của
source**, kiểm tra bản dịch, rồi mới chứng minh thuộc tính bảo mật. Có thể bắt
đầu với Python và mở rộng sang Java qua frontend riêng.

## Một flow chính

```mermaid
flowchart LR
    A["Web API gốc<br/>Python / Java"] --> B["AST<br/>cấu trúc source"]
    B --> C["IR Web API<br/>request, auth, state, response"]
    C --> D["Sinh Lean 4<br/>theo quy tắc cố định"]
    D --> E["Mô hình Lean"]
    A --> F["Chạy API gốc"]
    E --> G["Chạy mô hình Lean"]
    F --> H{"So status,<br/>body, state"}
    G --> H
    O["OpenAPI + yêu cầu"] --> S["Spec độc lập<br/>được review"]
    H -->|Khớp + review| T["Phát biểu định lý"]
    E --> T
    S --> T
    T --> J["Lean kiểm tra chứng minh"]
```

**AST** (*Abstract Syntax Tree*) là cây cú pháp của từng ngôn ngữ.
**IR** (*Intermediate Representation*) là dạng trung gian chung cho hành vi
Web API. Chẳng hạn: `validate body → authenticate → tìm user theo token
subject → cập nhật email → trả 204`. Frontend Python/Java chuyển AST của mình
sang IR; một backend dùng IR để sinh Lean. Nếu không hiểu một thao tác, báo
`unsupported` thay vì âm thầm thay nó bằng stub.

## Kiểm tra bản dịch như thế nào?

Cho **API gốc** và **mô hình Lean** cùng request và trạng thái ban đầu; so
`status`, `body` và trạng thái sau request. Có thể dùng handler gốc trong
fixture thay vì bật HTTP server. Kết quả khớp trên các ca đã thử là **bằng
chứng kiểm thử**, chưa phải chứng minh tương đương với mọi input.

Spec mô tả điều API **nên** làm, được rà soát độc lập với implementation
mô tả code gốc **đang** làm. Nếu source có bug, bản dịch phải giữ bug để
phép kiểm tra hoặc định lý có thể phát hiện nó.

LLM giúp tìm nhánh bị bỏ sót và đề xuất phản ví dụ; máy kiểm và người review
quyết định có sửa **quy tắc dịch dùng chung** hay không. Không để LLM âm
thầm sửa từng bản Lean rồi gọi đó là phép dịch xác định.

## Có cần so mã máy không?

**Không dùng việc so AST/CFG của mã máy để kết luận hai API tương đương.**
Lean, Python và Java dùng compiler/runtime khác nhau; mã máy khác nhau vẫn
có thể cho cùng kết quả. Mã máy cũng không có AST của source theo nghĩa
thông thường. Nếu phân tích mã máy thành IR cấp thấp, nó chỉ nên gợi ý
nhánh cần test. Nhờ LLM dịch thêm một bản mã máy sẽ tạo thêm một bản dịch
chưa đáng tin. Mốc đối chiếu chính vẫn là **hành vi API gốc**.

## Bước thực hiện

1. Pilot một endpoint Python: `update_email` của VAmPI.
2. Xây adapter/IR cho những thao tác được hỗ trợ; chặn `unsupported`.
3. Sinh Lean, build, chạy đối chiếu và review bản dịch.
4. Viết/kiểm spec độc lập, rồi mới chứng minh và nối artifact T1 sang các
   task sau.
5. Thêm một endpoint Java để thử frontend thứ hai trên cùng IR.

**Hiện trạng:** thử frontend PastaLean trên `update_email` còn **17 câu lệnh
`pyUnsupported`**, nên chưa có bản dịch T1 trung thực. PastaLean hiện dùng
Lean 4.36.0 + Mathlib; repo ghim Lean 4.15.0. T2–T4 hiện cũng chưa tự dùng
artifact T1 theo chuỗi. Đây là các việc phải giải quyết trước khi tuyên bố
pipeline end-to-end đã chạy được.
