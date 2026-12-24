import WebApiBench.Common.Json
import WebApiBench.Common.Request
import WebApiBench.Common.Response
import WebApiBench.Common.Status
import WebApiBench.Common.Route
import WebApiBench.Common.Table
import WebApiBench.Common.Auth
import WebApiBench.Common.Oracle

/-! Shared infrastructure for every benchmark API (pipeline v2). `Spec.lean`, `Impl.lean` and the generated
`Types.lean` of a sample import this module. Written by hand as part of the project skeleton, not generated.

* `Json`     — `JVal`, JSON bodies with decidable equality
* `Request`, `Response`, `Status` — HTTP messages and named status codes
* `Route`    — path templates and `Route.dispatch`, the shape of every `step`
* `Table`    — tables / repositories / in-memory collections
* `Auth`     — principals, roles, sessions, `authenticate`
* `Oracle`   — time, random numbers and UUIDs as data

`Common/JsonParse.lean` (conversion to `Lean.Json`) and `Common/State.lean` (pipeline v1 only) are not
re-exported here. -/
