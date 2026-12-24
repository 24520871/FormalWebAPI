import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let username := req.username
  let sqlQuery := "SELECT * FROM users WHERE username = '" ++ username ++ "'"
  match state.environment.sqlLookup sqlQuery with
  | some (.row resultUsername resultEmail) =>
      let body := Common.ApiResponse.http .ok (some "application/json")
                    (some (.raw ("{\"username\": \"" ++ resultUsername ++ "\", \"email\": \"" ++ resultEmail ++ "\"}")))
      (body, state)
  | _ =>
      (Common.errorResponse .notFound (some "application/json") "User not found", state)

end VampiFormal.V1
