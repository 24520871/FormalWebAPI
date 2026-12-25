import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let choices : List Nat := state.environment.initialBookChoices
    let spec : List (String × String × String × Bool) :=
      [("name1", "pass1", "mail1@mail.com", false),
       ("name2", "pass2", "mail2@mail.com", false),
       ("admin", "pass1", "admin@mail.com", true)]
    let go (rows : List (String × String × String × Bool)) (idx : Nat) (s : Common.State)
        : Common.ApiResponse × Common.State :=
      match rows with
      | [] =>
        (Common.jsonResponse .ok (some "application/json")
          (.object [("message", .str "Database populated.")]), s)
      | row :: rest =>
        let (username, password, email, admin) := row
        let s1 := Common.insertUser s username password email admin
        let c := choices.getD idx 0
        let title := "bookTitle" ++ toString c
        let secret := "secret for bookTitle" ++ toString c
        if c < 100 && !s1.books.any (fun book => book.bookTitle == title) then
          go rest (idx + 1) (Common.insertBook s1 title secret (idx + 1))
        else
          (Common.serverError, s1)
    go spec 0 (Common.emptyState state.environment)

end VampiFormal.V1
