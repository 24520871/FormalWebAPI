namespace WebApiBench

/-- JSON value for request / response bodies, shared by every `Spec.lean` and `Impl.lean`.

* Objects are association lists in the order they were written. Lookups return the first match,
  so `setField` replaces by removing the old key first.
* Numbers are decimals `mantissa * 10^(-exponent)`; integers are `num n` (exponent 0).
  Use `JVal.int` to build them.
* Deliberately not `Lean.Json`: its objects are red-black trees, so equal objects need not be `=`, and it has
  no `DecidableEq`. Conversion to / from `Lean.Json` (for real traces) lives in `Common/JsonParse.lean`. -/
inductive JVal where
  | null
  | bool (b : Bool)
  | num (mantissa : Int) (exponent : Nat := 0)
  | str (s : String)
  | arr (xs : List JVal)
  | obj (kvs : List (String × JVal))
  deriving Repr, Inhabited

namespace JVal

/- `deriving DecidableEq` does not support nested inductives in this Lean version, so equality is decided
by hand with mutual structural recursion (kernel-reducible: `decide` works on concrete values). -/
mutual
private def decEqJ : (a b : JVal) → Decidable (a = b)
  | null, null => isTrue rfl
  | null, bool _ | null, num _ _ | null, str _ | null, arr _ | null, obj _ => isFalse (fun h => JVal.noConfusion h)
  | bool x, bool y =>
    if h : x = y then isTrue (h ▸ rfl) else isFalse (fun e => h (JVal.bool.inj e))
  | bool _, null | bool _, num _ _ | bool _, str _ | bool _, arr _ | bool _, obj _ => isFalse (fun h => JVal.noConfusion h)
  | num m e, num m' e' =>
    if h : m = m' ∧ e = e' then isTrue (h.1 ▸ h.2 ▸ rfl)
    else isFalse (fun q => h ⟨(JVal.num.inj q).1, (JVal.num.inj q).2⟩)
  | num _ _, null | num _ _, bool _ | num _ _, str _ | num _ _, arr _ | num _ _, obj _ => isFalse (fun h => JVal.noConfusion h)
  | str x, str y =>
    if h : x = y then isTrue (h ▸ rfl) else isFalse (fun e => h (JVal.str.inj e))
  | str _, null | str _, bool _ | str _, num _ _ | str _, arr _ | str _, obj _ => isFalse (fun h => JVal.noConfusion h)
  | arr xs, arr ys =>
    match decEqL xs ys with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (fun e => h (JVal.arr.inj e))
  | arr _, null | arr _, bool _ | arr _, num _ _ | arr _, str _ | arr _, obj _ => isFalse (fun h => JVal.noConfusion h)
  | obj xs, obj ys =>
    match decEqO xs ys with
    | isTrue h => isTrue (h ▸ rfl)
    | isFalse h => isFalse (fun e => h (JVal.obj.inj e))
  | obj _, null | obj _, bool _ | obj _, num _ _ | obj _, str _ | obj _, arr _ => isFalse (fun h => JVal.noConfusion h)

private def decEqL : (xs ys : List JVal) → Decidable (xs = ys)
  | [], [] => isTrue rfl
  | [], _ :: _ => isFalse (fun h => List.noConfusion h)
  | _ :: _, [] => isFalse (fun h => List.noConfusion h)
  | x :: xs, y :: ys =>
    match decEqJ x y, decEqL xs ys with
    | isTrue h1, isTrue h2 => isTrue (h1 ▸ h2 ▸ rfl)
    | isFalse h1, _ => isFalse (fun h => h1 (List.cons.inj h).1)
    | _, isFalse h2 => isFalse (fun h => h2 (List.cons.inj h).2)

private def decEqO : (xs ys : List (String × JVal)) → Decidable (xs = ys)
  | [], [] => isTrue rfl
  | [], _ :: _ => isFalse (fun h => List.noConfusion h)
  | _ :: _, [] => isFalse (fun h => List.noConfusion h)
  | (k, v) :: xs, (k', v') :: ys =>
    if hk : k = k' then
      match decEqJ v v', decEqO xs ys with
      | isTrue h1, isTrue h2 => isTrue (hk ▸ h1 ▸ h2 ▸ rfl)
      | isFalse h1, _ => isFalse (fun h => h1 (Prod.mk.inj (List.cons.inj h).1).2)
      | _, isFalse h2 => isFalse (fun h => h2 (List.cons.inj h).2)
    else isFalse (fun h => hk (Prod.mk.inj (List.cons.inj h).1).1)
end

instance : DecidableEq JVal := decEqJ

def int (n : Int) : JVal := num n 0

/-- Value of field `k` of an object (first occurrence); `none` for missing fields and non-objects. -/
def field? : JVal → String → Option JVal
  | obj kvs, k => (kvs.find? (·.1 == k)).map (·.2)
  | _, _ => none

def hasField (j : JVal) (k : String) : Bool := (j.field? k).isSome

def str? : JVal → Option String
  | str s => some s
  | _ => none

/-- Integer value (`exponent = 0`); decimals return `none`. -/
def int? : JVal → Option Int
  | num m 0 => some m
  | _ => none

def bool? : JVal → Option Bool
  | bool b => some b
  | _ => none

def arr? : JVal → Option (List JVal)
  | arr xs => some xs
  | _ => none

def obj? : JVal → Option (List (String × JVal))
  | obj kvs => some kvs
  | _ => none

def isNull : JVal → Bool
  | null => true
  | _ => false

def fieldStr? (j : JVal) (k : String) : Option String := (j.field? k).bind str?
def fieldInt? (j : JVal) (k : String) : Option Int := (j.field? k).bind int?
def fieldBool? (j : JVal) (k : String) : Option Bool := (j.field? k).bind bool?

/-- Set field `k` (replacing an existing one) on an object; other values are returned unchanged. -/
def setField : JVal → String → JVal → JVal
  | obj kvs, k, v => obj (kvs.filter (·.1 != k) ++ [(k, v)])
  | j, _, _ => j

/-- Remove field `k` from an object; other values are returned unchanged. -/
def removeField : JVal → String → JVal
  | obj kvs, k => obj (kvs.filter (·.1 != k))
  | j, _ => j

end JVal
end WebApiBench
