import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleAddBook (req : Common.AddBookRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  match Common.validateRequest .addBook (some "application/json") req.body state with
  | .error err => (err, state)
  | .ok () =>
    match Common.authenticate req.authorization state with
    | .rejected msg =>
      (Common.errorResponse .unauthorized (some "application/json") msg, state)
    | .accepted token =>
      match token.subject with
      | none => (Common.serverError, state)
      | some username =>
        match Common.findUser state username with
        | none => (Common.serverError, state)
        | some user =>
          let bookTitle := (req.body.get "book_title").string?.getD ""
          let secret := (req.body.get "secret").string?.getD ""
          let existing := state.books.find? (fun b => b.userId == some user.id && b.bookTitle == bookTitle)
          match existing with
          | some _ =>
            (Common.errorResponse .badRequest (some "application/json") "Book Already exists!", state)
          | none =>
            let newState := Common.insertBook state bookTitle secret user.id
            (Common.successMessage (some "application/json") "Book has been added.", newState)

end VampiFormal.V1
