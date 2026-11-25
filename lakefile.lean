import Lake
open Lake DSL

package «webapi-lean-bench»

@[default_target]
lean_lib WebApiBench where
  -- Dataset (WebApiBench/<ApiId>/*.lean) is globbed in so every sample is built by CI.
  globs := #[.submodules `WebApiBench]
