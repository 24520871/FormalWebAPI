import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleHome : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let vuln : Nat := 1
    let responseText :=
      "{ \"message\": \"VAmPI the Vulnerable API\", \"help\": \"VAmPI is a vulnerable on purpose API. It was " ++
      "created in order to evaluate the efficiency of third party tools in identifying vulnerabilities " ++
      "in APIs but it can also be used in learning/teaching purposes.\", \"vulnerable\":" ++
      toString vuln ++ "}"
    (Common.ApiResponse.http .ok (some (ResponseBody.raw responseText)), state)
end VampiFormal.V1
