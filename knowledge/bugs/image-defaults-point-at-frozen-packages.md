---
type: Bug
title: "infra init and schema defaults pointed at frozen llmaven-* images (fixed)"
description: "CI publishes ghcr.io/uw-ssec/llmoxie-*, but the defaults named the frozen llmaven-*:latest images until 2026-12-01; a test now pins them to llmoxie-*."
tags: [rebrand, ghcr, config]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-02T18:50:06Z" }
status: stable
code_refs: [src/llmoxie/infrastructure/config/schema.py, src/llmoxie/infrastructure/config/defaults.py, .github/workflows/build-services.yml]
sources:
  - resource: "issues #187, #193"
  - resource: "PRs #173, #186"
  - resource: src/llmoxie/infrastructure/config/schema.py
  - resource: src/llmoxie/infrastructure/config/defaults.py
  - resource: .github/workflows/build-services.yml
---

**Status:** fixed on 2026-12-01. The schema and `infra init` defaults for mlflow, litellm and the backup job are now `ghcr.io/uw-ssec/llmoxie-*:latest`, and the registry `repository` default is `ghcr.io/uw-ssec/llmoxie`. `LLMavenAPIConfig` and the `llmaven_api` block were removed rather than renamed, because `llmaven-api` was never published and #186 removed the API. `tests/infrastructure/test_schema_defaults.py` pins the image prefix and checks that the init template names no `ghcr.io/uw-ssec/llmaven-` image.

`build-services.yml` names images `${{ github.repository }}-<service>`, which since the repo rename gives `llmoxie-{mlflow,litellm,backup,keycloak,console}`. The old `llmaven-*` packages are frozen (last builds `main-d3a7ca3`), so a config that relied on the defaults got an image from before the rename, such as one without the LiteLLM 1.106.6 upgrade. A deployment that pins `llmoxie-*` didn't show the bug, which is why a working stack didn't reveal it.

**Still affected after the fix:** a deployment config that names a `llmaven-*` image explicitly. Changing the defaults doesn't touch it. As of the #187 re-audit (2026-12-01) that was dev (mlflow and backup) and iss-workshop (mlflow) in llmaven-deploy; pin those to `llmoxie-*` release tags there.

**Sources:** issues #187, #193; PRs #173, #186; src/llmoxie/infrastructure/config/schema.py; src/llmoxie/infrastructure/config/defaults.py; .github/workflows/build-services.yml; tests/infrastructure/test_schema_defaults.py

# Related Concepts
- [The llmoxie rebrand must not rename identifiers that carry live state](../decisions/rebrand-keeps-deployed-identifiers.md): Part of the unfinished rename
