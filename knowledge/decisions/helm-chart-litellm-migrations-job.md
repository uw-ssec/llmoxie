---
type: Decision
title: "The Helm chart runs LiteLLM's migrations in a plain Job named by a hash of its pod, never in a Helm hook"
description: "Job <fullname>-litellm-migrations-<hash> runs prisma_migration.py only when the image, the database inputs or a point-in-time recovery's source and target change, and is not rendered while LiteLLM's database is restored from a dump (LiteLLM held at zero replicas), so the upgrade ending the restore migrates it; replicas set DISABLE_SCHEMA_UPDATE=true and wait on the _prisma_migrations ledger; hooks were rejected because a post-install hook deadlocks helm install --wait and a pre-install hook runs before bundled PostgreSQL exists."
tags: [helm, litellm, migrations, prisma, kubernetes]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T10:34:12Z" }
status: stable
governance: constraint
code_refs: [charts/llmoxie/templates/litellm/migrations-job.yaml, charts/llmoxie/templates/litellm/deployment.yaml, charts/llmoxie/templates/litellm/configmap.yaml, charts/llmoxie/files/wait_for_migrations.py, charts/llmoxie/templates/_backup.tpl, charts/llmoxie/templates/_validate.tpl]
---

**Status:** built in stage 1 of the Helm chart (commit `9771388`, 2026-12-03) and proven by the `k3s bundled` and `k3s site` CI jobs and by both restore drills (run 47287753716). The Job design is the stage 1 plan's call ("Decisions this plan makes", Migrations), which review can overturn; the hook rejection below is why the plan made it. The restore and recovery rules below came from codex's second review (item C4, 2026-12-04, commit `be18582`) and were proven by render tests and the pg_dump drill in CI run 47314369367.

## How it works

- `templates/litellm/migrations-job.yaml` renders one Job, `<fullname>-litellm-migrations-<8 hex>`. The hex comes from `llmoxie.jobName` over the rendered pod template, which holds only the image (repository, tag, digest, pull policy), the database login and URL, fixed resources, security settings and volumes, and, only while a point-in-time recovery of the bundled Cluster is on, an annotation `llmoxie/recovery: <sourceServerName>@<targetTime, or end>`. So the name changes with the image, the database inputs or the recovery's source and target, and with nothing else. Models, replicas, LiteLLM's resources, the log level and the chart version do not change it, and a render test pins this. CI showed an unchanged upgrade keeping the same Job name and uid, so migrations run once per change of image or database, not on every upgrade.
- The Job runs `python litellm/proxy/prisma_migration.py` in `/app` with `DISABLE_SCHEMA_UPDATE=false`, `backoffLimit: 3`, no hook and no TTL. It has a 2Gi memory limit because with 1Gi it was OOMKilled in `prisma generate` under emulation; native memory use was not measured.
- The replicas run with `DISABLE_SCHEMA_UPDATE=true`. Their init container `wait-for-migrations` (`files/wait_for_migrations.py`) checks every 5 s until every migration directory the image ships under `litellm_proxy_extras/migrations/` is recorded as finished in `public."_prisma_migrations"`. The ledger decides, not the Job: replicas left the wait as soon as the ledger was complete, before the Job had finished.
- The Deployment rolls with `maxUnavailable: 0` and `maxSurge: 1`, so when a migration fails the old replicas keep serving while the new one waits. This was seen locally.

## A restored database gets a migration run

A dump or a recovery can bring back a database older than the image, with an older ledger. Before C4 the completed Job stayed (its inputs had not changed), nothing migrated, and the replicas waited on the ledger forever.

- **Restore from a dump.** While `backup.pgDump.restore.enabled` names `litellm` (`llmoxie.backup.restoringLitellm` in `_backup.tpl`), the chart renders no migration Job, so the upgrade that requests the restore removes the completed one and nothing migrates under `pg_restore`. `llmoxie.validate` refuses that request while `litellm.replicas` is above zero. The upgrade that turns the restore off and brings LiteLLM back renders the Job again under the same name; Helm creates it as a new object and it migrates the restored database, while the new replicas wait on the ledger. A restore of another database leaves the Job alone. The pg_dump drill asserts each step: no Job while the restore is requested, then a new Job (other uid, same name) created after the restore finished, which completes before the final chat.
- **Point-in-time recovery.** With `postgres.bundled.recovery.enabled` (and bundled PostgreSQL) the annotation above gives the Job a new name, so turning recovery on in an existing release, or changing the source or target, runs it; its `wait-for-db` init container waits until the recovered Cluster accepts connections. In a rebuilt cluster the Job is new anyway. Turning recovery off again returns the old name, which runs the Job once more against the current database, harmlessly.
- **Neither.** The rendered Job is byte-for-byte what it was at `942d497`; a render test pins those names, so an existing release gets no new Job from this change.

## Why no Helm hooks

- A post-install hook deadlocks `helm install --wait`: Helm waits for the replicas before it runs the hook, and the replicas wait for the migrations the hook would run.
- A pre-install hook runs before the bundled PostgreSQL Cluster exists, so there is no database to migrate.

## What a change must keep

- No Helm hook runs the migrations, and nothing here depends on Helm's `lookup`.
- The Job's name changes whenever the image changes, and nothing random goes into it.
- Replicas never migrate (`DISABLE_SCHEMA_UPDATE=true`) and wait on the ledger, not on the Job.
- While a restore of LiteLLM's database is requested no migration Job renders and LiteLLM is held at zero replicas, so the upgrade that ends the restore runs the migrations.
- A recovery's source and target are inputs of the Job's name; with neither a restore nor a recovery the pod, and so the name, does not move.

## Operating caveats

- **Pin `litellm.image.digest`.** With an empty digest and a tag that moves (the default is `main`), an upgrade renders the same Job name, so no migration runs. If the moved tag's image ships a migration the ledger lacks, a new replica that pulls it waits in `wait-for-migrations` indefinitely, while the old replicas keep serving; an image with no new migration starts as usual. This follows from how the name is built (task 9 review); it has not been observed.
- **A failed migration Job stays behind** after the next successful upgrade, because Helm does not delete an object that only a failed release created. Delete it by hand. Serving is not affected, since the replicas read the ledger, but anything that counts migration Jobs sees two. Observed locally while building the chart.
- **The connection budget.** `litellm.database.maxConnections` (default 40) is the budget across all replicas. Each replica's `database_connection_pool_limit` is `max(1, maxConnections // replicas)`, or the whole budget with zero replicas. The surge pod of a rollout holds one more share, and the migration Job's connections are not counted, so for the length of a rollout LiteLLM can hold more than `maxConnections` (task 9 review).
- **A second recovery with the same values runs nothing.** Recovering in the same release twice to the same `sourceServerName` and `targetTime` (delete the Cluster, upgrade with unchanged values) keeps the Job's name, so the completed Job is not run again over the older database. Delete the migration Job before that upgrade. Follows from the name; not tried.
- **Replicas left running through an in-cluster recovery** reconnect to the recovered Cluster and serve on it until the new Job has migrated it; they were started before, so nothing holds them. Stop LiteLLM (`litellm.replicas: 0`) for the recovery if that matters. Follows from the templates; not tried.

**Sources:** docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md (Task 9 and "Decisions this plan makes"); commits 9771388, 1e3eb3d, be18582 and 0d7b282; CI runs 47272176253, 47287753716 and 47314369367; charts/llmoxie/templates/litellm/; charts/llmoxie/templates/_backup.tpl; charts/llmoxie/templates/_validate.tpl; charts/llmoxie/files/wait_for_migrations.py

# Related Concepts
- [The maintainer's ten decisions for the llmoxie Helm chart, 2026-12-03](helm-chart-design-2026-12-03.md): Built in stage 1 of the chart this design describes
- [LiteLLM is pinned by version and digest, and upgrades across migrations are one-way](litellm-image-digest-pin-and-one-way-upgrade.md): The Job runs the one-way Prisma migrations, and its name follows the pinned image digest
