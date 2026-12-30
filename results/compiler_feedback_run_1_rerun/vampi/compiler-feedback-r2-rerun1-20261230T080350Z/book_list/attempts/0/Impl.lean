import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListBooks : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let booksJson : Common.Value :=
      .array (state.books.map (fun book =>
        let ownerName : String :=
          match book.userId.bind (fun uid => state.users.find? (fun u => u.id == uid)) with
          | some user => user.username
          | none => ""
        .object [("book_title", .str book.bookTitle), ("user", .str ownerName)]))
    (Common.jsonResponse .ok (some "application/json") (.object [("Books", booksJson)]), state)

end VampiFormal.V1
