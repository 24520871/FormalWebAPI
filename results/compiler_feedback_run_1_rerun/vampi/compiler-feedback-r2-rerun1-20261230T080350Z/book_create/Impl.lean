import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleAddBook (req : AddBookRequest) (state : State) : ApiResponse × State :=
  match validateRequest .addBook (some "application/json") req.body state with
  | .error resp => (resp, state)
  | .ok () =>
    match authenticate req.authorization state with
    | .rejected message => (errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
      let title := match (req.body.get "book_title").string? with
                   | some s => s
                   | none => ""
      let secret := match (req.body.get "secret").string? with
                    | some s => s
                    | none => ""
      match tokenUser state token with
      | none => (serverError, state)
      | some user =>
        let existing := state.books.find? (fun b => b.userId == some user.id && b.bookTitle == title)
        match existing with
        | some _ => (errorResponse .badRequest (some "application/json") "Book Already exists!", state)
        | none =>
          let newState := insertBook state title secret user.id
          (successMessage (some "application/json") "Book has been added.", newState)

end VampiFormal.V1
