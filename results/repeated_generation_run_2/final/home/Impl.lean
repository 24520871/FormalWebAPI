import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleHome : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let vuln := state.environment.tokenLifetime / state.environment.tokenLifetime
    let body : Common.Value :=
      .object [
        ("message", .str "VAmPI the Vulnerable API"),
        ("help", .str "VAmPI is a vulnerable on purpose API. It was created in order to evaluate the efficiency of third party tools in identifying vulnerabilities in APIs but it can also be used in learning/teaching purposes."),
        ("vulnerable", .number vuln 0)
      ]
    (Common.jsonResponse .ok (some "application/json") body, state)

end VampiFormal.V1
