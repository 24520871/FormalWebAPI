import Lean
open Lean

def main : IO UInt32 := do
  let env ← importModules #[{ module := `Common }] {}
  let body ← IO.FS.readFile "Body.lean"
  match Parser.runParserCategory env `term body "Body.lean" with
  | .ok _ => return 0
  | .error message => IO.eprintln message; return 2
