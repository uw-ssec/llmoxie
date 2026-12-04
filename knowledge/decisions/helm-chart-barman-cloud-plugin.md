---
type: Decision
title: "The Helm chart backs up bundled PostgreSQL through CloudNativePG's Barman Cloud plugin"
description: "Continuous backup uses the Barman Cloud plugin v0.16.0, not the deprecated in-tree barmanObjectStore; it needs the CloudNativePG operator 1.30.2, the plugin in the operator's namespace and cert-manager; the WAL archiver does not create the bucket, and a rebuilt cluster needs a new backup.continuous.serverName."
tags: [helm, backup, postgres, cloudnative-pg, barman]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T07:44:56Z" }
status: stable
code_refs: ["charts/llmoxie/templates/backup/objectstore.yaml", "charts/llmoxie/templates/backup/scheduledbackup.yaml", "charts/llmoxie/templates/postgres/cluster.yaml", "charts/llmoxie/templates/_backup.tpl", "scripts/k3s/versions.env"]
---

**Status:** built in stage 1 of the Helm chart (commit `f8cad66`, 2026-12-03). The `k3s bundled` CI job proves it to an S3 store (RustFS in the off-site k3d cluster), and the point-in-time drill restores from it (run 47287753716). It has not run to Azure Blob. The plugin choice is the stage 1 plan's call ("Decisions this plan makes"), which review can overturn.

## The choice

Continuous backup of bundled PostgreSQL uses CloudNativePG's Barman Cloud plugin, not the Cluster's in-tree `barmanObjectStore`. The plan records the in-tree field as deprecated and removed in operator 1.32, so a chart built on it would stop working at that operator version.

## Its prerequisites

- The CloudNativePG operator, pinned at 1.30.2 (chart `cloudnative-pg` 0.29.2).
- The plugin itself, pinned at v0.16.0 (chart `plugin-barman-cloud` 0.9.0), installed in the operator's namespace (`cnpg-system` in `scripts/k3s/up.sh`).
- cert-manager, which the plugin needs; the k3d stack installs chart v1.21.3 with `crds.enabled=true`. The chart itself uses no cert-manager object.

The pins live in `scripts/k3s/versions.env`, and `charts/llmoxie/README.md` states them; `tests/chart/test_readme.py` keeps the two in step. Only bundled PostgreSQL with `backup.enabled: true` needs the plugin: `llmoxie.validate` refuses to render that combination when the cluster serves no `barmancloud.cnpg.io/v1` ObjectStore. A site's own PostgreSQL is backed up with `pg_dump` only and needs none of the three.

## What the chart renders

- ObjectStore `<fullname>-backup` (`barmancloud.cnpg.io/v1`), pointing at `backup.destination`, with `endpointURL` and path-style addressing only when there is an S3 endpoint.
- The Cluster's `spec.plugins` entry for `barman-cloud.cloudnative-pg.io` as the WAL archiver, archiving under `backup.continuous.serverName` (empty: the Cluster's name, `<fullname>-postgres`).
- ScheduledBackup `<fullname>-backup` with `method: plugin` and `immediate: true`, so a new Cluster gets a base backup at once.
- With `postgres.bundled.recovery.enabled`, `bootstrap.recovery` from an `externalClusters` entry that reads the archive `sourceServerName` through the same ObjectStore.

## Found while building it

- **The WAL archiver does not create the bucket.** With no `pg-backups` bucket at the destination, archiving failed with `NoSuchBucket` (`barman-cloud-wal-archive` exit 4). `up.sh` creates the bucket off-site; a site must create it before turning backups on.
- **Turning backups on for a Cluster that is already running** leaves no base backup until the next schedule (up to a day by default). The immediate Backup is created while the operator restarts the instance to add the plugin's sidecar, and it fails with `requested plugin is not available: barman-cloud.cloudnative-pg.io`. WAL archives from then on. Take an on-demand Backup (`method: plugin`) by hand. A fresh install, as in CI, is not affected.
- **After a cluster is rebuilt, set a new `backup.continuous.serverName`**, also when the rebuild only restores a `pg_dump`. Barman refuses to archive a new Cluster into an archive that is not empty, so the default name would leave the new Cluster without point-in-time recovery. The chart refuses a reused name only when `postgres.bundled.recovery` is set, because without `lookup` or a cloud API it cannot tell a rebuild from a first install. The drills always set a fresh `<fullname>-postgres-r<n>`, so the default name failing has not been observed.

**Sources:** docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md ("Decisions this plan makes", Tasks 12 and 14); commits f8cad66 and 6c52c0b; CI run 47287753716; charts/llmoxie/templates/backup/; charts/llmoxie/templates/postgres/cluster.yaml; charts/llmoxie/templates/_validate.tpl; scripts/k3s/versions.env

# Related Concepts
- [Database backups live outside the cluster they protect](../requirements/backups-outside-the-cluster.md): The plugin archives to the off-cluster destination this requirement sets
- [A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key](../facts/litellm-restore-drill-results.md): The point-in-time drill restores from the plugin's archive
