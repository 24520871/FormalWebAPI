import VampiFormal.Common.State

namespace VampiFormal.Common

/-- Response projections shared by contracts and handlers. These functions only
format data; they do not choose an actor, authorize access, or perform a write. -/
def userSummary (user : User) : Value :=
  .object [("username", .str user.username), ("email", .str user.email)]

def bookDetail (book : Book) (owner : User) : Value :=
  .object [("book_title", .str book.bookTitle), ("secret", .str book.secretContent),
           ("owner", .str owner.username)]

end VampiFormal.Common
