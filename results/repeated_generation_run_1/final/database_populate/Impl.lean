import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let s := { state with users := [], books := [], nextUserId := 1, nextBookId := 1 }
    let s := { s with users := Common.initialUsers }
    let s := { s with nextUserId := 4 }
    let s := match Common.populationBooks s.environment.initialBookChoices with
      | some books => { s with books := books, nextBookId := 4 }
      | none => s
    (Common.jsonResponse .ok (some "application/json")
      (.object [("message", .str "Database populated.")]), s)

end VampiFormal.V1
