import VampiFormal.V1_Vulnerable.Books

namespace VampiFormal.V1
open Common

/-- The upstream home response uses Python's integer vuln flag in raw JSON. -/
def handleHome (_req : Unit) (s : State) : ApiResponse × State :=
  (jsonResponse .ok (.object [
    ("message", .str "VAmPI the Vulnerable API"),
    ("help", .str "VAmPI is a vulnerable on purpose API. It was created in order to evaluate the efficiency of third party tools in identifying vulnerabilities in APIs but it can also be used in learning/teaching purposes."),
    ("vulnerable", .number 1 0)]), s)

/-- Each init_db_users registration commits separately. Preserve previous rows
when a later random book title collides; do not roll back all three inserts. -/
def populateRows : List User → List Nat → State → ApiResponse × State
  | [], [], s => (jsonResponse .ok (.object [("message", .str "Database populated.")]), s)
  | user :: rest, choice :: choices, s =>
    if choice ≥ 100 then (.external "randrange(100) observation outside range", s)
    else
      let title := "bookTitle" ++ toString choice
      if (findBook s title).isSome || !s.environment.commitAllowed .populate then (serverError, s)
      else
        let withUser := insertUser s user.username user.password user.email user.admin
        let withBook := insertBook withUser title ("secret for " ++ title) s.nextUserId
        populateRows rest choices withBook
  | _, _, s => (.external "expected three randrange(100) observations", s)

/-- Unauthenticated destructive reset, with a declared successful DDL boundary. -/
def handlePopulate (_req : Unit) (s : State) : ApiResponse × State :=
  populateRows initialUsers s.environment.initialBookChoices (emptyState s.environment)

end VampiFormal.V1
