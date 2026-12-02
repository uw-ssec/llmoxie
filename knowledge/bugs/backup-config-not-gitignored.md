---
type: Bug
title: "llmaven-backup-config.yaml wasn't covered by .gitignore (fixed)"
description: "The llmaven-config*.yaml glob didn't match the backup task's llmaven-backup-config.yaml; a separate llmaven-backup-config*.yaml pattern now covers it."
tags: [secrets, backup, gitignore]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-02T23:27:39Z" }
status: stable
code_refs: [.gitignore, pixi.toml]
sources:
  - resource: "PR #182"
  - resource: .gitignore
  - resource: pixi.toml
---

**Status:** fixed. `.gitignore` now has `llmaven-backup-config*.yaml` next to `llmaven-config*.yaml`.

The `backup` task in `pixi.toml` read `llmaven-backup-config.yaml` (it passes `--config llmoxie-backup-config.yaml` since 2026-12-02), but `.gitignore` had only `llmaven-config*.yaml`, which doesn't match it (the name starts `llmaven-backup-`). So the "never commit deployment config" non-negotiable in `AGENTS.md` had no enforcement for this file. #182 flagged it as out of scope, and the #187 re-audit at `31e7c10` confirmed it with `git check-ignore`. Whether the file holds secrets depends on use, because `scripts/backup_postgres.py` also accepts environment configuration.

**When the rebrand renames config files:** keep both the `llmaven-` and the new `llmoxie-` patterns for the main and backup configs, or a renamed config can be committed.

**Sources:** PR #182; issue #187 (re-audit comment); .gitignore; pixi.toml

# Related Concepts
- [Backup storage is a separate Pulumi stack; the backup job stays in the main stack](../architecture/backup-storage-isolated-stack.md): Config file for the same backup path
- [Rebrand compatibility plan, and llmaven names that look like deployed state but aren't](../facts/rebrand-compat-and-safe-names.md): A config-file rename must keep ignore patterns for both names
