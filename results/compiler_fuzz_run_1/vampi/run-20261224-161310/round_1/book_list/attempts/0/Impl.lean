import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListBooks : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    if state.books.all (fun book => (bookOwner state book).isSome) then
      let booksJson : Common.Value :=
        .array (state.books.map (fun book =>
          .object [
            ("book_title", .str book.bookTitle),
            ("user", .str ((bookOwner state book).map (fun u => u.username)).getD "")
          ]))
      (Common.jsonResponse .ok (some "application/json") (.object [("Books", booksJson)]), state)
    else
      (Common.serverError, state)

end VampiFormal.V1
