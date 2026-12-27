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
          match book.userId with
          | some uid =>
            match state.users.find? (fun u => u.id == uid) with
            | some u => u.username
            | none => ""
          | none => ""
        .object [("book_title", .str book.bookTitle), ("user", .str ownerName)]))
    let response : Common.ApiResponse :=
      .http .ok (some "application/json") (some (.json (.object [("Books", booksJson)])))
    (response, state)

end VampiFormal.V1
