import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleRegister : Common.BodyRequest → Common.State → Common.ApiResponse × Common.State
  | req, state =>
    let body := req.body
    let usernameVal := body.get "username"
    match Common.lookupUserValue usernameVal state with
    | .error resp => (resp, state)
    | .ok (some _) =>
      (Common.errorResponse .ok (some "application/json") "User already exists. Please Log in.", state)
    | .ok none =>
      match Common.validateRequest .register (some "application/json") body state with
      | .error resp => (resp, state)
      | .ok () =>
        let username := (usernameVal.string?).getD ""
        let passwordVal := body.get "password"
        let emailVal := body.get "email"
        let password := (passwordVal.string?).getD ""
        let email := (emailVal.string?).getD ""
        let adminVal := body.get "admin"
        let isAdmin :=
          if state.environment.commitAllowed .register then
            if Common.Value.has body "admin" then
              Common.Value.truthy adminVal
            else false
          else false
        let newState := Common.insertUser state username password email isAdmin
        (Common.successMessage (some "application/json")
          "Successfully registered. Login to receive an auth token.", newState)

end VampiFormal.V1
