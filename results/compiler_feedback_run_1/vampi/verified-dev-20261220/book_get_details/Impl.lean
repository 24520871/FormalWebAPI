import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetBook : Common.BookRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    match Common.authenticate req.authorization state with
    | .rejected message =>
        (Common.errorResponse .unauthorized message, state)
    | .accepted token =>
        -- vuln=1: Broken Object Level Authorization — no ownership check
        match Common.findBook state req.title with
        | none =>
            (Common.errorResponse .notFound "Book not found!", state)
        | some book =>
            match Common.bookOwner state book with
            | none =>
                -- book.user is None in Python → AttributeError → 500
                (Common.serverError, state)
            | some owner =>
                let body : Common.Value :=
                  .object [
                    ("book_title", .str book.bookTitle),
                    ("secret", .str book.secretContent),
                    ("owner", .str owner.username)
                  ]
                (Common.jsonResponse .ok body, state)
end VampiFormal.V1
