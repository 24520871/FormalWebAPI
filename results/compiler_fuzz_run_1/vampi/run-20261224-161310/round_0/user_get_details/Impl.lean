import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let sqlText := "SELECT * FROM users WHERE username = '" ++ req.username ++ "'"
  match state.environment.sqlLookup sqlText with
  | none => (.external "SQL query execution", state)
  | some .exception => (Common.serverError, state)
  | some .noRow =>
      (Common.errorResponse .notFound (some "application/json") "User not found", state)
  | some (.row username email) =>
      let bodyText := "{\"username\": \"" ++ username ++ "\", \"email\": \"" ++ email ++ "\"}"
      (Common.jsonResponse .ok (some "application/json") (.str bodyText), state)

end VampiFormal.V1
