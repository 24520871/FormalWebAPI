import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleGetUser : Common.UserRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let sqlQuery := "SELECT * FROM users WHERE username = '" ++ req.username ++ "'"
    match state.environment.sqlLookup sqlQuery with
    | none => (Common.ApiResponse.external "sqlLookup", state)
    | some .exception => (Common.serverError, state)
    | some .noRow =>
        (Common.errorResponse .notFound (some "application/json") "User not found", state)
    | some (.row username email) =>
        let bodyText := "{\"username\": \"" ++ username ++ "\", \"email\": \"" ++ email ++ "\"}"
        (Common.ApiResponse.http .ok (some "application/json") (some (.raw bodyText)), state)

end VampiFormal.V1
