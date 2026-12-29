import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  let vuln := true
  let ct := some "application/json"
  match Common.validateRequest .login ct body state with
  | .error resp => (resp, state)
  | .ok () =>
    let usernameVal := body.get "username"
    let passwordVal := body.get "password"
    let userResult :=
      match usernameVal with
      | .null => some none
      | .str uname => some (Common.findUser state uname)
      | other =>
        match state.environment.bindPassword other with
        | none => none
        | some (.error _) => none
        | some (.ok uname) => some (Common.findUser state uname)
    match userResult with
    | none => (Common.serverError, state)
    | some userOpt =>
      match userOpt with
      | some user =>
        if passwordVal == .str user.password then
          let token : Common.Token := {
            subject := some user.username
            issuedAt := some state.environment.now
            expiresAt := some (state.environment.now + state.environment.tokenLifetime)
          }
          match state.environment.encodeJwt token with
          | some (.ok tokenStr) =>
            let resp := Common.jsonResponse .ok ct
              (.object [("status", .str "success"), ("message", .str "Successfully logged in."), ("auth_token", .str tokenStr)])
            (resp, state)
          | some (.error _) => (Common.serverError, state)
          | none => (Common.serverError, state)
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
