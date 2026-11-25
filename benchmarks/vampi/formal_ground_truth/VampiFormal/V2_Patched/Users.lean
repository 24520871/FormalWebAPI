import VampiFormal.V1_Vulnerable.Users

namespace VampiFormal.V2
open Common

/-- Benchmark V2 policy: ignore any supplied admin field, including truthy
non-booleans. Preserve source validation/duplicate handling through V1. -/
def handleRegister (req : BodyRequest) (s : State) : ApiResponse × State :=
  V1.registerWithAdmin false req s

/-- ASCII-only, bounded-work validator: exactly one @, nonempty alphanumeric
local/domain components, a 2..9-letter final label. This is an intentional V2
contract, not a claim of equivalence with the vulnerable Python regex. -/
def linearEmailValid (email : String) : Bool :=
  match splitOnChar email '@' with
  | [localPart, domain] =>
    let labels := splitOnChar domain '.'
    !localPart.isEmpty &&
    localPart.toList.all (fun c => c.isAlphanum && c.toNat < 128 || c == '.' || c == '_' || c == '-') &&
    labels.length ≥ 2 &&
    labels.all (fun label => !label.isEmpty &&
      label.toList.all (fun c => (c.isAlphanum && c.toNat < 128) || c == '-')) &&
    (labels.getLast!).length ≥ 2 && (labels.getLast!).length ≤ 9 &&
    (labels.getLast!).toList.all (fun c => c.isAlpha && c.toNat < 128)
  | _ => false

/-- Require path ownership before delegating to the subject-based write logic.
V2 replaces only the regex observation with its explicit linear validator. -/
def handleUpdateEmail (req : UpdateRequest) (s : State) : ApiResponse × State :=
  if !schemaAccepts .updateEmail req.body then
    (errorResponse .badRequest "Please provide a proper JSON body.", s)
  else match authenticate req.authorization s with
    | .rejected message => (errorResponse .unauthorized message, s)
    | .accepted token =>
      if token.subject != some req.username then
        (errorResponse .forbidden "URL username must match authenticated subject.", s)
      else
        let email := (req.body.get "email").string?.getD ""
        if !linearEmailValid email then
          (errorResponse .badRequest "Please Provide a valid email address.", s)
        else match findUser s req.username with
          | none => (serverError, s)
          | some user =>
            if !s.environment.commitAllowed .updateEmail then (serverError, s)
            else (V1.emailUpdatedResponse user.username email, setEmail s req.username email)

/-- Repair BOLA, including signed tokens with no subject. Accepted legacy
payload and DB binding behavior are retained for an authorized target. -/
def handleUpdatePassword (req : UpdateRequest) (s : State) : ApiResponse × State :=
  match authenticate req.authorization s with
  | .rejected message => (errorResponse .unauthorized message, s)
  | .accepted token =>
    if token.subject != some req.username then
      (errorResponse .forbidden "Only the account owner may change the password.", s)
    else V1.handleUpdatePassword req s

/-- Existing admin-only authorization remains in force. V2's registration repair
closes public self-promotion; the inherited weak JWT key is explicitly residual. -/
def handleDeleteUser (req : UserRequest) (s : State) : ApiResponse × State :=
  V1.handleDeleteUser req s

/-- Public diagnostic output is reduced to the public user representation. -/
def handleDebug (req : Unit) (s : State) : ApiResponse × State :=
  V1.handleListUsers req s

end VampiFormal.V2
