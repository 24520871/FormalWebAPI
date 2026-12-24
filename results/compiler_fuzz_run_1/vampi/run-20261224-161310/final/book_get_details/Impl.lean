import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetBook : Common.BookRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    match Common.authenticate req.authorization state with
    | .rejected message =>
        (Common.errorResponse .unauthorized (some "application/json") message, state)
    | .accepted _ =>
        match findBook state req.title with
        | none =>
            (Common.errorResponse .notFound (some "application/json") "Book not found!", state)
        | some book =>
            match bookOwner state book with
            | none => (Common.serverError, state)
            | some owner =>
                let resp :=
                  Common.jsonResponse .ok (some "application/json")
                    (.object [("book_title", .str book.bookTitle),
                              ("secret", .str book.secretContent),
                              ("owner", .str owner.username)])
                (resp, state)

end VampiFormal.V1
