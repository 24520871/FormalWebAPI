import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleRegister (req : Common.BodyRequest) (state : Common.State) :
    Common.ApiResponse × Common.State :=
  match Common.lookupUserValue (req.body.get "username") state with
  | .error resp => (resp, state)
  | .ok (some _) =>
      (Common.errorResponse .ok (some "application/json")
        "User already exists. Please Log in.", state)
  | .ok none =>
      match Common.validateRequest .register (some "application/json") req.body state with
      | .error resp => (resp, state)
      | .ok () =>
          let adminFlag : Bool :=
            if req.body.has "admin" then Common.Value.truthy (req.body.get "admin") else false
          let username := (req.body.get "username").string?.getD ""
          let password := (req.body.get "password").string?.getD ""
          let email := (req.body.get "email").string?.getD ""
          let state' := Common.insertUser state username password email adminFlag
          (Common.successMessage (some "application/json")
            "Successfully registered. Login to receive an auth token.", state')

end VampiFormal.V1
