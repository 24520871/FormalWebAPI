import VampiFormal.V1_Vulnerable.Users

namespace VampiFormal.V1
open Common

def bookDetail (book : Book) (owner : User) : Value :=
  .object [("book_title", .str book.bookTitle), ("secret", .str book.secretContent),
           ("owner", .str owner.username)]

def bookSummary (s : State) (book : Book) : Option Value := do
  let owner ← bookOwner s book
  pure (.object [("book_title", .str book.bookTitle), ("user", .str owner.username)])

def handleListBooks (_req : Unit) (s : State) : ApiResponse × State :=
  match s.books.mapM (bookSummary s) with
  | none => (serverError, s)
  | some books => (jsonResponse .ok (.object [("Books", .array books)]), s)

def handleAddBook (req : AddBookRequest) (s : State) : ApiResponse × State :=
  if !schemaAccepts .addBook req.body then
    (errorResponse .badRequest "Please provide a proper JSON body.", s)
  else
    match authenticate req.authorization s with
    | .rejected message => (errorResponse .unauthorized message, s)
    | .accepted token =>
      match token.subject with
      | none => (serverError, s)
      | some subject =>
        let user := findUser s subject
        let title := (req.body.get "book_title").string?.getD ""
        let secret := (req.body.get "secret").string?.getD ""
        -- A missing user makes filter_by(user=None) search for NULL owners.
        let ownerId := user.map User.id
        if s.books.any (fun book => book.userId == ownerId && book.bookTitle == title) then
          (errorResponse .badRequest "Book Already exists!", s)
        else match user with
          | none => (serverError, s)
          | some actor =>
            if (findBook s title).isSome || !s.environment.commitAllowed .addBook then
              (serverError, s)
            else (successMessage "Book has been added.", insertBook s title secret actor.id)

/-- BOLA: accepted token is sufficient, even when sub is absent or stale. -/
def handleGetBook (req : BookRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted _ =>
    match findBook s req.title with
    | none => (errorResponse .notFound "Book not found!", s)
    | some book =>
      match bookOwner s book with
      | none => (serverError, s)
      | some owner => (jsonResponse .ok (bookDetail book owner), s)

end VampiFormal.V1
