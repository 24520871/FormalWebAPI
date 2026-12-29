import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListUsers : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let usersJson : Common.Value :=
      .array (state.users.map (fun user =>
        .object [("username", .str user.username), ("email", .str user.email)]))
    let response : Common.ApiResponse :=
      .http .ok (some "application/json") (some (.json (.object [("users", usersJson)])))
    (response, state)

end VampiFormal.V1
