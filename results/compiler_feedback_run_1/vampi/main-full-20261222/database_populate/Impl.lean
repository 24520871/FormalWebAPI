import VampiFormal.Common.Basic
import VampiFormal.Common.Security
import VampiFormal.Common.State

namespace VampiFormal.V1
open VampiFormal.Common

def handlePopulate : Unit → Common.State → Common.ApiResponse × Common.State
  | _, state =>
    let reset : Common.State :=
      { state with users := [], books := [], nextUserId := 1, nextBookId := 1 }
    let draws : List Nat :=
      match state.environment.initialBookChoices with
      | [a, b, c] => [a, b, c]
      | _ => []
    let rec populate (index : Nat) (remaining : List Nat) (st : Common.State) : Common.State :=
      match remaining with
      | [] => st
      | draw :: rest =>
        let title := "bookTitle" ++ toString draw
        if st.books.any (fun book => book.bookTitle == title) then
          st
        else
          let uid := st.nextUserId
          let username := if index == 0 then "name1" else if index == 1 then "name2" else "admin"
          let password := if index == 1 then "pass2" else "pass1"
          let email := if index == 0 then "mail1@mail.com"
                       else if index == 1 then "mail2@mail.com"
                       else "admin@mail.com"
          let admin := index == 2
          let st1 : Common.State :=
            { st with
              users := st.users ++
                [{ id := uid, username, password, email, admin }],
              nextUserId := uid + 1 }
          { st1 with
            books := st1.books ++
              [{ id := uid, bookTitle := title,
                 secretContent := "secret for " ++ title, userId := some uid }],
            nextBookId := uid + 1 }
    let populated := populate 0 draws reset
    let response : Common.ApiResponse :=
      Common.jsonResponse .ok (some "application/json")
        (.object [("message", .str "Database populated.")])
    (response, populated)


end VampiFormal.V1
