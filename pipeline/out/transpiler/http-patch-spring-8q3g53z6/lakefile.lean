import Lake
open Lake DSL

package «webapi-lean-bench»

@[default_target]
lean_lib WebApiBench where
  -- Dataset (WebApiBench/<ApiId>/*.lean) is globbed in so every sample is built by CI.
  globs := #[.andSubmodules `WebApiBench]

-- API-specific namespaces share the root toolchain and dependency lockfile.
@[default_target]
lean_lib VampiFormal where
  srcDir := "benchmarks/vampi/formal_ground_truth"
  globs := #[.andSubmodules `VampiFormal]
