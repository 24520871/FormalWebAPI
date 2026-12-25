import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let emptyState := Common.emptyState state.environment
    let s1 := emptyState
    let s2 := Common.insertUser s1 "name1" "pass1" "mail1@mail.com" false
    let s3 := Common.insertUser s2 "name2" "pass2" "mail2@mail.com" false
    let s4 := Common.insertUser s3 "admin" "pass1" "admin@mail.com" true
    let s5 := Common.insertBook s4 ("bookTitle" ++ toString (state.environment.initialBookChoices.getD 0 0))
              ("secret for bookTitle" ++ toString (state.environment.initialBookChoices.getD 0 0)) 1
    let s6 := Common.insertBook s5 ("bookTitle" ++ toString (state.environment.initialBookChoices.getD 1 0))
              ("secret for bookTitle" ++ toString (state.environment.initialBookChoices.getD 1 0)) 2
    let s7 := Common.insertBook s6 ("bookTitle" ++ toString (state.environment.initialBookChoices.getD 2 0))
              ("secret for bookTitle" ++ toString (state.environment.initialBookChoices.getD 2 0)) 3
    let resp := Common.jsonResponse .ok (some "application/json") (.object [("message", .str "Database populated.")])
    (resp, s7)

end VampiFormal.V1
