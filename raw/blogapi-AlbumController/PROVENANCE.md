# Provenance: blogapi-AlbumController
- Dataset: WebFuzzing/Dataset (WFD, formerly EMB), https://github.com/WebFuzzing/EMB.git, commit `88d85509568cf542f3c72dc7a51eb5cbc086b51e`
- App: `blogapi`, source dir `jdk_8_maven/cs/rest/original/blogapi` -> `source/` (paths kept relative to the source dir; tests excluded)
- Module: controller `AlbumController`, 5 endpoints (Java, Spring Boot)
- Files: 34 copied verbatim, unmodified (1573 non-blank lines); upstream git blob id and sha256 (LF-normalised) per file in `manifest.json`
  - component: 1
  - controller: 1
  - dto: 9
  - entity: 9
  - enum: 1
  - exception: 2
  - exception_handler: 1
  - mapped_superclass: 2
  - repository: 3
  - security_config: 1
  - service: 4
- Selection of files: union of the endpoints' slices computed by `pipeline/scripts/facts.py` on the full app, plus app-wide exception handlers and security configs
- OpenAPI: `openapi/blogapi.json` -> `openapi.json`, restricted to the module's 5 operations and the components they reference
- Original project license: AGPL (upstream `jdk_8_maven/cs/rest/original/blogapi/LICENSE` copied to `LICENSE`)
- No `description.md` provided.
- Packaged by `pipeline/scripts/package.py` (package/v1) on 2026-12-02.

## Warnings
- copyleft license (AGPL): redistribution of this sample must keep the license
