import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let state' : Common.State :=
      { users := Common.initialUsers,
        books := (Common.populationBooks state.environment.initialBookChoices).getD [],
        nextUserId := 4,
        nextBookId := 4,
        environment := state.environment }
    let response : Common.ApiResponse :=
      Common.jsonResponse .ok (some "application/json")
        (.object [("message", .str "Database populated.")])
    (response, state')

end VampiFormal.V1
