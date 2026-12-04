---
type: Fact
title: "Operating the Helm chart: restoring a pg_dump, rotating a database login, and what is fixed at install"
description: "Stop LiteLLM before a pg_dump restore and turn the restore off once it ran; a changed login Secret needs the setup Job deleted before the upgrade; the bundled object store's size and storage class cannot change after install."
tags: [helm, operations, restore, postgres, runbook]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T07:44:56Z" }
status: stable
code_refs: ["charts/llmoxie/templates/backup/pgdump-restore-job.yaml", "charts/llmoxie/templates/postgres/setup-job.yaml", "charts/llmoxie/files/db_setup.sh", "charts/llmoxie/templates/object-storage/statefulset.yaml"]
---

**Status:** found while building stage 1 of the Helm chart (2026-12-03). Each item names whether it was observed or follows from the code. The migration caveats are in the migrations concept and the continuous-backup caveats in the Barman Cloud concept; the backup-destination refusal's limits are in requirements/backups-outside-the-cluster.

## Restoring a pg_dump

The restore is a Job the chart renders only while `backup.pgDump.restore.enabled` is true: `<fullname>-pgdump-restore-<hash>`, where the hash covers only `backup.pgDump.restore.database` and `backup.pgDump.restore.dumpKey`. It runs `pg_restore --clean --if-exists`.

- Stop LiteLLM first (`litellm.replicas: 0`) in a separate upgrade, so the restore never runs under live connections. The pg_dump drill does this and passed in CI.
- Restoring `mlflow_db` should also have MLflow stopped, but the chart has no value for that: the MLflow Deployment has a fixed one replica. Restoring `mlflow_db` has not been run.
- Turn `backup.pgDump.restore.enabled` off once the Job has run. While it stays on, deleting the finished Job makes the next upgrade restore again, and an upgrade that changes anything in the Job's pod (the backup image, the destination, the login) fails with "field is immutable", because the name, and so the Job, stays the same. Both follow from how the Job is named (task 12 and its review); the immutable failure is Kubernetes' rule for a Job's pod template.
- A new `dumpKey` or `database` starts a new Job.

## Rotating a database login

The setup Job sets each login's password from its Secret on every run, but a changed Secret does not run the Job again: the Job's name hashes its pod and `db_setup.sh`, not the Secret's contents. To rotate, change the Secret, delete the setup Job (`<fullname>-postgres-setup-<hash>`), then upgrade. A cluster test exercises this. The same reset is what lets a restored database take a rebuilt cluster's newly generated passwords without any hand edit.

Changing `db_setup.sh` itself, even a comment, changes the Job's name, so the next upgrade of an existing release runs the setup Job once more. That is harmless, because the Job is safe to re-run.

## Fixed at install

- `objectStorage.bundled.storage` (size and storage class) cannot change after install: a StatefulSet's volume claim templates are immutable, so the upgrade fails. This is Kubernetes' rule; it was not tried on this chart.

**Sources:** docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md (Tasks 5, 7, 12 and 14); commits 05ca791, 77e36f6, f8cad66 and 6c52c0b; charts/llmoxie/templates/backup/pgdump-restore-job.yaml; charts/llmoxie/templates/postgres/setup-job.yaml; charts/llmoxie/files/db_setup.sh; charts/llmoxie/values.yaml

# Related Concepts
- [The Helm chart runs LiteLLM's migrations in a plain Job named by a hash of its pod, never in a Helm hook](../decisions/helm-chart-litellm-migrations-job.md): The migration Job's own caveats are recorded there
- [The Helm chart backs up bundled PostgreSQL through CloudNativePG's Barman Cloud plugin](../decisions/helm-chart-barman-cloud-plugin.md): The continuous-backup caveats are recorded there
- [A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key](litellm-restore-drill-results.md): The pg_dump drill follows the restore steps recorded here
