# Held-out inputs for VAmPI: how they were made

- **Author:** a Claude agent session (Claude Code), model ID `claude-opus-5-6`. No person edited the generator or the files.
- **Date:** 2026-12-29. **Seed:** 20261229.
- **Command:** `python heldout_generate.py --seed 20261229 --out inputs/frozen`
- **Versions:** Python 3.11.16, SQLite 3.53.1 (of that Python), connexion 2.14.2, flask 2.2.2, werkzeug 2.2.3, flask-sqlalchemy 3.0.3,
  sqlalchemy 2.0.2, jsonschema 4.17.3, PyJWT 2.6.0, coverage 7.18.0. Hypothesis 6.173.3 is installed but not used.
- **Randomness:** only `random.Random` of the standard library, one stream per seed, endpoint and scenario; the generator refuses
  any Python other than 3.11. Tokens in raw headers are signed in the generator, so no library version changes the bytes.

## Independence

The author worked in a folder outside the repository that held only the files the brief allows, was told not to open the
repository, its history or other folders, and did not. **This rests on instructions, not on a sandbox:** the repository was on the
same machine and nothing technical prevented access. No re-implementation, earlier test input, result or report was seen.
Three things the author did see besides the files below, because the session shows them automatically: the project's `CLAUDE.md`
(goals, rules, repository layout, the size of the earlier input set), the titles of the last five commits, and a few chat messages about starting this
task. None of these holds an input
or a re-implementation. The scenarios were tuned only against the real app's answers and `coverage_check.py`.

Files read (all inside the package):
- `BRIEF.md`, `FILES.txt` (the beginning; the rest only through `sha256sum -c`, which passed)
- `verification/differential/`: `inputs.py`, `oracle.py`, `generate.py`, `requirements.txt`, `coverage_check.py`, `scope.py`,
  `excused.json`, `routes.py`
- the app: `config.py`, `app.py`, `requirements.txt`, `api_views/` (`__init__.py`, `main.py`, `users.py`, `books.py`, `json_schemas.py`), `models/`
  (`__init__.py`, `user_model.py`, `books_model.py`), `openapi_specs/openapi3.yml`
- `data/processed/vampi/`: `schema/schema.json`, `manifest.json` (the first 60 lines), `endpoints/user_update_email/README.md` and `handler.py`

The other per-endpoint slices, the Postman collection and the app's README were not read.

## Method

Each scenario builds a database and a request together, so that joint conditions hold (existing admin + valid token + existing target);
most others break one condition; `anything` draws all parts independently. The number of inputs per scenario is fixed. Shared parts:
- **Text:** ordinary words, near misses of a value in the database (case, blanks, normalisation, prefix), quotes and escapes, Unicode, control
  characters, empty, 127 to 200 characters.
- **Accepted tokens:** optional `iat` / `exp` / `nbf`, any case of `Bearer`, a tab after it, text after the token, base64 padding.
- **Refused tokens:** expired, not yet valid, both, wrong key or algorithm, unsigned, edited, `aud`, garbage, odd spacing, and a header without any space.
- **`error` claim:** a valid token carrying it is treated as a refusal and the claim is echoed without escaping.

Outcomes below come from the real app's answers, not from the generator. Every input passes `check_case`; no two of an endpoint are equal
apart from `name`. The same seed gave identical bytes in three runs, two of them with different `PYTHONHASHSEED`, locale and time zone.

## Files

| Endpoint | Inputs | Reach the view | Answered by connexion | sha256 |
|---|---|---|---|---|
| auth_login | 198 | 188 | 10 (5.1%) | `861b9edcf35f20e69f752d30b2f1a080170e6e18e0dc6988f6e29fd5380b2dff` |
| auth_register | 205 | 194 | 11 (5.4%) | `cd4023d5db389e832be47ff6f45383ebaebaaf6e023b9052cf47af0fd9789248` |
| user_get_details | 204 | 198 | 6 (2.9%) | `dbf49add9dba20f6a8c7a2be99ce25fe76c8b83152ed669e7b17471f8a2eaafc` |
| user_update_email | 210 | 200 | 10 (4.8%) | `7ed9ff6a816117e17d18ee780236c9b7dc2697fd60556bad191d1bca0cc352f7` |
| user_update_password | 195 | 185 | 10 (5.1%) | `46e73b1634b7a63ce43c784a357592b7d8d9c1a4577a80f716af24c596e0d53f` |
| user_delete | 205 | 196 | 9 (4.4%) | `2b693b395284b55f265abd104274cf77444af7901751b44008037ac048b771be` |
| user_debug | 106 | 106 | 0 (0.0%) | `203fb60ec02244f512282890fd62e3b77b73f65950af87577bd6a42a51c61ede` |
| user_list | 106 | 106 | 0 (0.0%) | `ccc2b4314c62a88b38af0c25a422dc590c0193edc6a497eede5838c98f53a459` |
| user_me | 171 | 163 | 8 (4.7%) | `1befc92fe4dfd22f56c842ad05a2c4e34b5247a29467cd035dc4338a060523d0` |
| book_get_details | 197 | 189 | 8 (4.1%) | `41fd500f4a87f934e544e37ac13ea3658fbea184e874b5379c4d275e1eca03fd` |
| book_create | 210 | 200 | 10 (4.8%) | `069ba32d3c15132b83953afe911e82ca5bc9f3afd8a62bc114cb6f1c93cfa68c` |
| book_list | 120 | 120 | 0 (0.0%) | `43089eb691e6b9f615008d06701aef370a06b3c9237f8645ce8b30dba4cf5e6d` |
| database_populate | 112 | 112 | 0 (0.0%) | `1a73378b5ed1b22590d3c28f6fcdd56cc7b0f1016d8b4eeb41aa369b33d221d5` |
| home | 24 | 24 | 0 (0.0%) | `3e27a352ed4439921d9e045b18f08c96d9e1000319ea98ecb35cf30d6fb6db1b` |
| **total** | 2263 | 2181 | 82 | |

The hashes are those of the generator's output, before the project removes inputs it already has.

## Behaviours and outcomes per endpoint

"line N" is the line of the app file on which the view returned or was running when the exception left it. An endpoint can have several
exceptions; they are listed apart. "(connexion)" means the framework, or another route, answered.

### auth_login

Schema errors for one or both missing members (the first missing member in schema order is named); the success path with ordinary, awkward (Unicode forms, control characters, >128 characters, empty) and twin usernames; passwords that differ by case, blanks, normalisation or are another user's; unknown usernames close to real ones; SQL text, which is inert here. HTTP 500 was not observed: everything in the view is inside `try`.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 400 | 10 |
| 200 line 100: Successfully logged in. | 74 |
| 200 line 103: Password is not correct for the given username. | 48 |
| 200 line 106: Username does not exist | 39 |
| 400 line 112: 'password' is a required property | 13 |
| 400 line 112: 'username' is a required property | 14 |

Scenarios: `right_password` 30, `right_password_awkward` 24, `right_password_and_unknown_members` 8, `empty_credentials_that_match` 5, `password_differs_little` 24, `password_of_someone_else` 10, `other_column_as_password` 6, `twin_usernames` 10, `unknown_username` 24, `sql_in_username` 8, `username_missing` 9, `password_missing` 11, `both_missing` 5, `anything` 14, `answered_by_connexion` 10.

### auth_register

New rows with id = highest id + 1 (gaps, shuffled ids, ids at 1000000, empty table, books already pointing to the next id); `admin` as any truthy or falsy JSON value, ignored look-alike members; the existence check that runs before validation, so an existing name wins over missing members; every subset of missing members. HTTP 500 was not observed: the existence check and the UNIQUE constraint compare names the same way.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 400 | 11 |
| 200 line 78: Successfully registered. Login to receive an auth token. (database changed) | 131 |
| 200 line 82: User already exists. Please Log in. | 35 |
| 400 line 80: 'email' is a required property | 5 |
| 400 line 80: 'password' is a required property | 5 |
| 400 line 80: 'username' is a required property | 18 |

Scenarios: `new_user` 20, `new_user_awkward` 24, `admin_truthy` 22, `admin_falsy` 16, `unknown_members` 10, `next_id` 12, `almost_an_existing_name` 14, `email_or_password_taken` 6, `name_taken` 18, `name_taken_and_members_missing` 12, `members_missing` 26, `anything` 14, `answered_by_connexion` 11.

### user_get_details

The name is pasted into SQL. Plain and awkward names, unescaped output; quotes that break the query or are doubled; injected conditions, ORDER BY / LIMIT, UNION (numbers, NULL, other table), statements SQLite refuses, trailing comments; and `sqlalchemy.text` syntax: `:name` is a missing parameter (500), `a:b` and `::` are not, `\:` becomes `:`; NUL (500). No nondeterministic or version-dependent SQL function is used.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 200 | 3 |
| (connexion) 405 | 3 |
| 200 line 47: found | 117 |
| 404 line 49: User not found | 43 |
| 500 line 46: uncaught exception line 46 | 38 |

Scenarios: `existing_name` 22, `awkward_name_or_email` 20, `unknown_name` 18, `names_of_other_routes` 6, `quote_breaks_the_query` 11, `doubled_quote` 7, `colon_starts_a_parameter` 9, `colon_without_parameter` 10, `backslash_before_colon` 7, `nul_character` 5, `always_true_condition` 12, `condition_on_a_column` 15, `order_and_limit` 10, `union_select` 16, `sqlite_refuses` 12, `comment_or_empty_statement` 6, `anything` 12, `answered_elsewhere` 6.

### user_update_email

Order of the checks: body schema, token, `sub` (KeyError), address, user (AttributeError only when the address is valid). Valid addresses at the edges of the expression (inner Unicode word characters, `_`, `-`, `.`, several labels, 2 and 9 letter endings, a final newline, long local part), about 50 kinds of invalid address with one defect each; the URL name is independent of the token's user.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 400 | 3 |
| (connexion) 401 | 7 |
| 204 line 157: success, empty body (same value, database unchanged) | 5 |
| 204 line 157: success, empty body (database changed) | 56 |
| 400 line 137: Please provide a proper JSON body. | 15 |
| 400 line 159: Please Provide a valid email address. | 56 |
| 401 line 140: Invalid token. Please log in again. | 21 |
| 401 line 140: Signature expired. Please log in again. | 9 |
| 401 line 140: error claim echoed | 11 |
| 500 line 142: uncaught exception line 142 | 10 |
| 500 line 148: uncaught exception line 148 | 17 |

Scenarios: `valid_address` 52, `address_already_in_use` 8, `invalid_address` 44, `valid_address_but_user_is_gone` 12, `invalid_address_and_user_is_gone` 9, `token_without_sub` 9, `token_refused` 23, `header_without_a_space` 5, `error_claim` 10, `email_missing` 14, `anything` 14, `answered_by_connexion` 10.

### user_update_password

The URL names the account; the token's user is not looked up and `sub` may be missing. Own, another's and unknown target; same password again; empty and missing password (checked before the target); ignored extra members.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 400 | 6 |
| (connexion) 401 | 4 |
| 204 line 201: success, empty body (same value, database unchanged) | 7 |
| 204 line 201: success, empty body (database changed) | 86 |
| 400 line 192: User Not Found | 28 |
| 400 line 203: Malformed Data | 25 |
| 401 line 183: Invalid token. Please log in again. | 19 |
| 401 line 183: Signature expired. Please log in again. | 9 |
| 401 line 183: error claim echoed | 11 |

Scenarios: `own_password` 16, `password_of_another_user` 32, `awkward_password` 14, `same_password` 6, `token_of_nobody` 14, `unknown_members` 8, `target_does_not_exist` 24, `password_is_empty` 12, `password_is_missing` 12, `token_refused` 21, `header_without_a_space` 5, `error_claim` 9, `anything` 12, `answered_by_connexion` 10.

### user_delete

Existing admin with another, own and missing target; books left behind without owner; non-admin with existing, own and missing target; token of a deleted user and token without `sub` (two different exceptions).

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 401 | 4 |
| (connexion) 404 | 5 |
| 200 line 218: User deleted. (database changed) | 70 |
| 401 line 209: Invalid token. Please log in again. | 21 |
| 401 line 209: Signature expired. Please log in again. | 10 |
| 401 line 209: error claim echoed | 11 |
| 401 line 222: Only Admins may delete users! | 29 |
| 404 line 220: User not found! | 28 |
| 500 line 211: uncaught exception line 211 | 10 |
| 500 line 212: uncaught exception line 212 | 17 |

Scenarios: `admin_deletes_another` 30, `admin_deletes_himself` 12, `deleted_user_owns_books` 14, `awkward_target` 14, `target_does_not_exist` 26, `actor_is_not_admin` 28, `actor_is_gone` 14, `token_without_sub` 9, `token_refused` 23, `header_without_a_space` 5, `error_claim` 9, `anything` 12, `answered_by_connexion` 9.

### user_debug

0 to 8 users, rows inserted out of id order, awkward text in every column (JSON escaping), both admin values, ignored header.

| Outcome on the real app | Inputs |
|---|---|
| 200 line 26: list | 106 |

Scenarios: `ordinary_rows` 40, `awkward_rows` 50, `no_users` 6, `header_is_ignored` 10.

### user_list

As user_debug, without password and admin in the answer.

| Outcome on the real app | Inputs |
|---|---|
| 200 line 21: list | 106 |

Scenarios: `ordinary_rows` 40, `awkward_rows` 50, `no_users` 6, `header_is_ignored` 10.

### user_me

Existing user with ordinary, awkward and nearly equal names, user gone (AttributeError), token without `sub` (KeyError), refused tokens, `error` claim.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 401 | 8 |
| 200 line 42: data | 82 |
| 401 line 31: Invalid token. Please log in again. | 28 |
| 401 line 31: Signature expired. Please log in again. | 9 |
| 401 line 31: error claim echoed | 14 |
| 500 line 33: uncaught exception line 33 | 12 |
| 500 line 37: uncaught exception line 37 | 18 |

Scenarios: `existing_user` 40, `awkward_user` 28, `names_that_differ_little` 10, `user_is_gone` 15, `token_without_sub` 10, `token_refused` 31, `header_without_a_space` 5, `error_claim` 12, `anything` 12, `answered_by_connexion` 8.

### book_get_details

Any valid token reads any book: owner, someone else, token of nobody, token without `sub`; awkward titles; book whose owner row is missing or whose `user_id` is NULL (exception); unknown titles close to real ones.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 401 | 5 |
| (connexion) 404 | 3 |
| 200 line 58: data | 85 |
| 401 line 48: Invalid token. Please log in again. | 25 |
| 401 line 48: Signature expired. Please log in again. | 6 |
| 401 line 48: error claim echoed | 13 |
| 404 line 60: Book not found! | 34 |
| 500 line 56: uncaught exception line 56 | 26 |

Scenarios: `owner_reads` 20, `someone_else_reads` 28, `token_of_nobody` 14, `awkward_book` 22, `owner_is_gone` 14, `book_without_owner` 12, `unknown_title` 30, `token_refused` 23, `header_without_a_space` 5, `error_claim` 9, `anything` 12, `answered_by_connexion` 8.

### book_create

Order of the checks: body, token, `sub`. New titles and ids; own duplicate (400); title of another user or of a book without owner (UNIQUE violation, 500, nothing written); token of a missing user: fresh or owned title (AttributeError, 500), but a title whose `user_id` is NULL answers 400.

| Outcome on the real app | Inputs |
|---|---|
| (connexion) 400 | 5 |
| (connexion) 401 | 5 |
| 200 line 42: Book has been added. (database changed) | 63 |
| 400 line 22: Please provide a proper JSON body. | 18 |
| 400 line 32: Book Already exists! | 28 |
| 401 line 25: Invalid token. Please log in again. | 14 |
| 401 line 25: Signature expired. Please log in again. | 11 |
| 401 line 25: error claim echoed | 10 |
| 500 line 27: uncaught exception line 27 | 10 |
| 500 line 35: uncaught exception line 35 | 21 |
| 500 line 37: uncaught exception line 37 | 25 |

Scenarios: `new_title` 22, `awkward_title` 14, `unknown_members` 8, `next_id` 8, `title_already_owned` 18, `almost_a_title_already_owned` 9, `title_of_another_user` 14, `title_of_a_book_without_owner` 10, `user_is_gone_and_title_has_no_owner` 10, `user_is_gone` 10, `user_is_gone_and_title_is_taken` 8, `token_without_sub` 8, `members_missing` 16, `token_refused` 17, `header_without_a_space` 5, `error_claim` 9, `anything` 14, `answered_by_connexion` 10.

### book_list

All owners present, no books, one NULL or dangling owner among several books (whole request fails), rows out of id order, awkward text.

| Outcome on the real app | Inputs |
|---|---|
| 200 line 14: list | 86 |
| 500 line 13: uncaught exception line 13 | 34 |

Scenarios: `every_owner_exists` 35, `awkward_rows` 35, `no_books` 7, `one_book_without_owner` 14, `one_owner_is_gone` 14, `anything` 15.

### database_populate

Three distinct draws; a repeated draw fails after 1 user (a,a,x) or 2 users (a,b,a / a,b,b) were committed: the partial write is visible in the database. Old rows, also with colliding titles, are dropped first.

| Outcome on the real app | Inputs |
|---|---|
| 200 line 12: Database populated. users=3 | 48 |
| 500 line 9: uncaught exception users=1 line 9 | 28 |
| 500 line 9: uncaught exception users=2 line 9 | 36 |

Scenarios: `distinct_draws` 48, `second_repeats_first` 18, `third_repeats_first` 18, `third_repeats_second` 18, `all_equal` 10.

### home

Constant answer, database untouched. The endpoint takes no input, so only 24 inputs vary the database and an ignored header.

| Outcome on the real app | Inputs |
|---|---|
| 200 line 19: VAmPI the Vulnerable API | 24 |

Scenarios: `constant_answer` 24.

## Coverage

`coverage_check.py inputs/frozen/*.jsonl`:

```
endpoint               inputs reached     lines  branches  never taken
auth_login                198     188     20/25       7/9  -  (excused: login_user:113, login_user:114, User.encode_auth_token:42, User.encode_auth_token:43, error_message_helper:14, login_user:105->exit, error_message_helper:13->14)
auth_register             205     194     24/25       7/8  -  (excused: error_message_helper:14, error_message_helper:13->14)
user_get_details          204     198     13/14       6/7  -  (excused: error_message_helper:14, error_message_helper:13->14)
user_update_email         210     200     35/36     10/11  -  (excused: token_validator:124, token_validator:118->124)
user_update_password      195     185     32/33     12/13  -  (excused: token_validator:124, token_validator:118->124)
user_delete               205     196     31/32     11/12  -  (excused: token_validator:124, token_validator:118->124)
user_debug                106     106       4/4       0/0  -
user_list                 106     106       4/4       0/0  -
user_me                   171     163     23/25       6/8  -  (excused: token_validator:124, error_message_helper:16, token_validator:118->124, error_message_helper:13->16)
book_get_details          197     189     27/28     10/11  -  (excused: token_validator:124, token_validator:118->124)
book_create               210     200     38/39      9/10  -  (excused: token_validator:124, token_validator:118->124)
book_list                 120     120       4/4       0/0  -
database_populate         112     112     21/21       0/0  -
home                       24      24       3/3       0/0  -
14/14 endpoints have every line and branch taken, except excused ones
```

The excused places are those of `excused.json`, which was not changed.

## Known gaps

- `home` has 24 inputs, below the usual 100: its answer is constant.
- **Claims of another type.** The format gives `sub` and `error` as strings and times as integers. A raw header could carry `sub` as a number or
  `exp` as text; the app does answer those, but they were left out as outside the format's types.
- **Slow addresses.** The app's e-mail expression takes exponential time on a long local part that does not match. Invalid addresses therefore have
  short local parts; long ones occur only in valid addresses.
- **Requests that never reach the view** (a slash in a path parameter, an empty one, a body with a member of the wrong type) are only in the few
  inputs answered by connexion. So no injected SQL contains `/`.
- **login, `except:` branch** (lines 113 and 114) needs a lone surrogate, which the format excludes.
- **Path names `.` and `..`** reach the view with the test client used here; a real HTTP client may rewrite such URLs.
- **SQL behaviour** in `user_get_details` (row order without ORDER BY, error cases) is that of the SQLite version above.
- **Raw bodies.** The format sends parsed JSON, so duplicate
  members, invalid JSON and other content types cannot be expressed.
- Another seed keeps the scenario counts, not the outcome counts. Seed 7 also had at least 5 inputs per `return` / HTTP 500 and complete coverage.
  Very small inputs (an empty database with no parameters) can occur under two seeds: compare two sets before calling them disjoint.
