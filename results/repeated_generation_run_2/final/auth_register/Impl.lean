import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleRegister (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  let usernameVal := body.get "username"
  match Common.lookupUserValue usernameVal state with
  | .error err => (err, state)
  | .ok (some _) =>
      (Common.errorResponse .ok (some "application/json") "User already exists. Please Log in.", state)
  | .ok none =>
      match Common.validateRequest .register (some "application/json") body state with
      | .error err => (err, state)
      | .ok () =>
          let username := (usernameVal.string?).getD ""
          let password := (body.get "password").string?.getD ""
          let email := (body.get "email").string?.getD ""
          let admin : Bool :=
            if state.environment.commitAllowed .register then
              if body.has "admin" then
                (body.get "admin").truthy
              else false
            else false
          let newState := Common.insertUser state username password email admin
          ((Common.successMessage (some "application/json")
              "Successfully registered. Login to receive an auth token."), newState)

end VampiFormal.V1
