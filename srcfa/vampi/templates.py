"""Fixed transition interface plus actual Lean term-parser/admissibility gate."""
import re

from ..config import ROOT
from ..serialization import safe_read

RUNNER = r'''
import Implementation
open Lean SrcfaVampi
def fixedInterface : Request → Json → Observation := SrcfaVampi.Generated.step
def respond (input : Json) : Except String Json := do
  let caseId ← input.getObjValAs? String "case_id"
  let request ← input.getObjValAs? Request "request"
  let state ← input.getObjVal? "before"
  return Json.mkObj [("case_id", .str caseId), ("outcome", toJson (fixedInterface request state))]
def main : IO UInt32 := do
  match Json.parse (← IO.FS.readFile "Input.json") >>= respond with
  | .ok result => IO.println result.compress; return 0
  | .error message => IO.eprintln message; return 2
'''


def implementation(body):
    # Early filter only. The actual Lean term parser rejects command injection;
    # frontend dependency/declaration auditing and OS isolation remain mandatory.
    if len(body.encode())>65536 or any(x in body for x in ("/-","--","`","#","@[") ):
        raise ValueError("unsupported candidate lexical syntax")
    literals=re.sub(r'"(?:[^"\\]|\\.)*"','""',body)
    forbidden={"import","namespace","end","def","theorem","axiom","sorry","sorryAx","admit","unsafe",
               "partial","opaque","macro","syntax","elab","run_elab","run_meta","by","set_option",
               "attribute","instance","initialize","where","termination_by","decreasing_by",
               "IO","BaseIO","EIO","System","unsafeCast","dbg_trace","dbgTrace","dbg_sleep","dbgSleep","panic","unreachable"}
    tokens=set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*",literals))
    if tokens & forbidden:
        raise ValueError("candidate term outside pure implementation policy")
    return ("import Common\nset_option linter.unusedVariables false\nopen Lean SrcfaVampi\nnamespace SrcfaVampi.Generated\n"
            "def step (req : Request) (state : Json) : Observation :=\n"+body+"\nend SrcfaVampi.Generated\n").encode()


def files(body):
    return {"Body.lean":body.encode(),"Implementation.lean":implementation(body),
            "Common.lean":safe_read(ROOT,"srcfa/vampi/Common.lean"),"Runner.lean":RUNNER.encode(),
            "TermCheck.lean":safe_read(ROOT,"srcfa/vampi/TermCheck.lean"),"Run.lean":b"import Runner\n",
            "Driver.py":safe_read(ROOT,"srcfa/vampi/driver.py"),
            "CandidateAudit.lean":safe_read(ROOT,"benchmarks/vampi/verification/evaluators/CandidateAudit.lean")}
