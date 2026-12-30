import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  let ct := some "application/json"
  let vuln := true
  let tokenLifetime := 60
  match Common.validateRequest .login ct body state with
  | .error err => (err, state)
  | .ok () =>
    let usernameVal := body.get "username"
    let passwordVal := body.get "password"
    let usernameStr := usernameVal.string?.getD ""
    let passwordStr := passwordVal.string?.getD ""
    match Common.lookupUserValue usernameVal state with
    | .error err => (err, state)
    | .ok userOpt =>
      match userOpt with
      | some user =>
        if passwordStr == user.password then
          let token : Common.Token := {
            subject := some user.username
            issuedAt := some state.environment.now
            expiresAt := some (state.environment.now + tokenLifetime)
            algorithm := "HS256"
            signingKey := "random"
          }
          match state.environment.encodeJwt token with
          | some (.ok encoded) =>
            (Common.jsonResponse .ok ct (.object [
              ("status", .str "success"),
              ("message", .str "Successfully logged in."),
              ("auth_token", .str encoded)
            ]), state)
          | some (.error _) => (Common.serverError, state)
          | none => (Common.serverError, state)
        else
          if vuln then
            (Common.errorResponse .ok ct "Password is not correct for the given username.", state)
          else
            (Common.errorResponse .ok ct "Username or Password Incorrect!", state)
      | none =>
        if vuln then
          (Common.errorResponse .ok ct "Username does not exist", state)
        else
          (Common.errorResponse .ok ct "Username or Password Incorrect!", state)

end VampiFormal.V1
