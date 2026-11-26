import VampiFormal.Common.Views

/-! Handler-parametric contracts. Import only version-neutral common definitions:
candidate property inputs must not load vulnerable handlers, patches or proofs. -/

namespace VampiFormal.Properties
open Common

abbrev UpdateHandler := UpdateRequest → State → ApiResponse × State
abbrev RegisterHandler := BodyRequest → State → ApiResponse × State
abbrev DeleteHandler := UserRequest → State → ApiResponse × State
abbrev BookHandler := BookRequest → State → ApiResponse × State

/-- Successful writes require an authenticated token bound to the URL account.
This is a security policy, not an assumption that V1 satisfies it. -/
def PasswordOwnerOnly (handler : UpdateHandler) : Prop :=
  ∀ req s, (handler req s).1.successful →
    ∃ token, authenticate req.authorization s = .accepted token ∧
      token.subject = some req.username

/-- Strong frame: no change, or exactly the URL target's password changes;
books, IDs, emails, roles and the semantic environment are preserved. -/
def PasswordFrame (handler : UpdateHandler) : Prop :=
  ∀ req s, (handler req s).2 = s ∨
    ∃ password, (handler req s).2 = setPassword s req.username password

/-- Unlike path consistency, mutation isolation is already true of V1 email. -/
def EmailIsolation (handler : UpdateHandler) : Prop :=
  ∀ req s token subject,
    authenticate req.authorization s = .accepted token → token.subject = some subject →
    (handler req s).2 = s ∨ ∃ email, (handler req s).2 = setEmail s subject email

def EmailPathOwnerOnly (handler : UpdateHandler) : Prop := PasswordOwnerOnly handler

/-- A mismatched authenticated subject is denied with 403 and no mutation. -/
def CrossAccountDenied (handler : UpdateHandler) : Prop :=
  ∀ req s token,
    authenticate req.authorization s = .accepted token → token.subject ≠ some req.username →
    (handler req s).1.status = some .forbidden ∧ (handler req s).2 = s

/-- Every successful deletion is authorized by the actor's pre-state DB role. -/
def DeleteAdminOnly (handler : DeleteHandler) : Prop :=
  ∀ req s, (handler req s).1.successful →
    ∃ token actor, authenticate req.authorization s = .accepted token ∧
      tokenUser s token = some actor ∧ actor.admin = true

def DeleteFrame (handler : DeleteHandler) : Prop :=
  ∀ req s, (handler req s).2 = s ∨ (handler req s).2 = removeUser s req.username

/-- Registration can only append an ordinary member, not change existing roles. -/
def RegisterNoAdmin (handler : RegisterHandler) : Prop :=
  ∀ req s, (handler req s).2 = s ∨
    ∃ username password email,
      (handler req s).2 = insertUser s username password email false

/-- Successful secret disclosure must identify an actual owned DB row and the
correct response. This prevents a proof that merely relabels another owner's data. -/
def BookOwnerOnly (handler : BookHandler) : Prop :=
  ∀ req s, (handler req s).1.successful →
    ∃ token actor book,
      authenticate req.authorization s = .accepted token ∧
      tokenUser s token = some actor ∧ book ∈ s.books ∧
      book.bookTitle = req.title ∧ book.userId = some actor.id ∧
      (handler req s).1 = jsonResponse .ok (Common.bookDetail book actor)

def BookReadOnly (handler : BookHandler) : Prop :=
  ∀ req s, (handler req s).2 = s

/-- Projection policy for the public diagnostic endpoint. Passwords and roles
must not be included, even when the request has no authentication. -/
def DebugPublicOnly (handler : Unit → State → ApiResponse × State) : Prop :=
  ∀ s, handler () s =
    (jsonResponse .ok (.object [("users", .array (s.users.map Common.userSummary))]), s)

end VampiFormal.Properties
