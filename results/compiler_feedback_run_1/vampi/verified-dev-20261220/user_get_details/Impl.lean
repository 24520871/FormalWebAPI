import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let sqlQuery := "SELECT * FROM users WHERE username = '" ++ req.username ++ "'"
  match state.environment.sqlLookup sqlQuery with
  | none => (Common.ApiResponse.external "SQL query execution", state)
  | some .exception => (Common.serverError, state)
  | some .noRow => (Common.errorResponse .notFound "User not found", state)
  | some (.row username email) =>
    let body := Common.ResponseBody.raw
      ("{\"username\": \"" ++ username ++ "\", \"email\": \"" ++ email ++ "\"}")
    (Common.ApiResponse.http .ok (some body), state)
end VampiFormal.V1
