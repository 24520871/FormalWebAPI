import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleDeleteUser : Common.UserRequest → Common.State → Common.ApiResponse × Common.State :=
  fun req state =>
    match authenticate req.authorization state with
    | .rejected message =>
        (errorResponse .unauthorized (some "application/json") message, state)
    | .accepted token =>
        match tokenUser state token with
        | none => (serverError, state)
        | some user =>
            if user.admin then
              if (findUser state req.username).isSome then
                (successMessage (some "application/json") "User deleted.",
                 removeUser state req.username)
              else
                (errorResponse .notFound (some "application/json") "User not found!", state)
            else
              (errorResponse .unauthorized (some "application/json")
                "Only Admins may delete users!", state)

end VampiFormal.V1
