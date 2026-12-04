---
type: Bug
title: "The backup job's default database may miss the important data"
description: "backup_job.database defaults to llmaven, not litellm_db or mlflow_db (#306), and replica_timeout may be short; the README's variable, schedule and restore-path mismatches were fixed in #297."
tags: [backup, config, documentation]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:47:40Z" }
status: stable
code_refs: [src/llmoxie/infrastructure/config/schema.py, src/llmoxie/infrastructure/main.py, src/llmoxie/infrastructure_backup/README.md]
sources:
  - resource: "PRs #125, #141, #170"
  - resource: "issues #140, #193"
  - resource: src/llmoxie/infrastructure/config/schema.py
  - resource: src/llmoxie/infrastructure/main.py
  - resource: src/llmoxie/infrastructure_backup/README.md
---

**Status at 1b46eaf:** the database default is open and tracked in #306. The docs mismatches are fixed (see the end). Items marked inferred were read from the code, not run.

- **Database.** `backup_job.database` defaults to `llmaven`. #140 and #141 chose that to fix an `infra init` crash and because it passes the cross-check against `database.databases`, not because it holds the data. LiteLLM and MLflow use `litellm_db` and `mlflow_db`, and one job backs up one database, so a job enabled with the default doesn't capture them (inferred). The backup README now says so; #306 tracks changing the default. #193 asks for backing up all configured databases and notes restores have never been drilled.
- **Timeout.** `replica_timeout` defaults to 1800 s, which #170 found too short for a production-sized database. Size it to the database.

**Fixed docs mismatches.** Until #297 and #300, the README, the CLI output and `deploy_backup.py` exported `BACKUP_STORAGE_CONNECTION_STRING`, which the default `connection_string_env` doesn't read (it is `LLMOXIE_SECRETS_BACKUP_STORAGE_CONNECTION_STRING`, `LLMAVEN_SECRETS_...` before #272), so following the runbook with only `enabled: true` raised `ValueError` in `main.py` (inferred). The README also gave `0 2 * * *` as the default schedule (it is `0 10 * * *`) and a restore path without the `{db}/` segment that `backup_postgres.py` writes. All of them now name the same variable, schedule and path as the code.

**Sources:** PRs #125, #141, #170, #297, #300; issues #140, #193, #306; src/llmoxie/infrastructure/config/schema.py; src/llmoxie/infrastructure/main.py; src/llmoxie/infrastructure_backup/README.md

# Related Concepts
- [Backup storage is a separate Pulumi stack; the backup job stays in the main stack](../architecture/backup-storage-isolated-stack.md): Configuration traps in the backup job
