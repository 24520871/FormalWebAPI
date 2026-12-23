import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetBook (request : Common.BookRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  match authenticate request.authorization state with
  | .rejected message =>
      (errorResponse .unauthorized (some "application/json") message, state)
  | .accepted _ =>
      match findBook state request.title with
      | none =>
          (errorResponse .notFound (some "application/json") "Book not found!", state)
      | some book =>
          match bookOwner state book with
          | none =>
              (serverError, state)
          | some owner =>
              (jsonResponse .ok (some "application/json")
                (.object [("book_title", .str book.bookTitle),
                          ("secret", .str book.secretContent),
                          ("owner", .str owner.username)]), state)

end VampiFormal.V1
