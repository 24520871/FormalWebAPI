import Lean
import Lean.Util.CollectAxioms

/-! Trusted frontend for candidate proof checking. Candidate source is parsed and
elaborated in its own environment; audit code is never appended to that source.
This is a dependency checker, not an OS sandbox or a task-statement checker. -/
namespace CandidateProofAudit
open Lean Elab

def allowedAxioms : List Name := [`propext, `Classical.choice, `Quot.sound]

/-- Retain anonymous examples as named theorems so their actual proof terms can
be dependency-audited. Only typed, proposition-valued examples are proof inputs. -/
partial def retainExamples (stx : Syntax) (next : Nat) : Except String (Syntax × Nat) := do
  match stx with
  | .node info kind args =>
    if kind == ``Parser.Command.«example» then
      let signature := args[1]!
      if signature[1].isNone then
        throw "Proof examples must have an explicit proposition type"
      let name := Name.mkSimple s!"_proofCheckerExample{next}"
      let declId := mkNode ``Parser.Command.declId #[mkIdent name, mkNullNode #[]]
      let declSig := mkNode ``Parser.Command.declSig #[signature[0], signature[1][0]]
      return (.node info ``Parser.Command.theorem
        #[mkAtomFrom args[0]! "theorem", declId, declSig, args[2]!], next + 1)
    else
      let mut output := #[]
      let mut index := next
      for arg in args do
        let (arg, after) ← retainExamples arg index
        output := output.push arg
        index := after
      return (.node info kind output, index)
  | _ => return (stx, next)

/-- Reject the kernel bypass option based on parsed syntax, ignoring comments
and string contents. A candidate may not turn off kernel checking. -/
partial def hasKernelBypass (stx : Syntax) : Bool :=
  match stx with
  | .ident _ _ name _ => name == `debug.skipKernelTC
  | .node _ _ args => args.any hasKernelBypass
  | _ => false

/-- Count explicit proof declarations, not generated structure/definition lemmas
or theorem syntax merely quoted inside a definition. -/
partial def hasProofCommand (stx : Syntax) : Bool :=
  if stx.isOfKind ``Parser.Command.declaration then
    stx[1].isOfKind ``Parser.Command.theorem
  else
    match stx with
    | .node _ _ args => args.any hasProofCommand
    | _ => false

partial def processCommands (nextExample : Nat := 0) : Frontend.FrontendM Unit := do
  Frontend.updateCmdPos
  let commandState ← Frontend.getCommandState
  let inputCtx ← Frontend.getInputContext
  let parserState ← Frontend.getParserState
  let scope := commandState.scopes.head!
  let context : Parser.ParserModuleContext := {
    env := commandState.env
    options := scope.opts
    currNamespace := scope.currNamespace
    openDecls := scope.openDecls }
  let (command, parserState, messages) :=
    Parser.parseCommand inputCtx context parserState commandState.messages
  Frontend.setParserState parserState
  Frontend.setMessages messages
  if command.isOfKind ``Parser.Command.exit || command.isOfKind ``Parser.Command.import then
    throw (IO.userError "Early exit or an import after the header is not a complete proof submission")
  if hasKernelBypass command then
    throw (IO.userError "Candidate cannot set debug.skipKernelTC")
  let (command, nextExample) ←
    match retainExamples command nextExample with
    | .ok result => pure result
    | .error message => throw (IO.userError message)
  modify fun state => { state with commands := state.commands.push command }
  Frontend.elabCommandAtFrontend command
  unless command.isOfKind ``Parser.Command.eoi do
    processCommands nextExample

def emitDiagnostics (messages : MessageLog) : IO Unit := do
  for message in messages.toList do
    IO.eprint (← message.toString)

def audit (fileName : String) (targets : List Name)
    (contracts : List (Name × Name × Name) := []) (requireProof : Bool := true) : IO Json := do
  let input ← IO.FS.readFile fileName
  let context := Parser.mkInputContext input fileName
  let (header, parserState, headerMessages) ← Parser.parseHeader context
  let options : Options := ({} : Options).setBool `debug.skipKernelTC false
  let (imports, messages) ← Elab.processHeader header options headerMessages context 0
  if messages.hasErrors then
    emitDiagnostics messages
    throw (IO.userError "Candidate import/header failed")
  let initialEnv := imports.setMainModule `CandidateProofInput
  let (_, state) ← (processCommands.run { inputCtx := context }).run {
    commandState := Command.mkState initialEnv messages options
    parserState, cmdPos := parserState.pos }
  emitDiagnostics state.commandState.messages
  if state.commandState.messages.hasErrors then
    throw (IO.userError "Candidate failed Lean elaboration/kernel checking")
  let env := state.commandState.env
  let mut declarations := 0
  let mut declarationNames : Array Name := #[]
  let mut unsafeDeclarations : Array Name := #[]
  let mut proofs : Array Name := #[]
  for (name, info) in env.constants.toList do
    unless initialEnv.contains name do
      declarations := declarations + 1
      declarationNames := declarationNames.push name
      if info.isUnsafe then
        unsafeDeclarations := unsafeDeclarations.push name
      match info with
      | .axiomInfo _ => throw (IO.userError s!"Candidate introduced an axiom: {name}")
      | .thmInfo _ => proofs := proofs.push name
      | _ => pure ()
      -- Compiler-generated unsafe implementations are not proof terms. Axioms
      -- are rejected above even when unsafe; audit every other safe declaration.
      unless info.isUnsafe do
        let (_, dependencies) := ((CollectAxioms.collect name).run env).run {}
        for dependency in dependencies.axioms do
          unless allowedAxioms.contains dependency do
            throw (IO.userError s!"Forbidden dependency {dependency} in {name}")
  if requireProof && (proofs.isEmpty || !state.commands.any hasProofCommand) then
    throw (IO.userError "Candidate must introduce at least one theorem/proof example")
  for target in targets do
    if initialEnv.contains target then
      throw (IO.userError s!"Target is imported, not proved by this candidate: {target}")
    if requireProof then
      unless proofs.contains target do
        throw (IO.userError s!"Missing candidate theorem: {target}")
    else
      unless env.contains target do
        throw (IO.userError s!"Missing candidate declaration: {target}")
  for (target, property, handler) in contracts do
    if initialEnv.contains target || !proofs.contains target then
      throw (IO.userError s!"Contract target must be proved by this candidate: {target}")
    unless initialEnv.contains property && initialEnv.contains handler do
      throw (IO.userError "Contract property and handler must come from fixed input imports")
    let some info := env.find? target
      | throw (IO.userError s!"Missing contract target: {target}")
    let expected := mkApp (mkConst property) (mkConst handler)
    let (same, _, _) ← (Meta.isDefEq info.type expected).toIO
      { fileName, fileMap := context.fileMap } { env }
    unless same do
      throw (IO.userError s!"Theorem type does not match the fixed task contract: {target}")
  return Json.mkObj [
    ("result", toJson "PASS"), ("declarations", toJson declarations),
    ("declaration_names", toJson (declarationNames.map Name.toString)),
    ("unsafe_declarations", toJson (unsafeDeclarations.map Name.toString)),
    ("proofs", toJson (proofs.map Name.toString)),
    ("allowed_axioms", toJson (allowedAxioms.map Name.toString)),
    ("contracts_checked", toJson (contracts.map fun (target, _, _) => target.toString))]

def parseTargets : List String → Except String (List Name × List (Name × Name × Name))
  | [] => .ok ([], [])
  | "--contract" :: target :: property :: handler :: rest => do
    let (targets, contracts) ← parseTargets rest
    return (targets, (target.toName, property.toName, handler.toName) :: contracts)
  | "--contract" :: _ => .error "--contract requires target, property, and handler names"
  | target :: rest => do
    let (targets, contracts) ← parseTargets rest
    return (target.toName :: targets, contracts)

end CandidateProofAudit

def main (args : List String) : IO UInt32 := do
  match args with
  | fileName :: nonce :: targets =>
    try
      Lean.initSearchPath (← Lean.findSysroot)
      let requireProof := targets.head? != some "--declarations"
      let targets := if requireProof then targets else targets.drop 1
      let (targets, contracts) ← match CandidateProofAudit.parseTargets targets with
        | .ok parsed => pure parsed
        | .error message => throw (IO.userError message)
      if !requireProof && !contracts.isEmpty then
        throw (IO.userError "Declaration mode does not accept proof contracts")
      let report ← CandidateProofAudit.audit fileName targets contracts requireProof
      IO.println s!"PROOF_CHECK_RESULT {nonce} {report.compress}"
      return (0 : UInt32)
    catch error =>
      IO.eprintln s!"Candidate proof rejected: {error}"
      return (1 : UInt32)
  | _ =>
    IO.eprintln "Usage: CandidateAudit.lean <candidate.lean> <receipt-nonce> [theorem ...]"
    return 2
