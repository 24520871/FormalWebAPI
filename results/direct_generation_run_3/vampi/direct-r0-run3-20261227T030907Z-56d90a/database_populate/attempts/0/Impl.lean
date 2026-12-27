import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let empty := Common.emptyState state.environment
    let users := Common.initialUsers
    let books := (Common.populationBooks state.environment.initialBookChoices).getD []
    let newState : Common.State :=
      { users := users
        books := books
        nextUserId := users.foldl (fun largest u => max largest u.id) 0 + 1
        nextBookId := books.foldl (fun largest b => max largest b.id) 0 + 1
        environment := state.environment }
    let resp : Common.ApiResponse :=
      .http .ok (some "application/json")
        (some (.raw "{ \"message\": \"Database populated.\" }"))
    (resp, newState)

end VampiFormal.V1
