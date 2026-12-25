import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  let vuln : Bool := true
  let ct : Option String := some "application/json"
  match Common.validateRequest .login ct body state with
  | .error resp => (resp, state)
  | .ok () =>
    let usernameVal := body.get "username"
    let passwordVal := body.get "password"
    let userResult := Common.lookupUserValue usernameVal state
    match userResult with
    | .error resp => (resp, state)
    | .ok userOpt =>
      match userOpt with
      | some user =>
        if passwordVal == .str user.password then
          let token : Common.Token := {
            subject := some user.username
            issuedAt := some state.environment.now
            expiresAt := some (state.environment.now + state.environment.tokenLifetime)
            algorithm := "HS256"
            signingKey := "random"
          }
          match state.environment.encodeJwt token with
          | some (.ok tokenStr) =>
            let resp := Common.jsonResponse .ok ct
              (.object [("status", .str "success"), ("message", .str "Successfully logged in."), ("auth_token", .str tokenStr)])
            (resp, state)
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
