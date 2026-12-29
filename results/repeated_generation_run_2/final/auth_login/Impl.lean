import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin : Common.BodyRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let body := req.body
    let vuln := true
    let ct := some "application/json"
    match Common.validateRequest .login ct body state with
    | .error err => (err, state)
    | .ok () =>
      let usernameVal := body.get "username"
      let passwordVal := body.get "password"
      let userOpt := match usernameVal with
        | .str u => Common.findUser state u
        | .null => none
        | other => match state.environment.bindPassword other with
          | none => none
          | some (.error _) => none
          | some (.ok u) => Common.findUser state u
      match userOpt with
      | some user =>
        if passwordVal == .str user.password then
          let token : Common.Token := {
            subject := some user.username,
            issuedAt := some state.environment.now,
            expiresAt := some (state.environment.now + state.environment.tokenLifetime),
            algorithm := "HS256",
            signingKey := "random"
          }
          match state.environment.encodeJwt token with
          | some (.ok tok) =>
            (Common.jsonResponse .ok ct (.object [
              ("status", .str "success"),
              ("message", .str "Successfully logged in."),
              ("auth_token", .str tok)
            ]), state)
          | some (.error _) =>
            (Common.errorResponse .ok ct "An error occurred!", state)
          | none =>
            (Common.errorResponse .ok ct "An error occurred!", state)
        else if vuln then
          (Common.errorResponse .ok ct "Password is not correct for the given username.", state)
        else
          (Common.errorResponse .ok ct "Username or Password Incorrect!", state)
      | none =>
        if vuln then
          (Common.errorResponse .ok ct "Username does not exist", state)
        else
          (Common.errorResponse .ok ct "Username or Password Incorrect!", state)

end VampiFormal.V1
