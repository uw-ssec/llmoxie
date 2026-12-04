# Infrastructure (Pulumi on Azure)

**Load when:** working on `src/llmoxie/infrastructure/`,
`src/llmoxie/infrastructure_backup/` or `src/llmoxie/deployment/`, or running
any `llmoxie infra` / `llmoxie backup-infra` command.

## Safety First

`deploy`, `destroy`, `refresh`, `cancel` and `backup-infra deploy` change real
Azure resources or Pulumi state. `keycloak-users` creates accounts in the live
Keycloak realm, and `loadtest` sends real model requests, billed by the
provider, to the LiteLLM proxy in `LLMOXIE_SECRETS_LITELLM_BASE_URL`. **Get
explicit human approval before running any of them**, including
`deploy --preview`. `--preview` skips the Pulumi update, but first
`initialize_azure_infra()` (`deployment/deploy.py`) creates the resource group
and Pulumi state storage if the config doesn't name existing ones.
`deploy --expect-no-changes` refuses to run when those aren't set.

## Components

The optional components each have their own rule file. Load the one you are
working on; the safety rules above apply to every command in them.

- [infrastructure-traefik.md](infrastructure-traefik.md): the Traefik edge in
  front of the stack and the older LiteLLM sidecar proxy
- [infrastructure-keycloak.md](infrastructure-keycloak.md): Keycloak, the realm
  job and the oauth2-proxy logins
- [infrastructure-console.md](infrastructure-console.md): the console's apps,
  jobs, vaults, mail and invitee accounts
- [infrastructure-knowledge-hub.md](infrastructure-knowledge-hub.md): the
  okf-hub knowledge store beside the console

## Prerequisites

- Pulumi CLI: `pixi run -e llmoxie install-pulumi` in the dev environment, or
  `llmoxie infra install-pulumi` from a pip install. Deploy commands use a
  usable `pulumi` on PATH, else the one that command installed in
  `~/.pulumi/versions/<sdk-version>`; they never download it themselves.
  `infra validate` checks for it.
- Azure CLI authenticated: `az login`
- A config file, `llmoxie-config.yaml` by default. It is gitignored and holds
  secrets; never commit it. Real environment configs live in the private
  `uw-ssec/llmaven-deploy` repository.

## Commands

Run them as `pixi run -e llmoxie llmoxie infra <command>`. `--config/-c` selects
the config file; `init`, `install-pulumi`, `extract` and `loadtest` don't take
it.

| Command          | What it does                                                                                                                                                                                                   |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `init`           | Writes a config with defaults (`-e dev\|staging\|prod`, `-o <path>`, `--no-interactive`)                                                                                                                       |
| `validate`       | Checks the config (`--strict` fails on warnings, `--env-file` for secrets)                                                                                                                                     |
| `install-pulumi` | Installs the Pulumi CLI the other commands drive (`--root`, `--version`)                                                                                                                                       |
| `deploy`         | Deploys (`--preview`, `--yes`, `--expect-no-changes`, `--env-file`)                                                                                                                                            |
| `status`         | Shows the deployed stack's status                                                                                                                                                                              |
| `refresh`        | Refreshes Pulumi state from Azure (`--yes`)                                                                                                                                                                    |
| `cancel`         | Cancels a stuck Pulumi update                                                                                                                                                                                  |
| `destroy`        | Runs `pulumi destroy` on the stack (`--yes`). The resource group and the Pulumi state storage aren't in the stack and stay, and so do the hub's retained storage account and container                         |
| `extract`        | Exports LiteLLM spend logs or MLflow traces (`--source litellm\|mlflow`) for UTC dates `--from` to `--to` (both required) as daily JSONL files in a zip (`--out`; `--no-zip` writes a directory; `--env-file`) |
| `keycloak-users` | Creates Keycloak accounts for invitees from a CSV (`--csv`, `--out`, `--dry-run`, `--yes`)                                                                                                                     |
| `loadtest`       | Replays the Anthropic Messages requests in a JSONL file against the LiteLLM proxy (`--model`, `--workers`, `--output`, `--env-file`)                                                                           |

The separate backup stack has its own commands: `llmoxie backup-infra deploy`
and `llmoxie backup-infra output`.

## Key Files

| Path                                    | Purpose                                                                                                                                                                     |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/llmoxie/infrastructure/main.py`    | Pulumi program for the main stack                                                                                                                                           |
| `src/llmoxie/infrastructure/resources/` | Container apps, database, Key Vault, storage, Redis, Foundry, the Traefik edge, Keycloak, the console, the knowledge hub, monitoring, and the LiteLLM ADL and spend loggers |
| `src/llmoxie/infrastructure/config/`    | Config models loaded from the YAML                                                                                                                                          |
| `src/llmoxie/infrastructure_backup/`    | Pulumi program for the backup stack                                                                                                                                         |
| `src/llmoxie/deployment/`               | `init`, `validate`, `deploy` logic, the backup stack deploy, `keycloak-users`, `loadtest` and the Pulumi CLI lookup                                                         |

## Deployed Resources

The program does not create the resource group. `deploy` creates it with `az`,
together with the Pulumi state storage, unless the config names existing ones.

- Virtual network with `container-apps-subnet` and `postgres-subnet`, and the
  PostgreSQL private DNS zone
- Container Apps managed environment, with the LiteLLM and MLflow container apps
  (`litellm.enabled` and `mlflow.enabled`, both on by default)
- Azure Database for PostgreSQL flexible server and its databases
- Storage account (ADLS Gen2) and the blob containers in `storage.containers`
- Key Vault for secrets
- One user-assigned managed identity, `<project>-<env>-apps-identity`, shared by
  the stack's apps and jobs, with read access to the Key Vault
- Log Analytics workspace (when `monitoring.enable_log_analytics`, on by
  default)
- Optional (`foundry.enabled`): Azure AI Foundry `AIServices` account and its
  model deployments (`resources/foundry.py`). Its network ACL allows only the
  Container Apps subnet through a `Microsoft.CognitiveServices` service
  endpoint, and the stack writes the `azure-api-*` Key Vault secrets.
- Azure Managed Redis for LiteLLM (when `redis.enabled`), behind a private
  endpoint in `private-endpoints-subnet` with a `privatelink.redis.azure.net`
  private DNS zone; public access is disabled
- Optional (`edge.enabled`): the Traefik edge app,
  `<project>-<env>-traefik-<env>`. See
  [Traefik edge in front of the stack](infrastructure-traefik.md#traefik-edge-in-front-of-the-stack).
- Optional (`keycloak.enabled`): the Keycloak app, the realm job
  `<project>-realm-<env>`, and an oauth2-proxy login app for each
  `<app>.login.enabled`. See
  [Keycloak and the logins](infrastructure-keycloak.md).
- Optional (`console.enabled`): the console's web and broker apps, its
  `console-db` and `console-init` jobs (and `console-know` with the hub), two
  identities, two Key Vaults, a storage account with the `console-run` file
  share, and the Communication Services mail resources. See
  [The console](infrastructure-console.md).
- Optional (`knowledge_hub.enabled`): the hub's app, identity, Key Vault,
  storage account and Blob container. See
  [The knowledge hub](infrastructure-knowledge-hub.md).
- Optional (`backup_job.enabled`): the scheduled backup job
  `<project>-backup-<env>`. See `src/llmoxie/infrastructure_backup/README.md`.
- Optional (`monitoring.alerts.enabled_alerts` not empty): an email action
  group, the enabled alert rules, and a monthly budget for `cloud_budget`. See
  "Monitoring and the LiteLLM loggers".

The images built in this repo (LiteLLM, MLflow, backup, Keycloak, console) come
from GHCR. See [repository-map.md](repository-map.md#deployment) for how they're
built. Traefik and keycloak-config-cli default to Docker Hub images and
oauth2-proxy to Quay. The okf-hub image is built in `uw-ssec/okf-hub`, not here.

## Monitoring and the LiteLLM loggers

- **Monitoring** (`resources/monitoring.py`, called last in `main.py`). Nothing
  is created while `monitoring.alerts.enabled_alerts` is empty. Otherwise it
  creates the email action group `alerts-action-group`, one or more rules per
  enabled alert, and for `cloud_budget` a monthly budget on the resource group.
  `backup_job_failures` and `llm_spend` query Log Analytics, so they need
  `monitoring.enable_log_analytics`. Thresholds and defaults are in
  `docs/azure-deployment.md` ("Alerting").
- **Spend logger** (`resources/spend_logger.py`). A LiteLLM callback that prints
  one `LLMOXIE_SPEND {json}` line to stdout per successful request. Container
  Apps forwards it to `ContainerAppConsoleLogs_CL`, where the `llm_spend` alert
  reads it. It writes no prompts, responses or raw keys.
- **ADL logger** (`resources/adl_logger.py`). A LiteLLM callback that stores
  every successful request and response, **prompts included**, as one JSON blob
  per request under `logs/<yyyy>/<mm>/<dd>/` in the `litellm-logs` container of
  the stack's storage account (`ADLS_CONTAINER` overrides the name). It creates
  the container at startup if it is missing, blanks credential fields first, and
  raises an error when it loads without `AZURE_STORAGE_CONNECTION_STRING`,
  unless `LLMOXIE_LOG_BUCKET` is set: then it writes the same records to that S3
  bucket instead, as the Helm chart does on an S3 object store.
- **Wiring.** `main.py` mounts both modules next to the LiteLLM config file in
  `/app/config` (`extra_modules`), and `docker/config.yaml` lists both under
  `litellm_settings.callbacks`. A LiteLLM config that leaves them out gets
  neither.

## Redis for LiteLLM

LiteLLM keeps rate limits, budgets and router state per replica unless the
replicas share a Redis. The program therefore requires Redis whenever
`litellm.max_replicas > 1`: `redis.enabled` defaults to true then, and setting
it to false is a config error. With one replica Redis is off by default.

- The resource is Azure Managed Redis (`azure_native.redisenterprise`), not
  Azure Cache for Redis, which Microsoft is retiring.
- `redis.clustering_policy` defaults to `EnterpriseCluster`, so LiteLLM sees one
  endpoint on port 10000 (TLS). It can't be changed without recreating the
  database, which drops its data. `OSSCluster` is rejected because it needs a
  cluster-aware client.
- `docker/config.yaml` stays Redis-free. At deploy time, when Redis is enabled,
  the program adds `router_settings.redis_*` and
  `litellm_settings.force_redis_hash_tag_grouping: true` to the mounted copy.
  The flag keeps LiteLLM's rate-limit Lua scripts within one hash slot; without
  it they fail with CROSSSLOT and LiteLLM falls back to per-replica counters.
- `redis-host`, `redis-port` and `redis-password` live in Key Vault and reach
  LiteLLM as secret refs; `REDIS_SSL=true` is a plain env var.
- `redis.high_availability`, when omitted, is true in prod and false elsewhere,
  so an existing prod config without a `redis` section gets two nodes.
- LiteLLM depends on the private DNS zone group, so a new revision doesn't start
  before the Redis host name resolves privately in the VNet.
- Turning on Redis for an existing stack is additive, but it changes the LiteLLM
  revision, so `deploy --expect-no-changes` will report changes once.

**Rotating the Redis key:** regenerate the primary key
(`az redisenterprise database regenerate-key --cluster-name <cluster> --resource-group <rg> --key-type Primary`),
then run `llmoxie infra deploy`. The deploy reads the new key and updates the
`redis-password` secret. LiteLLM picks it up in its next revision: deploys
create one by default, but if `litellm.refresh_trigger` is pinned, restart the
active revision (`az containerapp revision restart`). Until then LiteLLM can't
reach Redis, so rotate in a quiet window.
