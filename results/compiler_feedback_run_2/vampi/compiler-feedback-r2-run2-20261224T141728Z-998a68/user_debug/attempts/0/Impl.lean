import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleDebug : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let debugUsers : List Common.Value :=
      state.users.map (fun user =>
        Common.Value.object
          [("username", Common.Value.str user.username),
           ("password", Common.Value.str user.password),
           ("email", Common.Value.str user.email),
           ("admin", Common.Value.bool user.admin)])
    let responseBody : Common.Value :=
      Common.Value.object [("users", Common.Value.array debugUsers)]
    let response : Common.ApiResponse :=
      Common.jsonResponse .ok (some "application/json") responseBody
    (response, state)

end VampiFormal.V1
