---
type: Decision
title: The llmoxie rebrand must not rename identifiers that carry live state
description: "Pulumi project, project.name, Postgres names, blob containers and the compose volume identify live resources; renaming them orphans state or replaces data."
tags: [rebrand, pulumi, azure]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-02T18:50:06Z" }
status: draft
governance: constraint
code_refs: [src/llmoxie/deployment/deploy.py, src/llmoxie/deployment/deploy_backup.py, src/llmoxie/infrastructure/config/schema.py, docker/docker-compose.yml]
sources:
  - resource: "issue #187 (body and audit comments)"
  - resource: src/llmoxie/deployment/deploy.py
  - resource: src/llmoxie/deployment/deploy_backup.py
---

**Status at e248584:** the identifiers are unchanged and the rebrand is open. This is the #187 audits' recommendation, and the "Rename plan agreed" box in #187 is unticked.

A grep-and-replace is explicitly rejected. These identify live resources: the Pulumi project and stack names, `project.name` and the names derived from it, the resource group, Postgres server, database and admin login, Key Vault, storage account, blob containers and the compose volume. Pulumi treats a new project name as a new project with empty state, and Azure names such as the resource group and Postgres server can't be changed, so a rename means replacing them and losing data. Only tags are safe to change in place, and even that produces a deploy diff.

**The sharpest hazard:** the main stack's Pulumi project name is `"llmaven"`, independent of `project.name`. Changing it hides every existing stack, so the next deploy provisions fresh infrastructure. It used to be repeated as a literal in five functions in `deploy.py` (deploy, destroy, refresh, cancel, status), where changing only some would leave status or cancel reporting "no stack" during an incident. Since 2026-12-01 it is the single constant `PULUMI_PROJECT_NAME` in `deploy.py`, with a comment saying why it must not change, and `tests/infrastructure/test_pulumi_project_name.py` pins its value and fails if the literal reappears anywhere else in that module.

The backup stack differs: its Pulumi project comes from config `project.name` (`llmaven-backup` in the live backup configs), so those configs freeze it. The unused `BACKUP_PROJECT_NAME` constant that suggested otherwise was removed from `deploy_backup.py` on 2026-12-01.

Any real migration of live names is a separate blue/green effort with a data copy.

**Sources:** issue #187 (body and audit comments); src/llmoxie/deployment/deploy.py; src/llmoxie/deployment/deploy_backup.py
