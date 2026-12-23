import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleAddBook (request : Common.AddBookRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  match Common.validateRequest .addBook (some "application/json") request.body state with
  | .error response => (response, state)
  | .ok () =>
    match Common.authenticate request.authorization state with
    | .rejected message => (Common.errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
      let title := (request.body.get "book_title").string?.getD ""
      let secret := (request.body.get "secret").string?.getD ""
      match Common.tokenUser state token with
      | none =>
        -- `user` is None: filter_by(user=None) matches books with a NULL owner;
        -- otherwise `user.id` raises AttributeError (uncaught → 500).
        match state.books.find? (fun book => book.bookTitle == title && book.userId.isNone) with
        | some _ => (Common.errorResponse .badRequest (some "application/json") "Book Already exists!", state)
        | none => (Common.serverError, state)
      | some user =>
        -- Owner-scoped duplicate check, while the schema column is globally unique.
        match state.books.find? (fun book => book.bookTitle == title && book.userId == some user.id) with
        | some _ => (Common.errorResponse .badRequest (some "application/json") "Book Already exists!", state)
        | none =>
          (Common.successMessage (some "application/json") "Book has been added.",
           Common.insertBook state title secret user.id)


end VampiFormal.V1
