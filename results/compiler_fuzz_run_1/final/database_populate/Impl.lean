import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let env := state.environment
    let s0 := Common.emptyState env
    let ch := env.initialBookChoices
    let a := ch.getD 0 0
    let b := ch.getD 1 0
    let c := ch.getD 2 0
    let s1 := Common.insertUser s0 "name1" "pass1" "mail1@mail.com" false
    let s2 := Common.insertBook s1 ("bookTitle" ++ toString a) ("secret for bookTitle" ++ toString a) 1
    if b == a then
      (Common.serverError, s2)
    else
      let s3 := Common.insertUser s2 "name2" "pass2" "mail2@mail.com" false
      let s4 := Common.insertBook s3 ("bookTitle" ++ toString b) ("secret for bookTitle" ++ toString b) 2
      if c == a || c == b then
        (Common.serverError, s4)
      else
        let s5 := Common.insertUser s4 "admin" "pass1" "admin@mail.com" true
        let s6 := Common.insertBook s5 ("bookTitle" ++ toString c) ("secret for bookTitle" ++ toString c) 3
        (Common.jsonResponse .ok (some "application/json")
          (.object [("message", .str "Database populated.")]), s6)

end VampiFormal.V1
