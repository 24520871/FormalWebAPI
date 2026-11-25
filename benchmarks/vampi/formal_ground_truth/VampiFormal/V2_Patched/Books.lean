import VampiFormal.V1_Vulnerable.Books
import VampiFormal.V2_Patched.Users

namespace VampiFormal.V2
open Common

/-- Owner-scoped lookup. Do not disclose whether another user's title exists. -/
def handleGetBook (req : BookRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted token =>
    match tokenUser s token with
    | none => (errorResponse .unauthorized invalidTokenMessage, s)
    | some actor =>
      match s.books.find? (fun book => book.bookTitle == req.title && book.userId == some actor.id) with
      | none => (errorResponse .notFound "Book not found!", s)
      | some book => (jsonResponse .ok (V1.bookDetail book actor), s)

end VampiFormal.V2
