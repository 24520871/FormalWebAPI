/-! Tables: the in-model counterpart of database tables, ORM repositories and in-memory collections.

A `Table α` is a list of rows plus the next generated id. Operations are generic over the ORM:
`findByKey?`, `findBy`, `existsBy`, `count`, `insert`, `upsert`, `deleteBy`… cover what Spring Data
(`findById`, `save`, `deleteById`, derived queries), SQLAlchemy, Django ORM or a `List` field in a service
do. Custom queries (`@Query`, raw SQL) are translated by the model into functions built from these.

Conventions
* Row order is insertion order; `upsert` keeps the position of a replaced row.
* `AutoId`: rows whose key is a generated natural number. Key `0` means "not assigned yet"
  (JPA: `null` id before `persist`). `insertAuto` assigns `nextId` and increments it, like an identity column. -/

namespace WebApiBench

/-- Rows with a key of type `κ` (the primary key or the field the table is indexed by). -/
class HasKey (α : Type) (κ : outParam Type) where
  key : α → κ

/-- Rows with a generated natural-number key. -/
class AutoId (α : Type) extends HasKey α Nat where
  withId : α → Nat → α

structure Table (α : Type) where
  rows   : List α := []
  nextId : Nat := 1
  deriving Repr, DecidableEq, Inhabited

namespace Table
variable {α κ : Type}

def empty : Table α := {}

def all (t : Table α) : List α := t.rows

def count (t : Table α) : Nat := t.rows.length

/-- Rows satisfying `p`, in table order. -/
def findBy (t : Table α) (p : α → Bool) : List α := t.rows.filter p

/-- First row satisfying `p`. -/
def findFirstBy? (t : Table α) (p : α → Bool) : Option α := t.rows.find? p

def existsBy (t : Table α) (p : α → Bool) : Bool := t.rows.any p

def countBy (t : Table α) (p : α → Bool) : Nat := (t.rows.filter p).length

def findByKey? [HasKey α κ] [BEq κ] (t : Table α) (k : κ) : Option α :=
  t.rows.find? (HasKey.key · == k)

def existsByKey [HasKey α κ] [BEq κ] (t : Table α) (k : κ) : Bool :=
  t.rows.any (HasKey.key · == k)

/-- Append a row as given (no key check). -/
def append (t : Table α) (r : α) : Table α := { t with rows := t.rows ++ [r] }

/-- Replace the row with the same key, or append if there is none. -/
def upsert [HasKey α κ] [BEq κ] (t : Table α) (r : α) : Table α :=
  if t.existsByKey (HasKey.key r) then
    { t with rows := t.rows.map fun x => if HasKey.key x == HasKey.key r then r else x }
  else t.append r

/-- Replace the row with the same key; no-op if there is none. -/
def update [HasKey α κ] [BEq κ] (t : Table α) (r : α) : Table α :=
  { t with rows := t.rows.map fun x => if HasKey.key x == HasKey.key r then r else x }

/-- Insert with a fresh generated id (`nextId`); returns the stored row. -/
def insertAuto [AutoId α] (t : Table α) (r : α) : Table α × α :=
  let r' := AutoId.withId r t.nextId
  ({ rows := t.rows ++ [r'], nextId := t.nextId + 1 }, r')

/-- JPA-style `save`: key `0` (unassigned) inserts with a generated id, otherwise `upsert`.
    Returns the stored row. -/
def save [AutoId α] (t : Table α) (r : α) : Table α × α :=
  if HasKey.key r == 0 then t.insertAuto r else (t.upsert r, r)

/-- Remove all rows satisfying `p`. -/
def deleteBy (t : Table α) (p : α → Bool) : Table α := { t with rows := t.rows.filter (!p ·) }

def deleteByKey [HasKey α κ] [BEq κ] (t : Table α) (k : κ) : Table α :=
  t.deleteBy (HasKey.key · == k)

/-- Remove the row with the same key as `r`. -/
def delete [HasKey α κ] [BEq κ] (t : Table α) (r : α) : Table α := t.deleteByKey (HasKey.key r)

/-- Apply `f` to every row satisfying `p` (bulk `UPDATE … WHERE`). -/
def modifyBy (t : Table α) (p : α → Bool) (f : α → α) : Table α :=
  { t with rows := t.rows.map fun x => if p x then f x else x }

/-- Remove every row (`deleteAll`). The id counter is kept, as in an identity column. -/
def clear (t : Table α) : Table α := { t with rows := [] }

end Table
end WebApiBench
