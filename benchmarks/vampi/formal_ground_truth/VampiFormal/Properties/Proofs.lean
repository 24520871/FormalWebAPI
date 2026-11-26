import VampiFormal.Properties.Fixtures
import VampiFormal.V1_Vulnerable.Main
import VampiFormal.V2_Patched.Books

namespace VampiFormal.Properties
open Common

theorem patchedPasswordOwnerOnly : PasswordOwnerOnly V2.handleUpdatePassword := by
  intro req s success
  cases ha : authenticate req.authorization s with
  | rejected message =>
    simp [V2.handleUpdatePassword, ha, ApiResponse.successful, errorResponse, ApiResponse.status] at success
  | accepted token =>
    by_cases owner : token.subject = some req.username
    · exact ⟨token, rfl, owner⟩
    · simp [V2.handleUpdatePassword, ha, owner, ApiResponse.successful, errorResponse, ApiResponse.status] at success

theorem patchedPasswordCrossAccountDenied : CrossAccountDenied V2.handleUpdatePassword := by
  intro req s token auth mismatch
  simp [V2.handleUpdatePassword, auth, mismatch, errorResponse, ApiResponse.status]

theorem patchedEmailPathOwnerOnly : EmailPathOwnerOnly V2.handleUpdateEmail := by
  intro req s success
  by_cases valid : schemaAccepts .updateEmail req.body = true
  · cases ha : authenticate req.authorization s with
    | rejected message =>
      simp [V2.handleUpdateEmail, valid, ha, ApiResponse.successful, errorResponse, ApiResponse.status] at success
    | accepted token =>
      by_cases owner : token.subject = some req.username
      · exact ⟨token, rfl, owner⟩
      · simp [V2.handleUpdateEmail, valid, ha, owner, ApiResponse.successful, errorResponse, ApiResponse.status] at success
  · simp [V2.handleUpdateEmail, valid, ApiResponse.successful, errorResponse, ApiResponse.status] at success

theorem patchedEmailCrossAccountDenied (req : UpdateRequest) (s : State) (token : Token)
    (valid : schemaAccepts .updateEmail req.body = true)
    (auth : authenticate req.authorization s = .accepted token)
    (mismatch : token.subject ≠ some req.username) :
    (V2.handleUpdateEmail req s).1.status = some .forbidden ∧
    (V2.handleUpdateEmail req s).2 = s := by
  simp [V2.handleUpdateEmail, valid, auth, mismatch, errorResponse, ApiResponse.status]

theorem vulnerableEmailIsolation : EmailIsolation V1.handleUpdateEmail := by
  intro req s token subject auth subjectEq
  unfold V1.handleUpdateEmail
  split
  · exact Or.inl rfl
  · simp only [auth, subjectEq]
    split
    · exact Or.inl rfl
    · exact Or.inl rfl
    · split
      · exact Or.inl rfl
      · split
        · exact Or.inl rfl
        · exact Or.inr ⟨_, rfl⟩

theorem patchedEmailIsolation : EmailIsolation V2.handleUpdateEmail := by
  intro req s token subject auth subjectEq
  unfold V2.handleUpdateEmail
  split
  · exact Or.inl rfl
  · simp only [auth]
    split
    · exact Or.inl rfl
    · rename_i owner
      have pathEq : req.username = subject := by
        exact (by simpa [subjectEq] using owner : subject = req.username).symm
      subst subject
      split
      · exact Or.inl rfl
      · split
        · exact Or.inl rfl
        · split
          · exact Or.inl rfl
          · exact Or.inr ⟨_, rfl⟩

theorem vulnerablePasswordFrame : PasswordFrame V1.handleUpdatePassword := by
  intro req s
  unfold V1.handleUpdatePassword
  repeat' first | exact Or.inl rfl | exact Or.inr ⟨_, rfl⟩ | split

theorem patchedPasswordFrame : PasswordFrame V2.handleUpdatePassword := by
  intro req s
  unfold V2.handleUpdatePassword
  split
  · exact Or.inl rfl
  · split
    · exact Or.inl rfl
    · exact vulnerablePasswordFrame req s

theorem patchedRegisterNoAdmin : RegisterNoAdmin V2.handleRegister := by
  intro req s
  unfold V2.handleRegister V1.registerWithAdmin
  repeat' first | exact Or.inl rfl | exact Or.inr ⟨_, _, _, rfl⟩ | split

theorem vulnerableDeleteAdminOnly : DeleteAdminOnly V1.handleDeleteUser := by
  intro req s success
  cases auth : authenticate req.authorization s with
  | rejected message =>
    simp [V1.handleDeleteUser, auth, ApiResponse.successful, errorResponse, ApiResponse.status] at success
  | accepted token =>
    cases actorEq : tokenUser s token with
    | none =>
      simp [V1.handleDeleteUser, auth, actorEq, serverError, ApiResponse.successful, ApiResponse.status] at success
    | some actor =>
      by_cases admin : actor.admin = true
      · exact ⟨token, actor, rfl, actorEq, admin⟩
      · simp [V1.handleDeleteUser, auth, actorEq, admin, ApiResponse.successful, errorResponse, ApiResponse.status] at success

theorem patchedDeleteAdminOnly : DeleteAdminOnly V2.handleDeleteUser :=
  vulnerableDeleteAdminOnly

theorem vulnerableDeleteFrame : DeleteFrame V1.handleDeleteUser := by
  intro req s
  unfold V1.handleDeleteUser
  repeat' first | exact Or.inl rfl | exact Or.inr rfl | split

theorem patchedDeleteFrame : DeleteFrame V2.handleDeleteUser := vulnerableDeleteFrame

/-- Constructive list-search fact, including membership, rather than a trusted
axiom about the owner-scoped query. -/
theorem findSome {α : Type} (predicate : α → Bool) (xs : List α) (value : α)
    (found : xs.find? predicate = some value) : value ∈ xs ∧ predicate value = true := by
  induction xs with
  | nil => simp at found
  | cons head tail ih =>
    simp only [List.find?_cons] at found
    cases hp : predicate head with
    | false =>
      simp only [hp] at found
      obtain ⟨member, valid⟩ := ih found
      exact ⟨List.mem_cons_of_mem head member, valid⟩
    | true =>
      simp only [hp, Option.some.injEq] at found
      subst value
      exact ⟨List.mem_cons_self head tail, hp⟩

theorem patchedBookOwnerOnly : BookOwnerOnly V2.handleGetBook := by
  intro req s success
  cases auth : authenticate req.authorization s with
  | rejected message =>
    simp [V2.handleGetBook, auth, ApiResponse.successful, errorResponse, ApiResponse.status] at success
  | accepted token =>
    cases actorEq : tokenUser s token with
    | none =>
      simp [V2.handleGetBook, auth, actorEq, ApiResponse.successful, errorResponse, ApiResponse.status] at success
    | some actor =>
      cases bookEq : s.books.find? (fun b => b.bookTitle == req.title && b.userId == some actor.id) with
      | none =>
        simp [V2.handleGetBook, auth, actorEq, bookEq, ApiResponse.successful, errorResponse, ApiResponse.status] at success
      | some book =>
        obtain ⟨member, foundPredicate⟩ := findSome _ _ _ bookEq
        have parts : book.bookTitle = req.title ∧ book.userId = some actor.id := by
          simpa using foundPredicate
        exact ⟨token, actor, book, rfl, actorEq, member, parts.1, parts.2,
          by simp [V2.handleGetBook, auth, actorEq, bookEq]⟩

theorem vulnerableBookReadOnly : BookReadOnly V1.handleGetBook := by
  intro req s
  unfold V1.handleGetBook
  repeat' first | rfl | split

theorem patchedBookReadOnly : BookReadOnly V2.handleGetBook := by
  intro req s
  unfold V2.handleGetBook
  repeat' first | rfl | split

theorem patchedDebugPublicOnly : DebugPublicOnly V2.handleDebug := by
  intro s
  rfl

/-- Concrete witness: token owner name1 changes name2's password. -/
theorem vulnerablePasswordCounterexample :
    authenticate passwordAttack.authorization fixtureState = .accepted (fixtureToken "name1") ∧
    (V1.handleUpdatePassword passwordAttack fixtureState).1.status = some .noContent ∧
    (findUser (V1.handleUpdatePassword passwordAttack fixtureState).2 "name2").map User.password = some "stolen" ∧
    (findUser (V1.handleUpdatePassword passwordAttack fixtureState).2 "name1").map User.password = some "pass1" := by
  decide

theorem vulnerablePasswordNotOwnerOnly : ¬PasswordOwnerOnly V1.handleUpdatePassword := by
  intro policy
  obtain ⟨token, auth, owner⟩ := policy passwordAttack fixtureState
    (Or.inr vulnerablePasswordCounterexample.2.1)
  have same : fixtureToken "name1" = token := Authentication.accepted.inj auth
  subst token
  exact (by decide : (fixtureToken "name1").subject ≠ some passwordAttack.username) owner

theorem patchedPasswordAttackDenied :
    (V2.handleUpdatePassword passwordAttack fixtureState).1.status = some .forbidden ∧
    (V2.handleUpdatePassword passwordAttack fixtureState).2 = fixtureState := by
  exact ⟨by decide, rfl⟩

theorem patchedPasswordAuthorizedSuccess :
    let req := { passwordAttack with username := "name1" }
    (V2.handleUpdatePassword req fixtureState).1.status = some .noContent ∧
    (findUser (V2.handleUpdatePassword req fixtureState).2 "name1").map User.password = some "stolen" := by
  decide

/-- Negative control: the V1 email URL does NOT select the mutated account. -/
theorem vulnerableEmailIgnoresPath :
    (V1.handleUpdateEmail emailMismatch fixtureState).1.status = some .noContent ∧
    (findUser (V1.handleUpdateEmail emailMismatch fixtureState).2 "name1").map User.email = some "new@mail.com" ∧
    (findUser (V1.handleUpdateEmail emailMismatch fixtureState).2 "name2").map User.email = some "mail2@mail.com" := by
  decide

theorem vulnerableEmailNotPathOwnerOnly : ¬EmailPathOwnerOnly V1.handleUpdateEmail := by
  intro policy
  obtain ⟨token, auth, owner⟩ := policy emailMismatch fixtureState
    (Or.inr vulnerableEmailIgnoresPath.1)
  have same : fixtureToken "name1" = token := Authentication.accepted.inj auth
  subst token
  exact (by decide : (fixtureToken "name1").subject ≠ some emailMismatch.username) owner

theorem patchedEmailMismatchDenied :
    (V2.handleUpdateEmail emailMismatch fixtureState).1.status = some .forbidden ∧
    (V2.handleUpdateEmail emailMismatch fixtureState).2 = fixtureState := by
  exact ⟨by decide, rfl⟩

theorem patchedEmailAuthorizedSuccess :
    let req := { emailMismatch with username := "name1" }
    (V2.handleUpdateEmail req fixtureState).1.status = some .noContent ∧
    (findUser (V2.handleUpdateEmail req fixtureState).2 "name1").map User.email = some "new@mail.com" := by
  decide

theorem noContentWireBody :
    (V1.handleUpdateEmail emailMismatch fixtureState).1.onWire = .http .noContent none := by
  rfl

theorem vulnerableBookCounterexample :
    (V1.handleGetBook bookAttack fixtureState).1 = jsonResponse .ok (.object [
      ("book_title", .str "bookTitle85"), ("secret", .str "secret for bookTitle85"),
      ("owner", .str "name2")]) := by
  rfl

theorem vulnerableBookNotOwnerOnly : ¬BookOwnerOnly V1.handleGetBook := by
  intro policy
  obtain ⟨token, actor, book, auth, actorEq, member, title, owner, _⟩ :=
    policy bookAttack fixtureState (Or.inl (by rfl))
  have sameToken : fixtureToken "name1" = token := Authentication.accepted.inj auth
  subst token
  have sameActor : fixtureCaller = actor := Option.some.inj actorEq
  subst actor
  change book ∈ [
    { id := 1, bookTitle := "bookTitle77", secretContent := "secret for bookTitle77", userId := some 1 },
    { id := 2, bookTitle := "bookTitle85", secretContent := "secret for bookTitle85", userId := some 2 },
    { id := 3, bookTitle := "bookTitle47", secretContent := "secret for bookTitle47", userId := some 3 }] at member
  simp only [List.mem_cons, List.not_mem_nil, or_false] at member
  rcases member with firstBook | secondBook | thirdBook
  · subst book
    exact (by decide : ("bookTitle77" : String) ≠ bookAttack.title) title
  · subst book
    exact (by decide : (some 2 : Option Nat) ≠ some fixtureCaller.id) owner
  · subst book
    exact (by decide : ("bookTitle47" : String) ≠ bookAttack.title) title

theorem patchedBookAttackDenied :
    (V2.handleGetBook bookAttack fixtureState).1.status = some .notFound := by
  decide

theorem patchedBookAuthorizedSuccess :
    (V2.handleGetBook { bookAttack with title := "bookTitle77" } fixtureState).1.status = some .ok := by
  decide

theorem vulnerableMassAssignmentCounterexample :
    (findUser (V1.handleRegister massAssignment fixtureState).2 "attacker").map User.admin = some true := by
  decide

theorem vulnerableRegisterNotSafe : ¬RegisterNoAdmin V1.handleRegister := by
  intro policy
  have observed := vulnerableMassAssignmentCounterexample
  rcases policy massAssignment fixtureState with unchanged | ⟨username, password, email, inserted⟩
  · rw [unchanged] at observed
    contradiction
  · have impossible := congrArg (fun state => (state.users.get? 3).map User.admin) inserted
    change (some true : Option Bool) = some false at impossible
    contradiction

theorem patchedMassAssignmentRegistersMember :
    (V2.handleRegister massAssignment fixtureState).1.status = some .ok ∧
    (findUser (V2.handleRegister massAssignment fixtureState).2 "attacker").map User.admin = some false := by
  decide

/-- The optional field need not be boolean; the string "false" is truthy. -/
theorem vulnerableNonBooleanAdmin :
    let req : BodyRequest := { body := .object [
      ("username", .str "attacker"), ("password", .str "chosen"),
      ("email", .str "a@mail.com"), ("admin", .str "false")] }
    (findUser (V1.handleRegister req fixtureState).2 "attacker").map User.admin = some true := by
  decide

def vulnerableRegisteredState : State := (V1.handleRegister massAssignment fixtureState).2
def patchedRegisteredState : State := (V2.handleRegister massAssignment fixtureState).2

theorem vulnerablePrivilegeEscalationTrace :
    (V1.handleLogin attackerLogin vulnerableRegisteredState).1 = jsonResponse .ok (.object [
      ("status", .str "success"), ("message", .str "Successfully logged in."),
      ("auth_token", .str "attacker-token")]) ∧
    (V1.handleDeleteUser attackerDelete vulnerableRegisteredState).1.status = some .ok ∧
    findUser (V1.handleDeleteUser attackerDelete vulnerableRegisteredState).2 "name2" = none := by
  exact ⟨rfl, by decide, by decide⟩

theorem patchedPrivilegeEscalationBlocked :
    (V2.handleDeleteUser attackerDelete patchedRegisteredState).1.status = some .unauthorized ∧
    (V2.handleDeleteUser attackerDelete patchedRegisteredState).2 = patchedRegisteredState := by
  exact ⟨by decide, rfl⟩

theorem adminDeletionStillSucceeds :
    let req : UserRequest := { authorization := some "Bearer admin-token", username := "name2" }
    (V2.handleDeleteUser req fixtureState).1.status = some .ok ∧
    findUser (V2.handleDeleteUser req fixtureState).2 "name2" = none ∧
    (V2.handleDeleteUser req fixtureState).2.books = fixtureState.books := by
  decide

theorem vulnerableDebugCounterexample :
    firstPublicUserField (V1.handleDebug () fixtureState).1 "password" = .str "pass1" := by
  rfl

theorem vulnerableDebugNotPublicOnly : ¬DebugPublicOnly V1.handleDebug := by
  intro policy
  have observed := congrArg (fun pair => firstPublicUserField pair.1 "password") (policy fixtureState)
  change Value.str "pass1" = Value.null at observed
  cases observed

theorem patchedDebugNoPassword :
    firstPublicUserField (V2.handleDebug () fixtureState).1 "password" = .null := by
  rfl

theorem loginEnumerationCounterexample :
    (V1.handleLogin { body := .object [("username", .str "missing"), ("password", .str "bad")] } fixtureState).1 =
      errorResponse .ok "Username does not exist" ∧
    (V1.handleLogin { body := .object [("username", .str "name1"), ("password", .str "bad")] } fixtureState).1 =
      errorResponse .ok "Password is not correct for the given username." := by
  exact ⟨rfl, rfl⟩

theorem sqlInjectionCounterexample :
    (V1.handleGetUser { authorization := none, username := "' OR 1=1 --" } fixtureState).1 =
      .http .ok (some (.raw "{\"username\": \"name1\", \"email\": \"mail1@mail.com\"}")) := by
  rfl

theorem forgedAdminTokenAccepted :
    authenticate (some "NotBearer forged-admin-token ignored") fixtureState = .accepted (fixtureToken "admin") := by
  decide

theorem expiredTokenRejected :
    authenticate (some "Bearer expired-token") fixtureState = .rejected expiredTokenMessage := by
  decide

theorem noSubjectTokenCanReadOthersBook :
    (V1.handleGetBook { bookAttack with authorization := some "Bearer no-sub-token" } fixtureState).1.status = some .ok := by
  decide

theorem invalidBodyBeforeAuthentication :
    (V1.handleUpdateEmail { emailMismatch with authorization := none, body := .object [] } fixtureState).1.status = some .badRequest := by
  decide

theorem globalTitleConstraintNotOwnerDuplicate :
    let req : AddBookRequest := {
      authorization := some "Bearer name1-token"
      body := .object [("book_title", .str "bookTitle85"), ("secret", .str "new secret")] }
    (V1.handleAddBook req fixtureState).1.status = some .internalServerError := by
  decide

theorem randomCollisionPreservesFirstCommit :
    let env := { fixtureEnvironment with initialBookChoices := [7, 7, 8] }
    let result := V1.handlePopulate () (initState env)
    result.1.status = some .internalServerError ∧ result.2.users.length = 1 ∧ result.2.books.length = 1 := by
  decide

theorem unobservedRegexNotInventedRejection :
    let req := { emailMismatch with body := .object [("email", .str "unobserved@example.org")] }
    (V1.handleUpdateEmail req fixtureState).1 = .external "Python re.search vulnerable email regex" := by
  rfl

end VampiFormal.Properties
