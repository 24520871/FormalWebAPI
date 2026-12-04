import Lean.Data.Json
import WebApiBench.Common.Json

/-! Conversion between `WebApiBench.JVal` and `Lean.Json`, for replaying real traces (`tests/<api>/traces.json`)
and printing responses. Not meant to be imported by `Spec.lean` / `Impl.lean`.

`partial` is used because `Lean.Json` is a nested inductive over red-black trees; this module is tooling,
the no-`partial` rule applies to the dataset files. -/

namespace WebApiBench.JVal

/-- Objects come out sorted by key (that is how `Lean.Json` stores them). -/
partial def ofLean : Lean.Json → JVal
  | .null => .null
  | .bool b => .bool b
  | .num n => .num n.mantissa n.exponent
  | .str s => .str s
  | .arr xs => .arr (xs.toList.map ofLean)
  | .obj kvs => .obj (kvs.fold (fun acc k v => acc ++ [(k, ofLean v)]) [])

partial def toLean : JVal → Lean.Json
  | .null => .null
  | .bool b => .bool b
  | .num m e => .num ⟨m, e⟩
  | .str s => .str s
  | .arr xs => .arr (xs.map toLean).toArray
  | .obj kvs => Lean.Json.mkObj (kvs.map fun (k, v) => (k, toLean v))

def parse (s : String) : Except String JVal := (Lean.Json.parse s).map ofLean

def render (j : JVal) : String := (toLean j).compress

end WebApiBench.JVal
