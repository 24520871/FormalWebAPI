import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let empty := Common.emptyState state.environment
    let resp := Common.jsonResponse .ok (some "application/json")
      (.object [("message", .str "Database populated.")])
    (resp, empty)

end VampiFormal.V1
