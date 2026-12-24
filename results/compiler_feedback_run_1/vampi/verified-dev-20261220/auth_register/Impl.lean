import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleRegister (req : Common.BodyRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  let body := req.body
  let usernameValue := body.get "username"
  match Common.lookupUserValue usernameValue state with
  | .error resp => (resp, state)
  | .ok existingUser =>
    match existingUser with
    | some _ =>
      (Common.errorResponse .ok "User already exists. Please Log in.", state)
    | none =>
      match Common.validateRequest .register body state with
      | .error resp => (resp, state)
      | .ok () =>
        let username := (usernameValue.string?).getD ""
        let password := (body.get "password").string?.getD ""
        let email := (body.get "email").string?.getD ""
        let newState :=
          if body.has "admin" then
            let admin := (body.get "admin").truthy
            Common.insertUser state username password email admin
          else
            Common.insertUser state username password email false
        (Common.successMessage "Successfully registered. Login to receive an auth token.", newState)
end VampiFormal.V1
