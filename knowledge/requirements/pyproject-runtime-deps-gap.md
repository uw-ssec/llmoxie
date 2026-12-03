---
type: Requirement
title: "Package dependencies go in pyproject.toml, with deploy, data and loadtest as extras"
description: "The owner ruled that package dependencies go in pyproject.toml so pip users get them; the gap where jsonlines, mlflow and others lived only in pixi.toml was closed on 2026-12-02."
tags: [dependencies, pixi, packaging]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-03T00:18:21Z" }
status: stable
code_refs: [pyproject.toml, pixi.toml, src/llmoxie/data/reader.py]
sources:
  - resource: "issue #118"
  - resource: "PR #116"
  - resource: pixi.toml
  - resource: pyproject.toml
  - resource: src/llmoxie/data/reader.py
---

**Status since 2026-12-02 (branch `fix/pyproject-runtime-deps`):** resolved. **Before that, at e248584:** open.

The project owner ruled on #116 and #118 that package dependencies go in `pyproject.toml`, because pip users would otherwise miss them, and that `pixi.toml` is for the development environment. The rule is in `.agents/rules/pixi-environments.md`. #118's cross-repo sync question has no decision.

## How the package splits its dependencies

The owner chose a light base install with optional extras:

- Core: what `llmoxie --help`, `version`, `infra init` and `infra validate` need, which added `python-dotenv` and `pyyaml` (pyyaml moved out of `deploy`).
- `data`: `infra extract` and `llmoxie.data` (`mlflow`, `jsonlines`, `pandas`, `pyarrow`, `tqdm`).
- `deploy`: the Pulumi stack, unchanged. `loadtest` gained `gevent`, which `loadtest.py` imports directly.

`adl_logger.py` and `spend_logger.py` import `litellm` and `azure.storage.blob`, but the deploy code reads them as text and mounts them into the LiteLLM container (`extra_modules` in `infrastructure/main.py`), so those are not CLI dependencies.

`cli.py` imported `infrastructure/utils/secrets.py`, which imported `pulumi` at top level, so the CLI could not start without `deploy`. `secrets.py` now falls back to printing to stderr when Pulumi is absent, which is what `pulumi.log` does outside an engine (see the secret-loading constraint). `main()` maps a `ModuleNotFoundError` for an extra's module to an error naming the extra.

The `llmoxie` Pixi feature still pins `mlflow`, `jsonlines`, `pandas`, `pyarrow` and `tqdm` itself and installs the package with `test`, `deploy` and `loadtest` but not `data`. That duplication was left as is (inferred safe, since the pins fall inside the extra's ranges).

**Sources:** issue #118; PR #116; pixi.toml; pyproject.toml; src/llmoxie/cli.py; src/llmoxie/infrastructure/utils/secrets.py

# Related Concepts
- [Any pyproject.toml edit can stale pixi.lock, and a newer local Pixi hides it](../facts/pixi-lock-hash-needs-ci-version.md): Fixing this edits pyproject.toml and stales the lock
- [Secret-loading diagnostics stay on pulumi.log](secret-loading-logs-use-pulumi-log.md): secrets.py keeps pulumi.log when Pulumi is installed and prints the same stderr lines without it
