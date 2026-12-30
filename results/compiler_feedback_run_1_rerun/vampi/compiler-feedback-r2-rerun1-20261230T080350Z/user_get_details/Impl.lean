import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let username := req.username
  let sql := "SELECT * FROM users WHERE username = '" ++ username ++ "'"
  match state.environment.sqlLookup sql with
  | some (.row foundUsername foundEmail) =>
      let body := Common.ResponseBody.raw
        ("{\"username\": \"" ++ foundUsername ++ "\", \"email\": \"" ++ foundEmail ++ "\"}")
      (Common.ApiResponse.http .ok (some "application/json") (some body), state)
  | some .noRow =>
      (Common.errorResponse .notFound (some "application/json") "User not found", state)
  | some .exception =>
      (Common.serverError, state)
  | none =>
      (Common.ApiResponse.external "sqlLookup", state)

end VampiFormal.V1
