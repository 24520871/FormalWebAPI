import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleDeleteUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  match Common.authenticate req.authorization state with
  | .rejected message => (Common.errorResponse .unauthorized message, state)
  | .accepted token =>
    match token.subject with
    | none => (Common.serverError, state)
    | some sub =>
      match Common.findUser state sub with
      | none => (Common.serverError, state)
      | some user =>
        if user.admin then
          let deleted := (Common.findUser state req.username).isSome
          if deleted then
            (Common.successMessage "User deleted.", Common.removeUser state req.username)
          else
            (Common.errorResponse .notFound "User not found!", state)
        else
          (Common.errorResponse .unauthorized "Only Admins may delete users!", state)
end VampiFormal.V1
