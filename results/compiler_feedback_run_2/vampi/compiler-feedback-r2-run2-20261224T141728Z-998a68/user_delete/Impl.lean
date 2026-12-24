import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleDeleteUser (req : Common.UserRequest) (state : Common.State) : Common.ApiResponse × Common.State :=
  match Common.authenticate req.authorization state with
  | .rejected message =>
      (Common.errorResponse .unauthorized (some "application/json") message, state)
  | .accepted token =>
      match token.subject >>= (Common.findUser state) with
      | none => (Common.serverError, state)
      | some user =>
          if user.admin then
            let deleted := Common.findUser state req.username |>.isSome
            if deleted then
              (Common.successMessage (some "application/json") "User deleted.",
               Common.removeUser state req.username)
            else
              (Common.errorResponse .notFound (some "application/json") "User not found!", state)
          else
            (Common.errorResponse .unauthorized (some "application/json") "Only Admins may delete users!", state)

end VampiFormal.V1
