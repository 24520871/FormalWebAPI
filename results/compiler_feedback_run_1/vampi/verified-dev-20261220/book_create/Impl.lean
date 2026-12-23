import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleAddBook (req : AddBookRequest) (state : State) : ApiResponse × State :=
  match validateRequest .addBook req.body state with
  | .error _ => (errorResponse .badRequest "Please provide a proper JSON body.", state)
  | .ok () =>
    match authenticate req.authorization state with
    | .rejected message => (errorResponse .unauthorized message, state)
    | .accepted token =>
      match token.subject with
      | none => (serverError, state)
      | some username =>
        match findUser state username with
        | none => (serverError, state)
        | some user =>
          let bookTitle := match req.body.get "book_title" with
                           | .str s => s
                           | _ => ""
          let existing := state.books.find? (fun b => b.userId == some user.id && b.bookTitle == bookTitle)
          if existing.isSome then
            (errorResponse .badRequest "Book Already exists!", state)
          else
            let secret := match req.body.get "secret" with
                          | .str s => s
                          | _ => ""
            let newState := insertBook state bookTitle secret user.id
            (successMessage "Book has been added.", newState)
end VampiFormal.V1
