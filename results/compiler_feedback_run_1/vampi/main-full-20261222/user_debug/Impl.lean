import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleDebug : Unit → Common.State → Common.ApiResponse × Common.State :=
  fun _ state =>
    let userEntries : List Value :=
      state.users.map fun user =>
        Value.object
          [ ("username", Value.str user.username)
          , ("password", Value.str user.password)
          , ("email", Value.str user.email)
          , ("admin", Value.bool user.admin) ]
    let body : Value := Value.object [("users", Value.array userEntries)]
    (jsonResponse HttpStatus.ok (some "application/json") body, state)

end VampiFormal.V1
