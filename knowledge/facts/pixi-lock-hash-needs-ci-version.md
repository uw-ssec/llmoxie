---
type: Fact
title: "Dependency edits in pyproject.toml stale pixi.lock; check under CI's Pixi"
description: "Under CI's Pixi 0.85.0 and lock v7, dependency edits in pyproject.toml stale pixi.lock but metadata edits no longer do; under 0.63.2 and v6 any edit did."
tags: [pixi, ci, lockfile]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-02T22:19:01Z" }
status: stable
code_refs: [pyproject.toml, pixi.lock, .github/workflows/ci.yml]
sources:
  - resource: "PRs #116, #186, #210"
  - resource: commit 5730f27
  - resource: .github/workflows/ci.yml
  - resource: pixi.lock
---

**Status since 2026-12-02 (CI on Pixi 0.85.0, lock format v7):** a narrower trap than before.

In the v7 lock the editable `llmoxie` record has no `sha256` or `version`, only `name` and `requires_dist`. Tested on 2026-12-02 under 0.85.0: changing `description` in `pyproject.toml` left `pixi install -e llmaven --locked` passing, while changing a dependency bound failed it with "lock file not up-to-date with the workspace". So dependency, extra or `requires-python` edits still need a relock; metadata-only edits no longer do (inferred for fields other than `description`).

Check under CI's version before pushing:

```bash
pixi exec --spec pixi==0.85.0 -- pixi install -e llmaven --locked
```

Relock with that same version. A newer Pixi may rewrite the lock to a newer format. When CI reports a Pixi error on a PR that changes dependencies, check lock sync first (#116).

## Superseded: Pixi 0.63.2 and lock format v6

Under 0.63.2 the v6 lock stored a `sha256` for the editable package, so any `pyproject.toml` edit, even a description or a `[tool.ruff]` section, made it stale. CI then failed at setup, before tests or hooks, while a local `verify` under a newer Pixi passed. It hit #186 and #210, and the fix was relocking with 0.63.2 so only the hash line changed. The move to 0.85.0 took the lock from v6 to v7 with the 620 locked packages unchanged.

**Sources:** PRs #116, #186, #210, #271; commit 5730f27; .github/workflows/ci.yml; pixi.lock

# Related Concepts
- [CI was once green while tests failed, and two traps make CI failures hard to reproduce](../bugs/ci-false-green-and-repro-traps.md): Another way local and CI results differ
