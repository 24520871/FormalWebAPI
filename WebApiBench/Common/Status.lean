/-! Named HTTP status codes and status classes, shared by Spec and Impl. -/

namespace WebApiBench.Status

abbrev ok : Nat := 200
abbrev created : Nat := 201
abbrev accepted : Nat := 202
abbrev noContent : Nat := 204
abbrev found : Nat := 302
abbrev notModified : Nat := 304
abbrev badRequest : Nat := 400
abbrev unauthorized : Nat := 401
abbrev forbidden : Nat := 403
abbrev notFound : Nat := 404
abbrev methodNotAllowed : Nat := 405
abbrev notAcceptable : Nat := 406
abbrev conflict : Nat := 409
abbrev gone : Nat := 410
abbrev preconditionFailed : Nat := 412
abbrev unsupportedMediaType : Nat := 415
abbrev unprocessableEntity : Nat := 422
abbrev tooManyRequests : Nat := 429
abbrev internalServerError : Nat := 500
abbrev notImplemented : Nat := 501
abbrev serviceUnavailable : Nat := 503

def isSuccess (s : Nat) : Bool := 200 ≤ s && s < 300
def isRedirect (s : Nat) : Bool := 300 ≤ s && s < 400
def isClientError (s : Nat) : Bool := 400 ≤ s && s < 500
def isServerError (s : Nat) : Bool := 500 ≤ s && s < 600

end WebApiBench.Status
