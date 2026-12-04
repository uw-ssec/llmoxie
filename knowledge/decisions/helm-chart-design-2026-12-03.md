---
type: Decision
title: "The maintainer's ten decisions for the llmoxie Helm chart, 2026-12-03"
description: "Whole platform in three stages, AKS first on a bare cluster, one self-contained chart with values as the interface, Prometheus-operator monitoring, managed PostgreSQL and storage accounts supported, compose removed later, all five databases restored to one moment, Azure-like accounts."
tags: [helm, kubernetes, decisions, aks]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T07:44:40Z" }
status: stable
---

**Status:** decided by the maintainer on 2026-12-03 for the Helm chart tracked in #236, during the design discussion recorded in docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md ("Decided by the maintainer on 2026-12-03"). Stage 1 (core) was planned in docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md and built on branch `feature/helm-chart-stage-1`; stages 2 and 3 get plans of their own.

## Decisions

1. **Scope:** the whole platform in one design, built in three stages (core first).
2. **First target:** UW SSEC's own AKS install; design for a bare cluster.
3. **Foundation:** the chart is self-contained on a plain cluster, with the edge and sign-in switchable later.
4. **Build approach:** one chart with its own templates, and a values file as the interface.
5. **Monitoring:** the Prometheus operator is the alerting path on every site, including AKS; the chart ships scrape targets, alert rules and Grafana dashboards, puts that Grafana behind the edge and an admin-only login, and is on by default, while each cloud's Pulumi module keeps only the budget and one outside check (this replaced an earlier choice the same day to load rules into each cloud's own alerting).
6. **Database:** a cloud-managed PostgreSQL is a supported option, and the AKS install uses the existing flexible server.
7. **Storage:** a cloud storage account is a supported option (Azure Blob as a second protocol; see decisions/rustfs-bundled-object-store).
8. **docker-compose:** removed from the repository once the k3s stack runs the console's end-to-end suite; the deployment that runs from a copied compose file on a shared host keeps that file as its own, unsupported.
9. **Restore scope:** all five databases, restored to one moment; stored objects on the bundled store are not covered.
10. **Accounts:** Azure's behaviour by default, with sign-up and password reset as switches for sites with an SMTP server.

## Changed November decisions

The same day the maintainer withdrew "the chart speaks S3 only, and AKS runs RustFS like every other site", and "the Azure Blob code retires with the Container Apps deployment" no longer holds. Everything else decided on 2026-11-12 stands; see the related concepts.

## Not the maintainer's

The spec's "The agent's calls" list (CloudNativePG and Valkey, the backup engine, plain `helm install`, the bundled Traefik as the edge, and others) can be overturned and is not recorded here as decided.

**Sources:** issue #236; docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md

# Related Concepts
- [RustFS is the Helm chart's bundled object store, and S3 is its protocol](rustfs-bundled-object-store.md): Carries the November RustFS decision forward and adds Azure Blob as a second protocol (decision 7)
- [The chart takes the LiteLLM master and salt keys from the site's secret store and generates them only on request](litellm-keys-in-site-secret-store.md): Carries the November key custody decision forward, with the no-salt-key exception for the AKS install
- [Database backups live outside the cluster they protect](../requirements/backups-outside-the-cluster.md): Carries the backup location rule forward; decision 9 sets what a restore brings back
- [A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key](../facts/litellm-restore-drill-results.md): The November drill proved the pg_dump restore that decision 9 widens to all five databases
- [Traps in the local k3d stack: first boot, image pulls, off-site DNS, inotify, arm64 emulation and Helm's --wait](../facts/k3d-local-stack-traps.md): The local k3d stack replaces docker-compose under decision 8
