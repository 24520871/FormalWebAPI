import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListBooks : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    -- `get_all_books` performs no token check: the endpoint is unauthenticated.
    -- `Book.json` reads `self.user.username`, so a book whose owner row is gone
    -- (no on-delete cascade) raises AttributeError while serializing → 500.
    if state.books.all (fun book => (bookOwner state book).isSome) then
      let entries := state.books.map fun book =>
        let ownerName : String := ((bookOwner state book).map User.username).getD ""
        Value.object
          [("book_title", Value.str book.bookTitle),
           ("user", Value.str ownerName)]
      (jsonResponse .ok (some "application/json") (Value.object [("Books", Value.array entries)]), state)
    else
      (serverError, state)


end VampiFormal.V1
