import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (request : BodyRequest) (state : State) : ApiResponse × State :=
  let body := request.body
  match validateRequest .login (some "application/json") body state with
  | .error response => (response, state)
  | .ok _ =>
    match lookupUserValue (body.get "username") state with
    | .error response => (response, state)
    | .ok userOption =>
      match userOption with
      | none =>
        (errorResponse .ok (some "application/json") "Username does not exist", state)
      | some user =>
        if body.get "password" == .str user.password then
          let token : Token :=
            { subject := some user.username
              issuedAt := some state.environment.now
              expiresAt := some (state.environment.now + state.environment.tokenLifetime) }
          match state.environment.encodeJwt token with
          | none => (.external "jwt.encode", state)
          | some (.error _) =>
            (errorResponse .ok (some "application/json") "An error occurred!", state)
          | some (.ok authToken) =>
            (jsonResponse .ok (some "application/json")
              (.object [("status", .str "success"),
                        ("message", .str "Successfully logged in."),
                        ("auth_token", .str authToken)]), state)
        else
          (errorResponse .ok (some "application/json")
            "Password is not correct for the given username.", state)

end VampiFormal.V1
