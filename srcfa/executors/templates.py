"""Trusted Lean sources. Payloads are generated only from the policy AST."""
from __future__ import annotations

from ..schemas import Interface
from ..verifier.policy import implementation


CODEC = r'''
def decodeInt (j : Lean.Json) : Except String Int := do
  unless (← j.getObjValAs? String "type") == "Int" do throw "expected Int"
  let value ← j.getObjValAs? String "value"
  match value.toInt? with
  | some n => return n
  | none => throw "invalid integer"

def decodeBool (j : Lean.Json) : Except String Bool := do
  unless (← j.getObjValAs? String "type") == "Bool" do throw "expected Bool"
  j.getObjValAs? Bool "value"

def decodeString (j : Lean.Json) : Except String String := do
  unless (← j.getObjValAs? String "type") == "String" do throw "expected String"
  j.getObjValAs? String "value"
'''


def lean_files(body: str, interface: Interface) -> dict[str, bytes]:
    function_type = " → ".join((*interface.input_types, interface.output_type))
    reads = "\n".join(f"  let arg{i} ← decode{typ} (← args.getArrVal? {i})"
                      for i, typ in enumerate(interface.input_types))
    call = " ".join((f"SRCFA.Generated.{interface.lean_name}", *(f"arg{i}" for i in range(len(interface.input_types)))))
    encoded = {"Int": "Lean.Json.str (toString result)", "Bool": "Lean.Json.bool result", "String": "Lean.Json.str result"}[interface.output_type]
    runner = ("import Lean.Data.Json\nimport Implementation\nopen Lean\n"
              f"def srcfaInterface : {function_type} := SRCFA.Generated.{interface.lean_name}\n"
              + CODEC + "\ndef respond (request : Json) : Except String Json := do\n"
              '  let caseId ← request.getObjValAs? String "case_id"\n'
              '  let args ← request.getObjVal? "args"\n'
              f'  unless (← args.getArr?).size == {len(interface.input_types)} do throw "wrong arity"\n'
              + reads + f"\n  let result := {call}\n"
              + f'  let value := Json.mkObj [("type", Json.str "{interface.output_type}"), ("value", {encoded})]\n'
              + '  return Json.mkObj [("schema_version", toJson (1 : Nat)), ("case_id", Json.str caseId),\n'
              + '    ("status", Json.str "OK"), ("outcome", Json.mkObj [("kind", Json.str "RETURN"), ("value", value)])]\n'
              + '''
def main : IO UInt32 := do
  try
    let raw ← IO.FS.readFile "Input.json"
    match Json.parse raw >>= respond with
    | .ok result => IO.println result.compress; return (0 : UInt32)
    | .error message => IO.eprintln message; return (2 : UInt32)
  catch _ => return (3 : UInt32)
''')
    return {"Implementation.lean": implementation(body, interface).encode("utf-8"),
            "Runner.lean": runner.encode("utf-8"), "Run.lean": b"import Runner\n"}
