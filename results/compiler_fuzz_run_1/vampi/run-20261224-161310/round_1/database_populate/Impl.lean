import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let s1 := Common.emptyState state.environment
    let s2 := Common.insertUser s1 "name1" "pass1" "mail1@mail.com" false
    let s3 := Common.insertUser s2 "name2" "pass2" "mail2@mail.com" false
    let s4 := Common.insertUser s3 "admin" "pass1" "admin@mail.com" true
    let choices := state.environment.initialBookChoices
    let t1 := "bookTitle" ++ toString (choices.getD 0 0)
    let t2 := "bookTitle" ++ toString (choices.getD 1 0)
    let t3 := "bookTitle" ++ toString (choices.getD 2 0)
    let rows : List (String × String × Nat) :=
      [(t1, "secret for " ++ t1, 1), (t2, "secret for " ++ t2, 2), (t3, "secret for " ++ t3, 3)]
    let success :=
      Common.jsonResponse .ok (some "application/json") (.object [("message", .str "Database populated.")])
    let rec go : List (String × String × Nat) → Common.State → Common.ApiResponse × Common.State
      | [], st => (success, st)
      | row :: rest, st =>
        match Common.findBook st row.1 with
        | some _ => (Common.serverError, st)
        | none => go rest (Common.insertBook st row.1 row.2.1 row.2.2)
    go rows s4

end VampiFormal.V1
