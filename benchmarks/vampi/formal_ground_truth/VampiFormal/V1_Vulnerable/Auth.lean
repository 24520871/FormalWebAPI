import VampiFormal.Common.State

namespace VampiFormal.V1
open Common

abbrev LoginRequest := BodyRequest
abbrev RegisterRequest := BodyRequest

/-- Shared controller, with the single mass-assignment switch made explicit. -/
def registerWithAdmin (allowAdmin : Bool) (req : RegisterRequest) (s : State) : ApiResponse × State :=
  if !req.body.isObject then (serverError, s)
  else
    match lookupUserValue (req.body.get "username") s with
    | .error response => (response, s)
    | .ok (some _) => (errorResponse .ok "User already exists. Please Log in.", s)
    | .ok none =>
      match validateRequest .register req.body s with
      | .error response => (response, s)
      | .ok () =>
        if !s.environment.commitAllowed .register then (serverError, s)
        else
          let username := (req.body.get "username").string?.getD ""
          let password := (req.body.get "password").string?.getD ""
          let email := (req.body.get "email").string?.getD ""
          let admin := allowAdmin && (req.body.get "admin").truthy
          (successMessage "Successfully registered. Login to receive an auth token.",
           insertUser s username password email admin)

/-- Public registration intentionally trusts the extra `admin` property. -/
def handleRegister (req : RegisterRequest) (s : State) : ApiResponse × State :=
  registerWithAdmin true req s

/-- Login neither hashes the password nor hides username/password enumeration.
Issuing a stateless JWT does not change persistent application state. -/
def handleLogin (req : LoginRequest) (s : State) : ApiResponse × State :=
  match validateRequest .login req.body s with
  | .error response => (response, s)
  | .ok () =>
    let username := (req.body.get "username").string?.getD ""
    let password := (req.body.get "password").string?.getD ""
    match findUser s username with
    | none => (errorResponse .ok "Username does not exist", s)
    | some user =>
      if password != user.password then
        (errorResponse .ok "Password is not correct for the given username.", s)
      else
        let token : Token := {
          subject := some user.username
          issuedAt := some s.environment.now
          expiresAt := some (s.environment.now + s.environment.tokenLifetime) }
        match s.environment.encodeJwt token with
        | none => (.external "jwt.encode HS256", s)
        | some (.error _) => (errorResponse .ok "An error occurred!", s)
        | some (.ok raw) =>
          (jsonResponse .ok (.object [("status", .str "success"),
            ("message", .str "Successfully logged in."), ("auth_token", .str raw)]), s)

end VampiFormal.V1
