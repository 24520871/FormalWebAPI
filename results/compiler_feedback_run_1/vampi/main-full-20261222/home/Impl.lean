import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handleHome : Unit → Common.State → Common.ApiResponse × Common.State :=
  fun _ state =>
    let responseText : String :=
      "{ \"message\": \"VAmPI the Vulnerable API\", \"help\": \"VAmPI is a vulnerable on purpose API. It was created in order to evaluate the efficiency of third party tools in identifying vulnerabilities in APIs but it can also be used in learning/teaching purposes.\", \"vulnerable\":1}"
    (ApiResponse.http HttpStatus.ok (some "application/json") (some (ResponseBody.raw responseText)), state)


end VampiFormal.V1
