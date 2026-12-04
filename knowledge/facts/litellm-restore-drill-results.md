---
type: Fact
title: "A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key"
description: "The stage 1 chart's CI drills rebuild the cluster and bring LiteLLM back by point-in-time recovery and by pg_dump with no hand-edited password; as in November, stored models need the old salt key, virtual keys return under any keys, and pg_dump and server majors must match."
tags: [restore, backup, litellm, postgres, helm]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T17:53:43Z" }
status: stable
code_refs: ["charts/llmoxie/**", "scripts/k3s/**", "tests/cluster/drills/**"]
---

This concept holds two sets of drills: the November prototype's, and the two drills on the stage 1 chart that run on every pull request in CI's `k3s bundled` job.

## Drills on the stage 1 chart (2026-12-03)

**Status:** observed in CI run 47287753716 (commit `6c52c0b`) on amd64, with the LiteLLM fork image built from the branch, PostgreSQL 17.12 under CloudNativePG 1.30.2 and the Barman Cloud plugin v0.16.0. Both drills delete the `llmoxie` k3d cluster and rebuild it from the backups in `llmoxie-offsite` (`tests/cluster/drills/`, run by `pixi run -e llmoxie k3s-drill-pitr` and `k3s-drill-pgdump`).

- **Point in time** (`test_point_in_time_restore`): seeds a virtual key and a database-stored model `db-mock` with a provider credential, waits for a completed base backup, reads the server's time, commits one more transaction a second later and switches WAL until that segment is archived, then rebuilds with `postgres.bundled.recovery` (`sourceServerName: llmoxie-postgres`, `targetTime` the time read) and `backup.continuous.serverName: llmoxie-postgres-r1`. The commit after the target is needed: recovery to a time stops at the first commit after it and fails when the archive ends before one. Step time 2m37s.
- **pg_dump** (`test_pg_dump_restore_brings_litellm_back`): seeds, runs a dump Job from the CronJob, rebuilds with a fresh server name (`r2` in CI), checks that the old key gets 401 on the fresh database, stops LiteLLM (`litellm.replicas: 0`) in one upgrade, restores `litellm_db` through `backup.pgDump.restore` in the next, then turns the restore off and brings the replicas back. Step time 5m14s.
- Together the drills took the `k3s bundled` job from 8m02s to 13m09s.

What they showed:

- **No password is edited by hand.** The rebuilt cluster generates new login Secrets. Recovery brings back the `litellm` and `mlflow` roles with their old password verifiers, and the setup Job, logged in as the operator's new superuser, runs `ALTER ROLE ... PASSWORD` from the current Secrets on every run, so the restored roles take the new passwords and LiteLLM connects.
- **The migration Job and the ledger pass after both restores.** After point-in-time recovery the new migration Job ran against a complete `_prisma_migrations` and finished. After the dump restore, the restore Job replaced the freshly migrated database, ledger included, with the dump's; with the same image the replicas' `wait-for-migrations` passed at once. Since codex's fourth review (item C7, 2026-12-04) the drill first gives the rebuilt database a table the dump lacks, with a foreign key to `LiteLLM_VerificationToken`, and asserts it is gone after the restore, before the migration Job runs and the old key chats again (CI run 47388720907, commit `987f1b0`). Under the earlier `pg_restore --clean` that table made the restore fail half-way (seen on scratch PostgreSQL 16 and 17). Neither needed a rerun or a ledger fix.
- **The immediate base backup completes under the new server name**, `ContinuousArchiving` becomes True, and `<fullname>-postgres-r<n>/base/` holds objects off-site.
- **The stored model's credential decrypts only because the salt key was carried over.** Both drills save the keys Secret before the disaster and supply it as `litellm.keys.existingSecret` to the rebuild; with it the old virtual key works on both the config-file model and `db-mock`. This agrees with the November result below.
- Neither drill needed a chart change.

## The November prototype drill

**Status at a7e7d32:** observed on 2026-11-12 in the uncommitted prototype on branch `llmoxie-helm`, with LiteLLM 1.108.6, PostgreSQL 17.11 under CloudNativePG, and `pg_dump` 17.11. The project owner set the goal: a restore must bring back the LiteLLM service.

### What the drill did

The prototype's `scripts/k3s/restore_drill.py` (not on main) seeded a virtual key and a model stored in the database with a provider credential, ran the backup job, deleted the main k3d cluster, built a new one (the chart generated a new master key and a new salt key there), and restored `litellm_db` from the backup cluster with `pg_restore --clean --if-exists --no-owner --no-privileges` while LiteLLM was scaled to zero. A full pass took 175 seconds.

### Observed with a salt key set

- Before the restore, the new cluster rejects the virtual key with HTTP 401 `token_not_found_in_db`.
- After the restore, with a new master key and a new salt key, the virtual key authenticates and a config-file model answers. The database-stored model is missing: `Invalid model name passed in model=db-mock`.
- After only the old salt key is put back and LiteLLM restarts, with the master key still new, the stored model answers again.

So with `LITELLM_SALT_KEY` set, the salt key alone decides whether stored credentials decrypt, and the master key can differ. A site needs three things outside the cluster to recover: the dump, the salt key, and the chart values. Custody is settled in decisions/litellm-keys-in-site-secret-store.

### Observed earlier without a salt key

The first run of the drill had no salt key. The result was the same with the master key in the salt key's place: the stored model came back only after the old master key was restored.

### PostgreSQL major versions must match

Restoring a dump made by `pg_dump` 17 into PostgreSQL 16 failed with `unrecognized configuration parameter "transaction_timeout"`; `pg_restore` ignored the error but exited non-zero. The chart therefore bundles PostgreSQL 17, the major version in the backup image. A newer server than the client cannot be dumped at all.

Inferred, not tested: the Azure deployment runs the same backup image against PostgreSQL 16, so a restore into that server would report the same error.

## Not tested

Restoring `mlflow_db` through the chart (the restore script has restored MLflow 3.6's schema on scratch PostgreSQL 16 and 17), restoring into a database that LiteLLM is still connected to, a dump from PostgreSQL 16 restored into 17 through the chart (done only on a scratch PostgreSQL 17 with a test schema), rotating the master key on a running install that has a salt key, and either chart drill on arm64 or against Azure Blob.

**Sources:** issue #236; docs/superpowers/specs/2026-11-12-llmoxie-helm-chart-design.md (branch `llmoxie-helm`); docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md (Task 14); commit 6c52c0b; CI run 47287753716; tests/cluster/drills/; charts/llmoxie/values.yaml

# Related Concepts
- [Never add a fresh salt key to an existing database, and rotate the master key by migration](../requirements/litellm-master-and-salt-key.md): The drill shows what the master key being the encryption key means for a restore
- [Database backups live outside the cluster they protect](../requirements/backups-outside-the-cluster.md): The restore reads the dump from the off-cluster backup destination
