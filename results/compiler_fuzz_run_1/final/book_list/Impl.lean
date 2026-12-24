import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListBooks : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    -- `Book.json` dereferences `self.user.username`; an orphan book (null or
    -- dangling `user_id`) makes `self.user` None, raising an uncaught
    -- AttributeError that Flask turns into a 500.
    match state.books.all (fun book => (bookOwner state book).isSome) with
    | false => (serverError, state)
    | true =>
      let booksJson : Common.Value :=
        .array (state.books.map (fun book =>
          let ownerName : String :=
            match bookOwner state book with
            | some user => user.username
            | none => ""
          .object [("book_title", .str book.bookTitle), ("user", .str ownerName)]))
      let response : Common.ApiResponse :=
        .http .ok (some "application/json") (some (.json (.object [("Books", booksJson)])))
      (response, state)

end VampiFormal.V1
