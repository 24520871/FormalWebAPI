import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let empty := Common.emptyState state.environment
    let s1 := empty
    let s2 := { s1 with
      users := Common.initialUsers
      nextUserId := 4 }
    let s3 := { s2 with
      books := (Common.populationBooks s2.environment.initialBookChoices).getD []
      nextBookId := 4 }
    let resp : Common.ApiResponse :=
      .http .ok (some "application/json")
        (some (.raw "{ \"message\": \"Database populated.\" }"))
    (resp, s3)

end VampiFormal.V1
