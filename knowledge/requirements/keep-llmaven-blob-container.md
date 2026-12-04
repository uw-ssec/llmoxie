---
type: Requirement
title: Never drop the llmaven blob container from storage config
description: "The container looks like a RAG leftover, but removing a container from config deletes its blob data on the next infra deploy; a test pins the list."
tags: [storage, data-loss, rebrand]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:47:40Z" }
status: stable
governance: constraint
code_refs: [src/llmoxie/infrastructure/config/schema.py, src/llmoxie/infrastructure/config/defaults.py, src/llmoxie/infrastructure/resources/storage.py, tests/test_platform_scope.py]
sources:
  - resource: "issues #177, #195"
  - resource: "PR #190"
  - resource: tests/test_platform_scope.py
  - resource: src/llmoxie/infrastructure/config/defaults.py
  - resource: src/llmoxie/infrastructure/resources/adl_logger.py
---

**Status at e248584:** implemented, with a test.

#177 and #195 state this as a hard rule. `tests/test_platform_scope.py::test_storage_keeps_llmaven_container` pins `StorageConfig().containers == ["mlflow", "llmaven", "litellm-logs"]`.

**Gap:** the guard covers the schema default only. The `infra init` template in `config/defaults.py` lists just `mlflow` and `llmaven`. Loading a freshly generated template with `load_config` confirms it (checked at 1b46eaf): `storage.containers` is `['mlflow', 'llmaven']`, and LiteLLM's `key_vault_secret_refs` also lack the `AZURE_STORAGE_CONNECTION_STRING` that `AdlLogger` needs, though the schema defaults have both. #307 tracks fixing the template. The deployed effect is inferred, not run: without that variable `AdlLogger` raises `ValueError` when LiteLLM imports it; with it, the logger creates `litellm-logs` itself at startup, so the container exists outside the configured list and Pulumi's state.

**Sources:** issues #177, #195, #307; PR #190; tests/test_platform_scope.py; src/llmoxie/infrastructure/config/defaults.py; src/llmoxie/infrastructure/resources/adl_logger.py

# Related Concepts
- [The llmoxie rebrand must not rename identifiers that carry live state](../decisions/rebrand-keeps-deployed-identifiers.md): One of the identifiers that must not change
