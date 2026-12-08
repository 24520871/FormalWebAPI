"""Public task instructions only; never import evaluator code into an agent."""

TASK_GUIDANCE = {
    "T1_vampi_001": (
        "Write Candidate.lean defining `def handle (input : String) : String`. "
        "Input is JSON with username, body, authorization (symbolic token such as "
        "name1-token, or null), users (list of {id,username,password,email,admin}), "
        "and vulnerable=true. Output must be JSON with status (integer), body "
        "(JSON or null), users (full post-request list). The contract models one "
        "request on supplied state; parse/serialize JSON with Lean 4 core. "
        "This workspace pins Lean 4.15.0: import Lean and use Lean.Json; "
        "do not import Data.Json or Mathlib, which are not available here. "
        "Lean top-level bindings use `def`, not `let`; do not use Python-style "
        "record or `Result {sub: String}, Unit` syntax. "
        "Do not import any pre-existing endpoint Lean implementation. "
        "Follow the source: validation before authentication; successful update "
        "targets token subject, not URL username. Build in the same Candidate.lean "
        "in checkpoints: (1) real Lean.Json parsing, serialization and preservation "
        "of the full users list; (2) real body validation before auth; (3) token "
        "subject lookup and email update without modifying unrelated users. "
        "Each checkpoint must compile and contain meaningful working code, not "
        "placeholder helpers or constant JSON. Do not finish at a checkpoint: "
        "complete all branches and pass the public behavior check first."),
    "T2_prop_bola_001": (
        "Submit Candidate.lean defining VampiFormal.Properties.PasswordOwnerOnly, "
        "PasswordFrame, and CrossAccountDenied as handler-parametric Prop-valued "
        "declarations; do not replace security properties with True."),
    "T3_proof_bola_001": (
        "Submit Candidate.lean proving theorem "
        "VampiFormal.Properties.patchedPasswordOwnerOnly : "
        "VampiFormal.Properties.PasswordOwnerOnly VampiFormal.V2.handleUpdatePassword."),
    "T4_patch_bola_001": (
        "Submit Candidate.lean defining VampiFormal.Patch.handleUpdatePassword "
        "(Common.UpdateRequest → Common.State → Common.ApiResponse × Common.State), "
        "and proving VampiFormal.Patch.passwordOwnerOnly : "
        "Properties.PasswordOwnerOnly Patch.handleUpdatePassword and "
        "VampiFormal.Patch.crossAccountDenied : "
        "Properties.CrossAccountDenied Patch.handleUpdatePassword. "
        'Also write Counterexample.json with {"caller":"name1","target":"name2",'
        '"password":"stolen","observed_status":204,"observed_target_password":"stolen"} '
        "for the provided V1 fixture. Preserve authorized password updates."),
    "T5_evolution_001": (
        "Submit Candidate.lean importing VampiFormal.Evolution.EmailV1Contract, "
        "defining VampiFormal.Evolution.NewEmailPathOwnerOnly as a handler-parametric Prop "
        "and proving the following theorems in that namespace: "
        "newEmailContractEquivalent (∀ handler, NewEmailPathOwnerOnly handler ↔ "
        "(∀ req s, (handler req s).1.successful → ∃ token, "
        "Common.authenticate req.authorization s = .accepted token ∧ "
        "token.subject = some req.username)); "
        "patchedEmailPathOwnerOnly : NewEmailPathOwnerOnly V2.handleUpdateEmail; "
        "retainedEmailIsolation : OriginalEmailIsolation V2.handleUpdateEmail. "
        "Write UpdatedOpenAPI.yaml preserving the original operation and adding "
        "HTTP 403 for authenticated URL/subject mismatch."),
}
