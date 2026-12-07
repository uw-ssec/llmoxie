## 2026-12-07
* **Update**: Updated concept `facts/managed-redis-rollout-and-limits.md`.
* **Update**: Updated concept `facts/helm-chart-operating-caveats.md`.

## 2026-12-04
* **Update**: Updated concept `decisions/helm-chart-litellm-migrations-job.md`.
* **Update**: Updated concept `facts/helm-chart-operating-caveats.md`.
* **Update**: Linked `facts/helm-chart-operating-caveats.md` to `facts/litellm-restore-drill-results.md` (The pg_dump drill follows the restore steps recorded here).
* **Update**: Linked `facts/helm-chart-operating-caveats.md` to `decisions/helm-chart-barman-cloud-plugin.md` (The continuous-backup caveats are recorded there).
* **Update**: Linked `facts/helm-chart-operating-caveats.md` to `decisions/helm-chart-litellm-migrations-job.md` (The migration Job's own caveats are recorded there).
* **Update**: Linked `decisions/helm-chart-barman-cloud-plugin.md` to `facts/litellm-restore-drill-results.md` (The point-in-time drill restores from the plugin's archive).
* **Update**: Linked `decisions/helm-chart-barman-cloud-plugin.md` to `requirements/backups-outside-the-cluster.md` (The plugin archives to the off-cluster destination this requirement sets).
* **Update**: Linked `decisions/helm-chart-litellm-migrations-job.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (The Job runs the one-way Prisma migrations, and its name follows the pinned image digest).
* **Update**: Linked `decisions/helm-chart-litellm-migrations-job.md` to `decisions/helm-chart-design-2026-12-03.md` (Built in stage 1 of the chart this design describes).
* **Creation**: Documented concept `facts/helm-chart-operating-caveats.md` (Operating the Helm chart: restoring a pg_dump, rotating a database login, and what is fixed at install).
* **Creation**: Documented concept `decisions/helm-chart-barman-cloud-plugin.md` (The Helm chart backs up bundled PostgreSQL through CloudNativePG's Barman Cloud plugin).
* **Creation**: Documented concept `decisions/helm-chart-litellm-migrations-job.md` (The Helm chart runs LiteLLM's migrations in a plain Job named by a hash of its pod, never in a Helm hook).
* **Update**: Updated concept `facts/litellm-restore-drill-results.md`.
* **Update**: Updated concept `facts/k3d-local-stack-traps.md`.
* **Update**: Updated concept `architecture/backup-storage-isolated-stack.md`.
* **Update**: Updated concept `architecture/litellm-config-and-logger-mounted-as-secrets.md`.
* **Update**: Updated concept `decisions/litellm-keys-in-site-secret-store.md`.
* **Update**: Updated concept `decisions/helm-chart-design-2026-12-03.md`.
* **Update**: Updated concept `requirements/backups-outside-the-cluster.md`.
* **Update**: Updated concept `decisions/rustfs-bundled-object-store.md`.
* **Update**: Linked `decisions/helm-chart-design-2026-12-03.md` to `facts/k3d-local-stack-traps.md` (The local k3d stack replaces docker-compose under decision 8).
* **Update**: Linked `decisions/helm-chart-design-2026-12-03.md` to `facts/litellm-restore-drill-results.md` (The November drill proved the pg_dump restore that decision 9 widens to all five databases).
* **Update**: Linked `decisions/helm-chart-design-2026-12-03.md` to `requirements/backups-outside-the-cluster.md` (Carries the backup location rule forward; decision 9 sets what a restore brings back).
* **Update**: Linked `decisions/helm-chart-design-2026-12-03.md` to `decisions/litellm-keys-in-site-secret-store.md` (Carries the November key custody decision forward, with the no-salt-key exception for the AKS install).
* **Update**: Linked `decisions/helm-chart-design-2026-12-03.md` to `decisions/rustfs-bundled-object-store.md` (Carries the November RustFS decision forward and adds Azure Blob as a second protocol (decision 7)).
* **Creation**: Documented concept `decisions/helm-chart-design-2026-12-03.md` (The maintainer's ten decisions for the llmoxie Helm chart, 2026-12-03).
* **Update**: Linked `facts/k3d-local-stack-traps.md` to `requirements/backups-outside-the-cluster.md` (The second local cluster exists because backups must live outside the main one).
* **Update**: Linked `facts/litellm-restore-drill-results.md` to `requirements/backups-outside-the-cluster.md` (The restore reads the dump from the off-cluster backup destination).
* **Update**: Linked `facts/litellm-restore-drill-results.md` to `requirements/litellm-master-and-salt-key.md` (The drill shows what the master key being the encryption key means for a restore).
* **Update**: Linked `requirements/backups-outside-the-cluster.md` to `decisions/rustfs-bundled-object-store.md` (The bundled RustFS holds application data only; backups use a separate store).
* **Update**: Linked `requirements/backups-outside-the-cluster.md` to `architecture/backup-storage-isolated-stack.md` (The same rule on Azure, where backup storage is a separate Pulumi stack).
* **Update**: Linked `decisions/litellm-keys-in-site-secret-store.md` to `requirements/backups-outside-the-cluster.md` (Keys are kept apart from the backup destination).
* **Update**: Linked `decisions/litellm-keys-in-site-secret-store.md` to `requirements/litellm-master-and-salt-key.md` (New installs start with a salt key; the existing-database hazard still applies to the Azure move).
* **Update**: Linked `decisions/litellm-keys-in-site-secret-store.md` to `facts/litellm-restore-drill-results.md` (The drill verified that a restore needs only the old salt key).
* **Update**: Linked `decisions/rustfs-bundled-object-store.md` to `decisions/minio-replaced-by-azurite.md` (Both pick the object store behind MLflow artifacts; Azurite remains for the Azure and docker-compose path).
* **Creation**: Documented concept `facts/k3d-local-stack-traps.md` (Three traps in the local k3d stack: first-boot failure, image garbage collection, and slow cross-cluster DNS).
* **Creation**: Documented concept `facts/litellm-restore-drill-results.md` (A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key).
* **Creation**: Documented concept `requirements/backups-outside-the-cluster.md` (Database backups live outside the cluster they protect).
* **Creation**: Documented concept `decisions/litellm-keys-in-site-secret-store.md` (The chart takes the LiteLLM master and salt keys from the site's secret store and generates them only on request).
* **Creation**: Documented concept `decisions/rustfs-bundled-object-store.md` (RustFS is the Helm chart's bundled object store, and S3 is the storage protocol).
* **Update**: Updated concept `requirements/traefik-sidecar-allowlist-and-client-ip.md`.
* **Update**: Updated concept `bugs/litellm-redirects-to-internal-host-behind-edge.md`.
* **Update**: Updated concept `decisions/knowledge-hub-on-azure.md`.
* **Update**: Updated concept `decisions/console-on-azure.md`.
* **Update**: Updated concept `decisions/keycloak-identity-provider.md`.
* **Update**: Updated concept `bugs/infra-extract-completeness.md`.
* **Update**: Updated concept `architecture/backup-storage-isolated-stack.md`.
* **Update**: Updated concept `facts/production-readiness-gaps.md`.
* **Update**: Updated concept `decisions/console-design-direction.md`.
* **Update**: Updated concept `facts/ruff-rules-pinned-explicitly.md`.
* **Update**: Updated concept `decisions/data-pipeline-moves-to-llmoxie-analysis.md`.
* **Update**: Updated concept `facts/rebrand-compat-and-safe-names.md`.
* **Update**: Updated concept `architecture/pulumi-state-store-bootstrap.md`.
* **Update**: Updated concept `requirements/keep-llmaven-blob-container.md`.
* **Update**: Updated concept `decisions/docs-site-zensical-on-readthedocs.md`.
* **Update**: Updated concept `bugs/backup-job-default-traps.md`.
* **Update**: Updated concept `bugs/ci-false-green-and-repro-traps.md`.
* **Update**: Updated concept `facts/known-stale-docs.md`.
* **Update**: Linked `facts/zero-to-jupyterhub-auth.md` to `decisions/keycloak-identity-provider.md` (The realm a JupyterHub would sign in through, and the source of the preferred_username user id).
* **Creation**: Documented concept `facts/zero-to-jupyterhub-auth.md` (How sign-in works in the Zero to JupyterHub chart).

## 2026-12-03
* **Update**: Updated concept `facts/zensical-docs-build-traps.md`.
* **Update**: Updated concept `decisions/docs-site-zensical-on-readthedocs.md`.
* **Update**: Linked `decisions/docs-site-zensical-on-readthedocs.md` to `facts/image-builds-and-workflow-pinning.md` (Why docs.yml pins its actions to full SHAs).
* **Update**: Linked `decisions/docs-site-zensical-on-readthedocs.md` to `facts/pixi-lock-hash-needs-ci-version.md` (Why the docs environment was locked with CI's Pixi 0.85.0).
* **Update**: Linked `facts/zensical-docs-build-traps.md` to `decisions/docs-site-zensical-on-readthedocs.md` (The traps met while building the site this decision chose).
* **Creation**: Documented concept `decisions/docs-site-zensical-on-readthedocs.md` (The docs site is Zensical on Read the Docs, with pages that include the READMEs).
* **Creation**: Documented concept `facts/zensical-docs-build-traps.md` (Zensical build traps: strict misses snippet links, api-autonav HTML leaks into llms.txt).
* **Update**: Linked `requirements/pyproject-runtime-deps-gap.md` to `requirements/secret-loading-logs-use-pulumi-log.md` (secrets.py keeps pulumi.log when Pulumi is installed and prints the same stderr lines without it).
* **Update**: Updated concept `requirements/pyproject-runtime-deps-gap.md`.
* **Update**: Updated concept `decisions/calver-with-hatch-vcs.md`.

## 2026-12-02
* **Update**: Updated concept `bugs/backup-config-not-gitignored.md`.
* **Update**: Updated concept `facts/pixi-lock-hash-needs-ci-version.md`.
* **Update**: Updated concept `requirements/traefik-sidecar-allowlist-and-client-ip.md`.
* **Update**: Updated concept `requirements/secret-loading-logs-use-pulumi-log.md`.
* **Update**: Updated concept `requirements/pyproject-runtime-deps-gap.md`.
* **Update**: Updated concept `requirements/keep-llmaven-blob-container.md`.
* **Update**: Updated concept `facts/request-log-sources-differ.md`.
* **Update**: Updated concept `facts/rebrand-compat-and-safe-names.md`.
* **Update**: Updated concept `facts/production-readiness-gaps.md`.
* **Update**: Updated concept `facts/pixi-channel-change-resolves-all-envs.md`.
* **Update**: Updated concept `facts/loadtest-fallback-detection.md`.
* **Update**: Updated concept `facts/keycloak-bootstrap-admin-is-the-realm-jobs-login.md`.
* **Update**: Updated concept `facts/floci-az-e2e-feasibility.md`.
* **Update**: Updated concept `decisions/rebrand-keeps-deployed-identifiers.md`.
* **Update**: Updated concept `decisions/no-op-deploy-controls.md`.
* **Update**: Updated concept `decisions/infra-extract-design.md`.
* **Update**: Updated concept `decisions/data-pipeline-moves-to-llmoxie-analysis.md`.
* **Update**: Updated concept `decisions/config-updates-ruamel-round-trip.md`.
* **Update**: Updated concept `decisions/calver-with-hatch-vcs.md`.
* **Update**: Updated concept `bugs/infra-extract-completeness.md`.
* **Update**: Updated concept `bugs/image-defaults-point-at-frozen-packages.md`.
* **Update**: Updated concept `bugs/failed-pg-dump-can-consume-retention.md`.
* **Update**: Updated concept `bugs/cli-output-data-safety.md`.
* **Update**: Updated concept `bugs/backup-job-default-traps.md`.
* **Update**: Updated concept `architecture/litellm-config-and-logger-mounted-as-secrets.md`.
* **Update**: Updated concept `architecture/backup-storage-isolated-stack.md`.
* **Update**: Updated concept `architecture/pulumi-state-store-bootstrap.md`.

## 2026-12-01
* **Update**: Updated concept `decisions/rebrand-keeps-deployed-identifiers.md`.
* **Update**: Updated concept `bugs/image-defaults-point-at-frozen-packages.md`.
* **Update**: Updated concept `decisions/platform-only-scope.md`.
* **Update**: Linked `facts/single-host-compose-deployment.md` to `facts/litellm-mcp-stdio-servers.md` (MCP served on the same single-host deployment).
* **Update**: Linked `facts/single-host-compose-deployment.md` to `decisions/local-console-stack-in-compose.md` (The upstream compose file the core services were copied from).
* **Update**: Linked `facts/litellm-mcp-stdio-servers.md` to `decisions/knowledge-hub-on-azure.md` (A lighter alternative to the hub, without per-path permissions).
* **Update**: Linked `facts/litellm-skill-sandbox.md` to `facts/single-host-compose-deployment.md` (Why the host's Docker socket isn't mounted).
* **Update**: Linked `facts/litellm-skill-sandbox.md` to `facts/litellm-image-install-quirks.md` (Another package the fork image lacks, added the same ensurepip way).
* **Update**: Linked `bugs/litellm-skills-hook-gaps.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (Found in the pinned fork image).
* **Update**: Linked `bugs/litellm-skills-hook-gaps.md` to `facts/anthropic-messages-to-openai-models.md` (The other fix needed for skills on /v1/messages with self-hosted models).
* **Update**: Linked `bugs/litellm-skills-hook-gaps.md` to `facts/litellm-skill-sandbox.md` (Where the hook's code execution runs).
* **Update**: Linked `bugs/litellm-skills-hook-gaps.md` to `facts/litellm-stored-skills.md` (The storage and access model the hook reads skills from).
* **Creation**: Documented concept `facts/single-host-compose-deployment.md` (Running the core gateway on one shared host with Compose).
* **Creation**: Documented concept `facts/anthropic-messages-to-openai-models.md` (/v1/messages goes to /v1/responses on OpenAI-type models).
* **Creation**: Documented concept `facts/litellm-mcp-stdio-servers.md` (Serving an OKF bundle through LiteLLM as a stdio MCP server).
* **Creation**: Documented concept `facts/litellm-skill-sandbox.md` (Running LiteLLM skill code in a Docker-in-Docker sandbox).
* **Creation**: Documented concept `facts/litellm-stored-skills.md` (How LiteLLM stores skills and decides who can use them).
* **Creation**: Documented concept `bugs/litellm-skills-hook-gaps.md` (LiteLLM's built-in skills hook doesn't run skills on self-hosted models).
* **Update**: Linked `bugs/backup-config-not-gitignored.md` to `facts/rebrand-compat-and-safe-names.md` (A config-file rename must keep ignore patterns for both names).
* **Update**: Updated concept `bugs/backup-config-not-gitignored.md`.

## 2026-11-19
* **Update**: Updated concept `decisions/local-console-stack-in-compose.md`.
* **Update**: Linked `decisions/local-console-stack-in-compose.md` to `decisions/platform-only-scope.md` (The guard that names the stack's services, and the owner's choice of one compose file).
* **Update**: Updated concept `decisions/platform-only-scope.md`.
* **Creation**: Documented concept `decisions/local-console-stack-in-compose.md` (docker/docker-compose.yml runs the console and everything it needs, as a stopgap until the Helm chart).
* **Update**: Linked `decisions/console-knowledge-graph-in-browser.md` to `decisions/console-react-front-end.md` (Drawn on a canvas because the front end's policy allows no inline styles).
* **Creation**: Documented concept `decisions/console-knowledge-graph-in-browser.md` (The console's knowledge graph is laid out in the browser with d3-force on a canvas).
* **Update**: Updated concept `facts/request-log-sources-differ.md`.

## 2026-11-18
* **Update**: Updated concept `decisions/knowledge-hub-on-azure.md`.
* **Update**: Linked `decisions/knowledge-hub-on-azure.md` to `decisions/console-on-azure.md` (The hub extends the console's Azure rollout and reuses its database job, storage and realm).
* **Creation**: Documented concept `decisions/knowledge-hub-on-azure.md` (Knowledge hub on Azure).

## 2026-11-16
* **Update**: Updated concept `decisions/keycloak-identity-provider.md`.
* **Update**: Updated concept `bugs/key-vault-access-policy-replace.md`.
* **Update**: Linked `decisions/console-on-azure.md` to `bugs/key-vault-access-policy-replace.md` (Console vaults set access policies inline at creation, avoiding the AccessPolicy replace behavior).
* **Update**: Linked `decisions/console-on-azure.md` to `decisions/keycloak-identity-provider.md` (The console signs in through the Keycloak realm and adds its own client there).
* **Update**: Linked `decisions/console-on-azure.md` to `facts/deployer-is-contributor-no-role-assignments.md` (The console's vault-per-container design follows from the deployer having no role-assignment rights).
* **Creation**: Documented concept `facts/deployer-is-contributor-no-role-assignments.md` (The deployer is Contributor and cannot make Azure role assignments).
* **Creation**: Documented concept `decisions/console-on-azure.md` (The console runs on the Azure stack from a console block, with a vault per container and mail through ACS).
* **Update**: Linked `facts/keycloak-bootstrap-admin-is-the-realm-jobs-login.md` to `decisions/keycloak-identity-provider.md` (Operational constraint of the realm job).
* **Update**: Linked `bugs/litellm-redirects-to-internal-host-behind-edge.md` to `decisions/keycloak-identity-provider.md` (Surfaced by the LiteLLM SSO login behind the edge).
* **Update**: Linked `bugs/litellm-redirects-to-internal-host-behind-edge.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (The fix ships in the pinned fork build).
* **Creation**: Documented concept `facts/keycloak-bootstrap-admin-is-the-realm-jobs-login.md` (Keycloak's temporary admin is the realm job's login, so don't delete it).
* **Creation**: Documented concept `bugs/litellm-redirects-to-internal-host-behind-edge.md` (LiteLLM's own redirects pointed at its internal address behind the edge).
* **Update**: Updated concept `decisions/litellm-image-digest-pin-and-one-way-upgrade.md`.
* **Update**: Updated concept `requirements/litellm-master-and-salt-key.md`.

## 2026-11-14
* **Update**: Updated concept `decisions/keycloak-identity-provider.md`.
* **Update**: Updated concept `decisions/stay-on-oss-litellm-gateway.md`.
* **Update**: Linked `decisions/keycloak-identity-provider.md` to `decisions/stay-on-oss-litellm-gateway.md` (LiteLLM SSO for the Admin UI uses the uw-ssec fork and Keycloak).
* **Update**: Linked `decisions/keycloak-identity-provider.md` to `requirements/traefik-sidecar-allowlist-and-client-ip.md` (The edge allowlist and client-IP trust the Keycloak admin console and login routes depend on).
* **Creation**: Documented concept `decisions/keycloak-identity-provider.md` (Keycloak is the identity provider).
* **Update**: Updated concept `decisions/litellm-image-digest-pin-and-one-way-upgrade.md`.

## 2026-11-13
* **Update**: Updated concept `decisions/console-design-direction.md`.
* **Update**: Linked `decisions/console-design-direction.md` to `decisions/console-dashboard-layout.md` (The direction and review behind the dashboard layout that concept describes).
* **Creation**: Documented concept `decisions/console-design-direction.md` (The console's design direction, what the design review settled, and what it left open).
* **Update**: Updated concept `decisions/console-dashboard-layout.md`.
* **Update**: Linked `decisions/console-dashboard-layout.md` to `decisions/console-react-front-end.md` (The dashboard layout is built on that React front end and keeps its rules: the strict content security policy, field-by-field responses, keys in memory only).
* **Creation**: Documented concept `decisions/console-dashboard-layout.md` (The console is a sidebar dashboard that shows only figures the server sent, with no charts until analytics exist).
* **Update**: Linked `decisions/console-react-front-end.md` to `decisions/platform-only-scope.md` (The console this front end belongs to is in the repo's scope by that decision).
* **Creation**: Documented concept `decisions/console-react-front-end.md` (The console's pages are a React application served by console-web, under a policy that allows nothing inline).
* **Update**: Updated concept `decisions/platform-only-scope.md`.
* **Update**: Updated concept `facts/litellm-image-install-quirks.md`.
* **Update**: Updated concept `decisions/stay-on-oss-litellm-gateway.md`.
* **Update**: Updated concept `decisions/litellm-image-digest-pin-and-one-way-upgrade.md`.
* **Update**: Updated concept `decisions/no-op-deploy-controls.md`.
* **Update**: Updated concept `requirements/traefik-sidecar-allowlist-and-client-ip.md`.
* **Update**: Updated concept `decisions/monitoring-alerts-config.md`.

## 2026-11-12
* **Update**: Updated concept `decisions/monitoring-alerts-config.md`.
* **Update**: Updated concept `facts/litellm-image-install-quirks.md`.
* **Update**: Updated concept `bugs/failed-pg-dump-can-consume-retention.md`.
* **Update**: Updated concept `decisions/litellm-image-digest-pin-and-one-way-upgrade.md`.

## 2026-11-06
* **Update**: Updated concept `decisions/monitoring-alerts-config.md`.
* **Update**: Updated concept `facts/production-readiness-gaps.md`.
* **Update**: Linked `decisions/monitoring-alerts-config.md` to `facts/production-readiness-gaps.md` (Alerting closes the monitoring gaps this fact tracks and records how the alert config behaves).
* **Creation**: Documented concept `decisions/monitoring-alerts-config.md` (Monitoring alerts are email-only, opt-in per environment, and the budget is scoped to the resource group).

## 2026-11-05
* **Update**: Updated concept `architecture/backup-storage-isolated-stack.md`.
* **Update**: Updated concept `requirements/foundry-subnet-only-network-acl.md`.
* **Update**: Updated concept `requirements/traefik-sidecar-allowlist-and-client-ip.md`.
* **Update**: Updated concept `decisions/stay-on-oss-litellm-gateway.md`.
* **Update**: Linked `decisions/calver-with-hatch-vcs.md` to `facts/image-builds-and-workflow-pinning.md` (Tags drive the same image workflow).
* **Update**: Linked `facts/production-readiness-gaps.md` to `facts/managed-redis-rollout-and-limits.md` (Redis was split out of #193).
* **Update**: Linked `facts/production-readiness-gaps.md` to `requirements/litellm-master-and-salt-key.md` (Salt key was split out of #193).
* **Update**: Linked `facts/known-stale-docs.md` to `bugs/ci-false-green-and-repro-traps.md` (Workflow docs that have drifted).
* **Update**: Linked `facts/known-stale-docs.md` to `facts/ruff-rules-pinned-explicitly.md` (Another rule file that has drifted).
* **Update**: Linked `requirements/pyproject-runtime-deps-gap.md` to `facts/pixi-lock-hash-needs-ci-version.md` (Fixing this edits pyproject.toml and stales the lock).
* **Update**: Linked `facts/image-builds-and-workflow-pinning.md` to `bugs/ci-false-green-and-repro-traps.md` (What CI does and doesn't cover).
* **Update**: Linked `facts/ruff-rules-pinned-explicitly.md` to `facts/pixi-lock-hash-needs-ci-version.md` (This edit is what staled the lock on #210).
* **Update**: Linked `facts/pixi-channel-change-resolves-all-envs.md` to `facts/pixi-lock-hash-needs-ci-version.md` (Same lockfile, different stale-lock cause).
* **Update**: Linked `facts/pixi-lock-hash-needs-ci-version.md` to `bugs/ci-false-green-and-repro-traps.md` (Another way local and CI results differ).
* **Update**: Linked `decisions/minio-replaced-by-azurite.md` to `decisions/platform-only-scope.md` (The scope guard pins the resulting compose services).
* **Update**: Linked `decisions/config-updates-ruamel-round-trip.md` to `architecture/pulumi-state-store-bootstrap.md` (Bootstrap writes state names back through this updater).
* **Update**: Linked `bugs/cli-output-data-safety.md` to `architecture/backup-storage-isolated-stack.md` (The captured value feeds the backup job's deployment).
* **Update**: Linked `facts/request-log-sources-differ.md` to `decisions/data-pipeline-moves-to-llmoxie-analysis.md` (Sources the analysis pipeline consumes).
* **Update**: Linked `facts/request-log-sources-differ.md` to `decisions/infra-extract-design.md` (Which sources extract reads).
* **Update**: Linked `bugs/infra-extract-completeness.md` to `decisions/infra-extract-design.md` (Completeness gaps in the same command).
* **Update**: Linked `decisions/infra-extract-design.md` to `decisions/data-pipeline-moves-to-llmoxie-analysis.md` (Extract output feeds the analysis pipeline).
* **Update**: Linked `requirements/secret-loading-logs-use-pulumi-log.md` to `decisions/rebrand-keeps-deployed-identifiers.md` (The same loader's env prefix is part of the rebrand plan).
* **Update**: Linked `facts/loadtest-fallback-detection.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (Headers need rechecking on the pinned version).
* **Update**: Linked `decisions/stay-on-oss-litellm-gateway.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (The version this snapshot was read at).
* **Update**: Linked `architecture/litellm-config-and-logger-mounted-as-secrets.md` to `decisions/no-op-deploy-controls.md` (Revision controls that decide when a config change takes effect).
* **Update**: Linked `requirements/litellm-master-and-salt-key.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (The boot check arrived with this upgrade).
* **Update**: Linked `facts/litellm-image-install-quirks.md` to `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (How the pinned image is extended).
* **Update**: Linked `bugs/backup-config-not-gitignored.md` to `architecture/backup-storage-isolated-stack.md` (Config file for the same backup path).
* **Update**: Linked `bugs/failed-pg-dump-can-consume-retention.md` to `architecture/backup-storage-isolated-stack.md` (A failure mode of the same job).
* **Update**: Linked `bugs/backup-job-default-traps.md` to `architecture/backup-storage-isolated-stack.md` (Configuration traps in the backup job).
* **Update**: Linked `architecture/backup-storage-isolated-stack.md` to `architecture/pulumi-state-store-bootstrap.md` (The main stack's group and state store are bootstrapped differently).
* **Update**: Linked `facts/floci-az-e2e-feasibility.md` to `facts/managed-redis-rollout-and-limits.md` (Another case where mocks prove inputs, not deployability).
* **Update**: Linked `requirements/traefik-sidecar-allowlist-and-client-ip.md` to `facts/production-readiness-gaps.md` (Addresses the public-surface item in #193).
* **Update**: Linked `requirements/foundry-subnet-only-network-acl.md` to `decisions/no-op-deploy-controls.md` (Disabled features must keep --expect-no-changes passing).
* **Update**: Linked `facts/managed-redis-rollout-and-limits.md` to `decisions/no-op-deploy-controls.md` (Enabling Redis is a one-time expected diff).
* **Update**: Linked `facts/fresh-stack-startup-requirements.md` to `bugs/key-vault-access-policy-replace.md` (Access policy ordering).
* **Update**: Linked `facts/custom-domains-declarative-certificate-manual.md` to `decisions/no-op-deploy-controls.md` (Declarative ingress is one source of unexpected deploy diffs).
* **Update**: Linked `decisions/no-op-deploy-controls.md` to `architecture/pulumi-state-store-bootstrap.md` (The preview gate refuses when bootstrap would change Azure).
* **Update**: Linked `bugs/azure-subscription-and-expired-login.md` to `architecture/pulumi-state-store-bootstrap.md` (Both concern what deploy does before Pulumi runs).
* **Update**: Linked `requirements/keep-llmaven-blob-container.md` to `decisions/rebrand-keeps-deployed-identifiers.md` (One of the identifiers that must not change).
* **Update**: Linked `bugs/image-defaults-point-at-frozen-packages.md` to `decisions/rebrand-keeps-deployed-identifiers.md` (Part of the unfinished rename).
* **Update**: Linked `facts/rebrand-compat-and-safe-names.md` to `decisions/rebrand-keeps-deployed-identifiers.md` (Compatibility details for the same rebrand).
* **Update**: Linked `facts/project-history-superseded-directions.md` to `decisions/platform-only-scope.md` (Earlier stages of the project scope).
* **Update**: Linked `decisions/data-pipeline-moves-to-llmoxie-analysis.md` to `decisions/platform-only-scope.md` (The same scoping decision applied to the data pipeline).
* **Creation**: Documented concept `decisions/calver-with-hatch-vcs.md` (Releases use CalVer vYYYY.M.MICRO, with the version from hatch-vcs (planned)).
* **Creation**: Documented concept `facts/production-readiness-gaps.md` (Production-readiness gaps are tracked in #193, and some settings do less than they suggest).
* **Creation**: Documented concept `facts/known-stale-docs.md` (Docs and comments that disagree with the code at e248584).
* **Creation**: Documented concept `requirements/pyproject-runtime-deps-gap.md` (jsonlines and mlflow are imported by the package but declared only in pixi.toml).
* **Creation**: Documented concept `facts/image-builds-and-workflow-pinning.md` (Image builds never run on PRs, and workflow actions are pinned by SHA).
* **Creation**: Documented concept `facts/ruff-rules-pinned-explicitly.md` (Ruff rules are pinned explicitly so hook updates can't widen lint policy).
* **Creation**: Documented concept `bugs/ci-false-green-and-repro-traps.md` (CI was once green while tests failed, and two traps make CI failures hard to reproduce).
* **Creation**: Documented concept `facts/pixi-channel-change-resolves-all-envs.md` (Changing workspace channels re-solves every Pixi environment).
* **Creation**: Documented concept `facts/pixi-lock-hash-needs-ci-version.md` (Any pyproject.toml edit can stale pixi.lock, and a newer local Pixi hides it).
* **Creation**: Documented concept `decisions/minio-replaced-by-azurite.md` (Azurite replaced MinIO for local MLflow artifacts).
* **Creation**: Documented concept `decisions/config-updates-ruamel-round-trip.md` (Config updates use a ruamel.yaml round-trip, not regex or PyYAML).
* **Creation**: Documented concept `bugs/cli-output-data-safety.md` (CLI tidy-ups can corrupt captured values).
* **Creation**: Documented concept `facts/request-log-sources-differ.md` (ADLS logs, LiteLLM spend logs and MLflow traces are different datasets).
* **Creation**: Documented concept `bugs/infra-extract-completeness.md` (infra extract has no pagination, and a malformed response still skips a day).
* **Creation**: Documented concept `decisions/infra-extract-design.md` (infra extract sits under infra and writes day-partitioned JSONL).
* **Creation**: Documented concept `requirements/secret-loading-logs-use-pulumi-log.md` (Secret-loading diagnostics stay on pulumi.log).
* **Creation**: Documented concept `facts/loadtest-fallback-detection.md` (Load test fallback detection depends on /model/info, because /v1/messages hides fallbacks).
* **Creation**: Documented concept `decisions/stay-on-oss-litellm-gateway.md` (LiteLLM stays as the gateway; OSS limits shape what must be built around it).
* **Creation**: Documented concept `architecture/litellm-config-and-logger-mounted-as-secrets.md` (LiteLLM's config and logger are mounted at deploy time, not built into the image).
* **Creation**: Documented concept `requirements/litellm-master-and-salt-key.md` (Never add a fresh salt key to an existing database, and rotate the master key by migration).
* **Creation**: Documented concept `facts/litellm-image-install-quirks.md` (The LiteLLM image has no pip, wget or curl, and needs mlflow-skinny).
* **Creation**: Documented concept `decisions/litellm-image-digest-pin-and-one-way-upgrade.md` (LiteLLM is pinned by version and digest, and upgrades across migrations are one-way).
* **Creation**: Documented concept `bugs/backup-config-not-gitignored.md` (llmaven-backup-config.yaml isn't covered by .gitignore).
* **Creation**: Documented concept `bugs/failed-pg-dump-can-consume-retention.md` (A failed pg_dump can leave a truncated blob that counts toward retention).
* **Creation**: Documented concept `bugs/backup-job-default-traps.md` (Backup job defaults disagree with the docs and may miss the important database).
* **Creation**: Documented concept `architecture/backup-storage-isolated-stack.md` (Backup storage is a separate Pulumi stack; the backup job stays in the main stack).
* **Creation**: Documented concept `facts/floci-az-e2e-feasibility.md` (Azure E2E through floci-az needs a spike and can't replace a real preview).
* **Creation**: Documented concept `requirements/traefik-sidecar-allowlist-and-client-ip.md` (Path-level access control needs a sidecar with an allowlist (planned)).
* **Creation**: Documented concept `requirements/foundry-subnet-only-network-acl.md` (Stack-managed Foundry accepts traffic only from the Container Apps subnet (planned)).
* **Creation**: Documented concept `facts/managed-redis-rollout-and-limits.md` (Managed Redis arrives automatically on the next deploy and is unproven live).
* **Creation**: Documented concept `facts/fresh-stack-startup-requirements.md` (What a fresh stack needs for LiteLLM to start).
* **Creation**: Documented concept `facts/custom-domains-declarative-certificate-manual.md` (Custom domains are declarative; issuing the certificate stays manual).
* **Creation**: Documented concept `decisions/no-op-deploy-controls.md` (Making a deploy a true no-op: revisions, probes and the preview gate).
* **Creation**: Documented concept `bugs/key-vault-access-policy-replace.md` (Key Vault access policies get wiped by two separate mechanisms).
* **Creation**: Documented concept `bugs/azure-subscription-and-expired-login.md` (The configured subscription has two paths, and az account show doesn't prove the login works).
* **Creation**: Documented concept `architecture/pulumi-state-store-bootstrap.md` (The Pulumi state store and resource group live outside the Pulumi program).
* **Creation**: Documented concept `requirements/keep-llmaven-blob-container.md` (Never drop the llmaven blob container from storage config).
* **Creation**: Documented concept `bugs/image-defaults-point-at-frozen-packages.md` (infra init and schema defaults still point at frozen llmaven-* images).
* **Creation**: Documented concept `facts/rebrand-compat-and-safe-names.md` (Rebrand compatibility plan, and llmaven names that look like deployed state but aren't).
* **Creation**: Documented concept `decisions/rebrand-keeps-deployed-identifiers.md` (The llmoxie rebrand must not rename identifiers that carry live state).
* **Creation**: Documented concept `facts/project-history-superseded-directions.md` (Earlier directions that were dropped, and PRs closed with no stated reason).
* **Creation**: Documented concept `decisions/data-pipeline-moves-to-llmoxie-analysis.md` (New data-pipeline features belong in llmoxie-analysis, not src/llmaven/data).
* **Creation**: Documented concept `decisions/platform-only-scope.md` (The repo is the LiteLLM and MLflow platform only; RAG lives in llmoxie-rag).

## 2026-10-28
* **Creation**: Initialized OKF v0.2 knowledge bundle.
