---
type: Requirement
title: "Package dependencies go in pyproject.toml, with Pulumi in core and data and loadtest as extras"
description: "The owner ruled that package dependencies go in pyproject.toml so pip users get them, and that deploy dependencies are core; the gap closed on 2026-12-02."
tags: [dependencies, pixi, packaging]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-03T00:29:07Z" }
status: stable
code_refs: [pyproject.toml, pixi.toml, src/llmoxie/data/reader.py]
sources:
  - resource: "issue #118"
  - resource: "PR #116"
  - resource: pixi.toml
  - resource: pyproject.toml
  - resource: src/llmoxie/data/reader.py
---

**Status since 2026-12-02 (branch `fix/pyproject-runtime-deps`, PR #277):** resolved. **Before that, at e248584:** open.

The project owner ruled on #116 and #118 that package dependencies go in `pyproject.toml`, because pip users would otherwise miss them, and that `pixi.toml` is for the development environment. The rule is in `.agents/rules/pixi-environments.md`. #118's cross-repo sync question has no decision.

## How the package splits its dependencies

The owner first chose a light base install with extras. Then, on 2026-12-02, they ruled that deploy dependencies must not be optional, because the CLI exists to deploy and operate the platform:

- Core: the CLI plus the Pulumi stack (`pulumi`, `pulumi-azure-native`, `pulumi-azuread`, `pulumi-random`, `grpcio`, `grpcio-status`), plus `python-dotenv` and `pyyaml`. There is no `deploy` extra. The Pulumi CLI binary is not a Python package, so a pip install still needs it installed separately.
- `data`: `infra extract` and `llmoxie.data` (`mlflow`, `jsonlines`, `pandas`, `pyarrow`, `tqdm`).
- `loadtest`: `locust`, `matplotlib`, and `gevent`, which `loadtest.py` imports directly.

`adl_logger.py` and `spend_logger.py` import `litellm` and `azure.storage.blob`, but the deploy code reads them as text and mounts them into the LiteLLM container (`extra_modules` in `infrastructure/main.py`), so those are not CLI dependencies.

Because Pulumi is core, `secrets.py` keeps its top-level `import pulumi` unchanged. `main()` in `cli.py` maps a `ModuleNotFoundError` for a `data` or `loadtest` module to an error naming the extra, and `infra extract` imports its modules before making any request.

The `llmoxie` Pixi feature still pins `mlflow`, `jsonlines`, `pandas`, `pyarrow` and `tqdm` itself, and installs the package with `test` and `loadtest` but not `data`. That duplication was left as is (inferred safe, since the pins fall inside the extra's ranges).

**Sources:** issue #118; PR #116; PR #277; pixi.toml; pyproject.toml; src/llmoxie/cli.py

# Related Concepts
- [Any pyproject.toml edit can stale pixi.lock, and a newer local Pixi hides it](../facts/pixi-lock-hash-needs-ci-version.md): Fixing this edits pyproject.toml and stales the lock
- [Secret-loading diagnostics stay on pulumi.log](secret-loading-logs-use-pulumi-log.md): Pulumi is a core dependency, so secrets.py can always use pulumi.log
