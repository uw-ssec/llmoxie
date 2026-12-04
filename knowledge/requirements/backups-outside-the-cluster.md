---
type: Requirement
title: Database backups live outside the cluster they protect
description: "Owner directive for the Helm chart in #236: the chart bundles no backup destination and backups never go to the bundled RustFS; the local stack uses a second k3d cluster. The engine (CloudNativePG continuous backup plus an optional pg_dump job) is the 2026-12-03 spec's agent's call."
tags: [backup, helm, kubernetes, postgres, rustfs]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T01:17:03Z" }
status: stable
governance: constraint
code_refs: ["charts/llmoxie/**", "scripts/k3s/**"]
---

**Status at a7e7d32:** directive from the project owner on 2026-11-12 for the Helm chart tracked in #236. Implemented only in the uncommitted prototype on branch `llmoxie-helm`. The maintainer repeated it on 2026-12-03.

## Requirement

A site's database backups live in a separate place from the cluster they protect. The Azure deployment already follows this rule: backup storage is its own Pulumi stack so that destroying the main stack cannot take the backups with it.

## What must hold in the chart

- The chart bundles no backup destination. Backups never go to the release's bundled RustFS.
- `backup.storage` (endpoint, region, bucket, key Secret) is configured separately from `objectStorage`.
- With `backup.enabled=true` and no destination, the chart refuses to install. It also refuses a destination equal to its own bundled store. These two checks are the agent's choice of enforcement, not the owner's words; the chart cannot verify that a destination is really elsewhere.

## Backup engine (an agent's call)

Chosen in the 2026-12-03 spec (docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md) as an agent's call, which the maintainer can overturn; it is not an owner directive like the location rule above: CloudNativePG continuous backup to the off-cluster destination for bundled PostgreSQL, which gives point-in-time restore, plus an optional `pg_dump` job, one per database. With a site's own PostgreSQL the server's own point-in-time restore is the site's, and the `pg_dump` job is on by default as the off-server copy. Both write to the destination this requirement describes.

## Local stack

The owner asked for a separate cluster in the local prototype. `scripts/k3s/up.sh` creates a second k3d cluster, `llmoxie-backup`, that runs only RustFS. Both clusters join the Docker network `llmoxie-local`, and the backup job reaches the store at `http://k3d-llmoxie-backup-server-0:30900`.

Verified on 2026-11-12: with the main cluster stopped, the dump was read from the backup cluster (276,921 bytes, starting with `PGDMP`), and the main cluster's RustFS held no `backups` bucket.

## Not settled

- Restore was neither designed nor prototyped in November. The 2026-12-03 spec designs it (a runbook plus a Job the chart renders on request); it is not built yet.

**Sources:** issue #236; docs/superpowers/specs/2026-11-12-llmoxie-helm-chart-design.md (branch `llmoxie-helm`); docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md; charts/llmoxie/templates/backup.yaml; charts/llmoxie/templates/_helpers.tpl; scripts/k3s/up.sh

# Related Concepts
- [Backup storage is a separate Pulumi stack; the backup job stays in the main stack](../architecture/backup-storage-isolated-stack.md): The same rule on Azure, where backup storage is a separate Pulumi stack
- [RustFS is the Helm chart's bundled object store, and S3 is its protocol](../decisions/rustfs-bundled-object-store.md): The bundled RustFS holds application data only; backups use a separate store
