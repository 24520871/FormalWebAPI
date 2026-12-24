import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  match Common.validateRequest .login body state with
  | .error resp => (resp, state)
  | .ok () =>
    let usernameVal := body.get "username"
    let passwordVal := body.get "password"
    match Common.lookupUserValue usernameVal state with
    | .error resp => (resp, state)
    | .ok userOpt =>
      match userOpt with
      | some user =>
        match Common.bindPasswordValue state passwordVal with
        | none => (Common.serverError, state)
        | some (.error _) => (Common.serverError, state)
        | some (.ok passwordStr) =>
          if passwordStr == user.password then
            let token : Common.Token :=
              { subject := some user.username
                issuedAt := some state.environment.now
                expiresAt := some (state.environment.now + state.environment.tokenLifetime) }
            match state.environment.encodeJwt token with
            | none => (Common.serverError, state)
            | some (.error _) => (Common.serverError, state)
            | some (.ok tokenStr) =>
              (Common.jsonResponse .ok
                (.object [("status", .str "success"),
                          ("message", .str "Successfully logged in."),
                          ("auth_token", .str tokenStr)]), state)
          else
            (Common.errorResponse .ok "Password is not correct for the given username.", state)
      | none =>
        (Common.errorResponse .ok "Username does not exist", state)
end VampiFormal.V1
