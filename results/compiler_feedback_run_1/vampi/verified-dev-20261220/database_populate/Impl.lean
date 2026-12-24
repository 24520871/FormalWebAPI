import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let s₀ : Common.State := { state with users := [], books := [], nextUserId := 1, nextBookId := 1 }
    let choices := state.environment.initialBookChoices
    let r0 := choices.getD 0 0
    let r1 := choices.getD 1 0
    let r2 := choices.getD 2 0
    let s₁ : Common.State :=
      if s₀.books.any (fun b => b.bookTitle == "bookTitle" ++ toString r0) then s₀
      else
        let s₁a := Common.insertUser s₀ "name1" "pass1" "mail1@mail.com" false
        Common.insertBook s₁a ("bookTitle" ++ toString r0) ("secret for bookTitle" ++ toString r0) 1
    let s₂ : Common.State :=
      if s₁.users.length < 1 || s₁.books.length < 1 then s₁
      else if s₁.books.any (fun b => b.bookTitle == "bookTitle" ++ toString r1) then s₁
      else
        let s₂a := Common.insertUser s₁ "name2" "pass2" "mail2@mail.com" false
        Common.insertBook s₂a ("bookTitle" ++ toString r1) ("secret for bookTitle" ++ toString r1) 2
    let s₃ : Common.State :=
      if s₂.users.length < 2 || s₂.books.length < 2 then s₂
      else if s₂.books.any (fun b => b.bookTitle == "bookTitle" ++ toString r2) then s₂
      else
        let s₃a := Common.insertUser s₂ "admin" "pass1" "admin@mail.com" true
        Common.insertBook s₃a ("bookTitle" ++ toString r2) ("secret for bookTitle" ++ toString r2) 3
    let response : Common.ApiResponse :=
      if s₃.users.length < 3 || s₃.books.length < 3 then
        Common.serverError
      else
        Common.jsonResponse .ok (.object [("message", .str "Database populated.")])
    (response, s₃)
end VampiFormal.V1
