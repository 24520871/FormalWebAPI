import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleLogin (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body : Common.Value := req.body
  let ct : Option String := some "application/json"
  let vuln : Bool := true
  let tokenLifetime : Int := 60
  match Common.validateRequest .login ct body state with
  | .error err => (err, state)
  | .ok () =>
    let usernameVal : Common.Value := body.get "username"
    let passwordVal : Common.Value := body.get "password"
    let userResult : Except Common.ApiResponse (Option Common.User) :=
      match usernameVal with
      | .str uname => .ok (Common.findUser state uname)
      | .null => .ok none
      | other =>
        match state.environment.bindPassword other with
        | none => .error (.external "SQLite parameter binding")
        | some (.error _) => .error Common.serverError
        | some (.ok uname) => .ok (Common.findUser state uname)
    match userResult with
    | .error err => (err, state)
    | .ok userOpt =>
      match userOpt with
      | some user =>
        if passwordVal == (.str user.password) then
          let token : Common.Token :=
            { subject := some user.username
              issuedAt := some state.environment.now
              expiresAt := some (state.environment.now + tokenLifetime)
              algorithm := "HS256"
              signingKey := "random" }
          match state.environment.encodeJwt token with
          | some (.ok tokenStr) =>
            (Common.jsonResponse .ok ct
              (.object [("status", .str "success"),
                        ("message", .str "Successfully logged in."),
                        ("auth_token", .str tokenStr)]),
             state)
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
