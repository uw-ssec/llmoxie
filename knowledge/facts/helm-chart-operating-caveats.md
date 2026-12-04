---
type: Fact
title: "Operating the Helm chart: restoring a pg_dump, rotating a database login, and what is fixed at install"
description: "Restore litellm_db in two upgrades, LiteLLM at zero replicas while the restore is requested and back with it off, which reruns its migrations; a restore records itself and skips a dump already restored; a changed login Secret needs the setup Job deleted before the upgrade; uninstalling keeps the bundled Cluster and its backup ObjectStore; with the site's own S3 and MLflow on, a Bedrock model names its AWS credentials in its params; the bundled object store's size and storage class cannot change after install."
tags: [helm, operations, restore, postgres, runbook]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T10:34:13Z" }
status: stable
code_refs: [charts/llmoxie/templates/backup/pgdump-restore-job.yaml, scripts/restore_postgres.py, charts/llmoxie/templates/postgres/setup-job.yaml, charts/llmoxie/files/db_setup.sh, charts/llmoxie/templates/postgres/cluster.yaml, charts/llmoxie/templates/object-storage/statefulset.yaml]
---

**Status:** found while building stage 1 of the Helm chart (2026-12-03). Each item names whether it was observed or follows from the code. The migration caveats are in the migrations concept and the continuous-backup caveats in the Barman Cloud concept; the backup-destination refusal's limits are in requirements/backups-outside-the-cluster.

## Restoring a pg_dump

The restore is a Job the chart renders only while `backup.pgDump.restore.enabled` is true: `<fullname>-pgdump-restore-<hash>`, where the hash covers only `backup.pgDump.restore.database` and `backup.pgDump.restore.dumpKey`, and `backup.pgDump.restore.force` while it is true. It runs `pg_restore --clean --if-exists`.

- Restoring `litellm_db` takes two upgrades. First stop LiteLLM (`litellm.replicas: 0`), best in an upgrade of its own so its connections close, and enable the restore with LiteLLM still at 0: since codex's second review (item C4, 2026-12-04) the chart refuses a restore of `litellm` while `litellm.replicas` is above zero, naming both values. While that restore is requested the chart renders no LiteLLM migration Job, so the upgrade removes the completed one. Then, once the restore Job has run, turn the restore off and set `litellm.replicas` back in a second upgrade: it creates the migration Job again, which brings a dump older than the image up to the image's schema, and the replicas wait on the ledger until it has. Without that second upgrade LiteLLM stays stopped. The pg_dump drill does these steps and asserts that no migration Job exists during the restore and that a new one, created after it, completes before LiteLLM serves (CI run 47314369367); the drill restores a dump from the same image, so an older ledger was not exercised. A restore of another database leaves LiteLLM and its migration Job alone. Details are in the migrations concept.
- Restoring `mlflow_db` should also have MLflow stopped, but the chart has no value for that: the MLflow Deployment has a fixed one replica. Restoring `mlflow_db` has not been run.
- Turn `backup.pgDump.restore.enabled` off once the Job has run. While it stays on, an upgrade that changes anything in the Job's pod (the backup image, the destination, the login) fails with "field is immutable", because the name, and so the Job, stays the same. That is Kubernetes' rule for a Job's pod template (task 12 and its review).
- A re-run restores nothing. `scripts/restore_postgres.py` records each restore in the restored database, in `llmoxie.restores` (its own schema, apart from what Prisma and Alembic manage in `public`): an identity `id`, the `dump_key` and `restored_at`. A run whose dump key is the newest row there prints that it was already restored and exits 0 without touching the database, so a finished Job deleted by a person, a cleanup policy or a GitOps self-heal comes back harmless. The row is written after `pg_restore`, so restoring a later dump, which carries the table with older rows, still leaves the new key newest. The pg_dump drill deletes the finished Job, upgrades, and checks that the Job that comes back skips (fix wave, 2026-12-04). Before then, deleting the Job restored again.
- To restore the same dump again on purpose, set `backup.pgDump.restore.force: true`: that names a new Job, which restores and records again. Turn it off once that Job has run; the plain Job then comes back and skips.
- A new `dumpKey` or `database` starts a new Job.

## Rotating a database login

The setup Job sets each login's password from its Secret on every run, but a changed Secret does not run the Job again: the Job's name hashes its pod and `db_setup.sh`, not the Secret's contents. To rotate, change the Secret, delete the setup Job (`<fullname>-postgres-setup-<hash>`), then upgrade. A cluster test (`test_the_setup_job_can_run_again`) exercises the delete-then-upgrade step; the drills show the reset itself, from new Secrets: a restored database takes a rebuilt cluster's newly generated passwords without any hand edit.

What renames the setup Job, and so runs it once more on the next upgrade, is a change to its rendered pod (the backup image, the database names, the Secrets it reads, its resources) or to `db_setup.sh`, even a comment. Since the fix wave (2026-12-04) a chart version bump alone does not: pod templates carry no `helm.sh/chart` label, and a render test pins that. A re-run is harmless, because the Job is safe to re-run.

The setup Job refuses, before changing anything, a database that already exists under another owner than its service's login (with each service on its own login), and a server older than PostgreSQL 16.

## Uninstalling, or leaving bundled PostgreSQL

The CloudNativePG Cluster carries `helm.sh/resource-policy: keep`, so `helm uninstall`, or changing `postgres.mode` away from `bundled`, leaves the Cluster and its volumes, as it leaves the bundled object store's. Since the codex review (2026-12-04) the Barman Cloud ObjectStore `<fullname>-backup` carries it too, because the kept Cluster's WAL archiver names it: the kept Cluster goes on archiving WAL (the ScheduledBackup is not kept, so no base backup is taken while the release is gone), and the Secret `backup.destination.existingSecret` names, which is the site's own and never generated, must stay while it runs. Delete them with `kubectl delete cluster <fullname>-postgres` and then `kubectl delete objectstore <fullname>-backup` when the data is no longer wanted. Turning `backup.enabled` off while PostgreSQL stays bundled drops the plugin from the Cluster and leaves the ObjectStore behind, unused: delete it the same way, or turn backups on again, which adopts it. Observed on the local stack on 2026-12-04 with Helm 4.3: after an uninstall the Cluster kept its uid, volume and data; installing again adopted it without error, and the setup Job set the login to a newly generated password. CloudNativePG reads `bootstrap` only when it creates a Cluster, so installing again with `postgres.bundled.recovery.enabled: true` over a kept Cluster recovers nothing: to recover in the same Kubernetes cluster, delete the kept Cluster first (`kubectl delete cluster <fullname>-postgres`); this follows from CloudNativePG's design and was not tried on this chart. Observed on the local stack on 2026-12-04 with both kept: after an uninstall a WAL switch was archived (`pg_stat_archiver` moved to the new segment with no failure, and the plugin sidecar logged `Archived WAL file`); installing again adopted both with their uids; with `backup.enabled` off the Cluster lost its plugin and the ObjectStore stayed; turning it on again adopted the ObjectStore, and archiving resumed after one failed attempt while the PostgreSQL pod restarted with the sidecar.

## A Bedrock model with the site's own S3 store

The LiteLLM container's `env` wins over its `envFrom`, so whatever standard AWS variable the chart sets there hides a model provider's from `litellm.envFromSecrets`. Since the codex review (2026-12-04) the request logger reads its own variables (`LLMOXIE_LOG_ENDPOINT_URL`, `LLMOXIE_LOG_REGION`, `LLMOXIE_LOG_ACCESS_KEY_ID`, `LLMOXIE_LOG_SECRET_ACCESS_KEY`), and the chart sets none of `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION` or `AWS_ENDPOINT_URL` on LiteLLM with bundled storage or Azure Blob, or with `objectStorage.mode: s3` and MLflow off. One overlap remains: with `objectStorage.mode: s3` and `mlflow.enabled`, MLflow's client in LiteLLM writes artifacts to the store directly and reads only the standard credential and region variables, so the chart sets `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_DEFAULT_REGION` to the store's (never `AWS_ENDPOINT_URL`: MLflow has `MLFLOW_S3_ENDPOINT_URL`). In that mode a Bedrock model must name its own credentials and region in its `params` (`aws_access_key_id: os.environ/<VAR>`, `aws_secret_access_key`, `aws_region_name`) rather than rely on the standard variables. Follows from the templates (render tests pin each mode); no Bedrock model was run.

## Fixed at install

- `objectStorage.bundled.storage` (size and storage class) cannot change after install: a StatefulSet's volume claim templates are immutable, so the upgrade fails. This is Kubernetes' rule; it was not tried on this chart.

## For stage 3

- Object names are built from the keys of `postgres.databases` (`<fullname>-db-<service>`, `<fullname>-pgdump-<service>`). A camelCase key such as `knowledgeHub` would make names Kubernetes rejects, and a long key would take a CronJob's name past its 52-character limit. Follows from the templates; not tried.
- MLflow has no value to stop it for a restore of `mlflow_db` (see above).

**Sources:** docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md (Tasks 5, 7, 12 and 14); commits 05ca791, 77e36f6, f8cad66, 6c52c0b and be18582; charts/llmoxie/templates/backup/pgdump-restore-job.yaml; charts/llmoxie/templates/postgres/setup-job.yaml; charts/llmoxie/files/db_setup.sh; charts/llmoxie/values.yaml

# Related Concepts
- [The Helm chart runs LiteLLM's migrations in a plain Job named by a hash of its pod, never in a Helm hook](../decisions/helm-chart-litellm-migrations-job.md): The migration Job's own caveats are recorded there
- [The Helm chart backs up bundled PostgreSQL through CloudNativePG's Barman Cloud plugin](../decisions/helm-chart-barman-cloud-plugin.md): The continuous-backup caveats are recorded there
- [A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key](litellm-restore-drill-results.md): The pg_dump drill follows the restore steps recorded here
