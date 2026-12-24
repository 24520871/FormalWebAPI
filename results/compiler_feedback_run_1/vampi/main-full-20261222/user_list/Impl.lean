import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleListUsers : Unit → Common.State → Common.ApiResponse × Common.State :=
  fun _ state =>
    let userEntries : Common.Value :=
      .array (state.users.map (fun user =>
        .object [("username", .str user.username), ("email", .str user.email)]))
    (Common.jsonResponse .ok (some "application/json") (.object [("users", userEntries)]), state)


end VampiFormal.V1
