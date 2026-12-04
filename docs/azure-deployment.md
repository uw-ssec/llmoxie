# Azure deployment

The local Docker services map directly to Azure managed equivalents, deployed
via Pulumi Automation API. The last six rows are off by default on Azure; the
config flag in brackets turns each on:

| Local Service                                                   | Azure Equivalent                                                              |
| --------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| PostgreSQL (db:5432)                                            | Azure Database for PostgreSQL Flexible Server                                 |
| Azurite (azurite:10000)                                         | Azure Blob Storage (ADLS Gen2)                                                |
| MLflow (mlflow:8080)                                            | Azure Container App (MLflow)                                                  |
| LiteLLM (litellm:4000)                                          | Azure Container App (LiteLLM)                                                 |
| Traefik (traefik:8000)                                          | Traefik edge Container App (`edge.enabled`)                                   |
| Keycloak (keycloak)                                             | Keycloak Container App and a realm-import job (`keycloak.enabled`)            |
| Login proxies (litellm-auth, mlflow-auth)                       | oauth2-proxy Container Apps (`litellm.login.enabled`, `mlflow.login.enabled`) |
| Console (console-web, console-broker, console-db, console-init) | Console Container Apps and jobs (`console.enabled`)                           |
| Mailpit (mailpit)                                               | Azure Communication Services email (`console.enabled`)                        |
| Knowledge hub (hub)                                             | okf-hub Container App with its own storage account (`knowledge_hub.enabled`)  |

## Deployment Workflow

1. **Initialize** configuration:

   ```bash
   pixi shell -e llmoxie
   llmoxie infra init --environment dev
   ```

2. **Configure** the generated `llmoxie-config.yaml`:

   ```yaml
   project:
     name: llmaven
     environment: dev
     location: eastus
   azure:
     subscription_id: "your-subscription-id"
   database:
     sku_name: B_Standard_B1ms
     databases: [llmaven, mlflow_db, litellm_db]
   ```

   The `llmaven` values are the generated defaults, kept from the project's
   earlier name on purpose. `project.name` isn't a display label: it is part of
   the Azure resource names, such as the resource group
   (`rg-<name>-<location>`), the PostgreSQL server, the storage account, the Key
   Vaults and the container apps. The `llmaven` database name stays for the same
   reason: it holds the existing data. A new deployment can choose any name.
   Once deployed, keep it: Azure can't rename a resource group or PostgreSQL
   server, so changing `project.name` makes the next `infra deploy` create new
   resources and leaves the old ones, with their data, behind.

3. **Set secrets** via environment variables. The generated config needs these
   six; the stack creates the other secrets it references:

   ```bash
   export LLMOXIE_SECRETS_LITELLM_MASTER_KEY="$(openssl rand -base64 32)"
   export LLMOXIE_SECRETS_AZURE_API_BASE="https://<resource>.openai.azure.com/"
   export LLMOXIE_SECRETS_AZURE_API_KEY="<Azure OpenAI key>"
   export LLMOXIE_SECRETS_AZURE_API_VERSION="<API version>"
   export LLMOXIE_SECRETS_ANTHROPIC_API_KEY="<Anthropic key>"
   export LLMOXIE_SECRETS_MLFLOW_EXPERIMENT_NAME="Default"
   ```

   With `foundry.enabled: true`, leave out the three `AZURE_API_*` variables:
   the stack writes those secrets itself, and validate and deploy fail if they
   are set. You can also put the variables in a `.env` file and pass it to
   `validate` and `deploy` with `--env-file`.

4. **Validate** configuration (runs 6 checks: syntax, security, Azure and Pulumi
   CLI prereqs, secrets, cost estimate, production readiness):

   ```bash
   llmoxie infra validate --strict
   ```

5. **Deploy** (or preview first):

   ```bash
   llmoxie infra deploy --preview   # Dry run (may create the resource group and state storage)
   llmoxie infra deploy --yes       # Actual deployment
   ```

## Azure Resources Created

```
Resource Group
├── Virtual Network
│   ├── Container Apps Subnet
│   └── PostgreSQL Subnet
├── Key Vault (secrets + auto-generated credentials)
├── Managed identity shared by the apps and jobs (read access to the Key Vault)
├── PostgreSQL Flexible Server (llmaven, mlflow_db, litellm_db)
├── Storage Account (ADLS Gen2: mlflow, llmaven containers; litellm-logs, below)
├── Log Analytics Workspace (monitoring.enable_log_analytics, on by default)
├── Azure Managed Redis + private endpoint (redis.enabled; on by default when litellm.max_replicas > 1)
├── Action group + alert rules + budget (only for alerts in monitoring.alerts.enabled_alerts)
├── Azure AI Foundry account + model deployments (only with foundry.enabled)
└── Container Apps Environment
    ├── MLflow Container App (managed identity → Key Vault)
    ├── LiteLLM Container App (managed identity → Key Vault)
    ├── Backup job (only with backup_job.enabled)
    ├── Traefik edge (only with edge.enabled)
    ├── Keycloak, its realm job and the login apps (only with keycloak.enabled)
    ├── Console apps and jobs, plus their vaults, storage and mail (only with console.enabled)
    └── Knowledge hub, plus its vault and storage (only with knowledge_hub.enabled)
```

The generated dev config turns Redis on, because LiteLLM's `max_replicas` is 2,
and Azure Managed Redis is billed while it exists.

LiteLLM's ADL logger writes every successful request and response, **prompts
included**, to the `litellm-logs` container in the storage account, one JSON
file per request. It creates the container when LiteLLM starts if it doesn't
exist.

### Alerting

Alerts are email-only and created only for names listed in
`monitoring.alerts.enabled_alerts`. One action group (`alerts-action-group`)
emails every address in `monitoring.alerts.email_receivers`, which is required
when any alert is enabled. An alert whose target isn't deployed (for example
`backup_job_failures` with the backup job disabled) is skipped with a warning.

| Alert                 | Watches                                                                    | Default threshold                      |
| --------------------- | -------------------------------------------------------------------------- | -------------------------------------- |
| `gateway_errors`      | LiteLLM 5xx responses                                                      | more than 10 in 15 minutes             |
| `gateway_latency`     | LiteLLM average response time                                              | above 300000 ms over 15 minutes        |
| `replica_restarts`    | Restarts of a single LiteLLM (and MLflow and the edge, if enabled) replica | more than 3 since the replica started  |
| `db_storage`          | PostgreSQL storage used                                                    | above 80%                              |
| `db_cpu`              | PostgreSQL CPU                                                             | above 85% over 30 minutes              |
| `backup_job_failures` | Failed backup job executions (Log Analytics query)                         | any failure                            |
| `llm_spend`           | Model-provider spend logged by LiteLLM (Log Analytics)                     | more than $50 per day                  |
| `cloud_budget`        | Azure cost for the resource group, actual monthly spend                    | notifies at 80% and 100% of the budget |

Thresholds are absolute values, not baselines. Override them under
`monitoring.alerts` in your config. `llmoxie infra init` writes
`cloud_budget.monthly_usd` as 200 (dev), 300 (staging) and 500 (prod), and the
schema default when it is omitted is 500; these are placeholders, so set your
own.

`replica_restarts` watches each replica separately. Azure's `RestartCount` is
the cumulative number of restarts of one replica since it was created, so the
threshold means "a single replica has restarted more than `max_count` times
since it started", not "this many restarts across the app in the window".

`backup_job_failures` fires on an execution that timed out or used up its
retries, and a run that recovers on retry doesn't count. It reads Log Analytics
hourly over a two-hour window, so an email can arrive up to an hour or so after
the failure. `cloud_budget.notify_at_percent` takes at most five distinct
values, which is Azure's limit.

`cloud_budget` is scoped to the whole resource group, with no tag filter: it
measures every resource in the group, including ones this stack didn't create.
The default resource group name is `rg-{project}-{location}` and contains no
environment, so **dev, staging and prod in the same region share one resource
group and therefore one budget** — each environment's `monthly_usd` is then
compared against the combined spend of all of them. Set a distinct
`azure.resource_group` per environment (for example `rg-llmaven-eastus-prod`) if
you want per-environment budgets.

Per-environment defaults: dev enables no alerts (`[]`); staging and prod enable
all eight. The generated `email_receivers` entry is the placeholder
`ops@example.org`; replace it before deploying. `llmoxie infra validate` warns
(and fails under `--strict`) if a receiver still uses a placeholder domain.

`monitoring.daily_data_cap_gb` is applied to the Log Analytics workspace. Once
the daily cap is reached the workspace stops ingesting, so the log-based
`backup_job_failures` and `llm_spend` alerts go blind until the cap resets at
the start of the next daily cycle. `monitoring.enable_application_insights` is
deprecated and does nothing.

The Azure budget covers Azure charges only. `llm_spend` covers model-provider
spend (for example Anthropic) recorded by LiteLLM. Both are best effort:
`llm_spend` reads console log lines that can be dropped or delayed, so it can
under-report. The Postgres spend logs are the source of truth.

`llm_spend` is set under `monitoring.alerts.llm_spend`: `max_usd_per_hour`
(default `null`) and `max_usd_per_day` (default `50`). Set at least one; both
`null` is invalid. Each threshold creates its own rule (`alert-llm-spend-hourly`
and `alert-llm-spend-daily`), evaluated hourly over a one-hour or one-day
window. The alert needs the LiteLLM app and is skipped with a warning when
LiteLLM is disabled. It reads a `LLMOXIE_SPEND` line that the LiteLLM callback
`spend_logger.proxy_handler_instance` prints for each successful request.
`llmoxie infra validate` and the deploy warn, but don't fail, when `llm_spend`
is enabled and the LiteLLM config has no `spend_logger.` callback.

Rolling out the spend logger: running gateways only pick it up on a new
revision. If you pin `litellm.refresh_trigger`, change it; if you set
`litellm.revision_suffix`, change that. Otherwise the deploy timestamp already
forces a new revision.

### Azure AI Foundry models (optional)

With `foundry.enabled: true` the stack creates an `AIServices` account and one
deployment per `foundry.deployments` entry, then writes `azure-api-base`,
`azure-api-key` and `azure-api-version` to Key Vault. Don't set the matching
`LLMOXIE_SECRETS_AZURE_API_*` variables; validate and deploy fail if you do.
Every `azure/<name>` model in the LiteLLM config must name a deployment.

The account's network ACL denies everything except the Container Apps
environment subnet (service endpoint plus one virtual network rule, no IP rules,
no trusted-service bypass). Every workload in that environment (LiteLLM, MLflow,
the backup job) can reach it; nothing outside the subnet can, including your
laptop. Quota and regional model availability are checked by Azure at deploy
time, not by `infra validate`.

With `foundry.enabled: false` (the default) nothing changes: bring your own
endpoint through the `azure-api-*` secrets.

### The console (optional)

With `console.enabled: true` the stack runs the [console](console.md) behind the
edge. It needs `edge.enabled`, `keycloak.enabled`, `litellm.enabled`,
`litellm.login.enabled` and `litellm.admin_hostname`, and the config fails to
load without them. `litellm.admin_hostname` splits LiteLLM in two: the gateway
on `litellm.hostname` serves only `litellm.public_paths` and the health paths
(plus `/mcp` and `/mcp/` with the knowledge hub on), and the admin host serves
the UI and the management API.

```yaml
console:
  enabled: true
  hostname: console.example.org # also listed in edge.custom_domains
  image: ghcr.io/uw-ssec/llmoxie-console:<tag>@sha256:<digest>
  admin_subjects: ["<Keycloak user id>"] # the console's administrators
  mail:
    domain: mail.example.org # invitations come from console@mail.example.org
    domain_verified: false
```

`console.hostname` must be one of `edge.custom_domains` and differ from the
LiteLLM, LiteLLM admin, MLflow and Keycloak hostnames, the image must be pinned
by digest, and `admin_subjects` and `mail.domain` must be set. Because the
console stores provider keys in LiteLLM's database, `llmoxie infra validate`
fails unless the LiteLLM config sets `general_settings.store_model_in_db: true`
and `LITELLM_SALT_KEY` is set. The check accepts it in `litellm.env_vars` or
`litellm.key_vault_secret_refs`; it is a secret, so use the Key Vault reference
(for example `LITELLM_SALT_KEY: litellm-salt-key`, with the value in
`LLMOXIE_SECRETS_LITELLM_SALT_KEY`). Never change the salt key once set; if
LiteLLM already stores credentials, use the current master key's value. For the
console's mail, validate also checks that the subscription has the
`Microsoft.Communication` resource provider registered; a missing registration
is a warning, which fails validation only with `--strict`. The stack creates the
console's other secrets itself.

The deploy creates two Container Apps with internal ingress, the web app
(`<project>-<env>-con-web-<env>`) and the broker (`...-con-broker-<env>`); the
edge routes `console.hostname` to the web app. Each app has its own managed
identity and its own Key Vault (`kv-<project>-<env>-cw` and `-cb`). It also
creates a `console_db` database, which is kept if the console is turned off; a
small storage account whose file share hands the broker its LiteLLM key; and an
Azure Communication Services email service, domain and Communication Service
(`<project>-<env>-acs`). After the Pulumi update, the deploy runs the Keycloak
realm job, then two console jobs, waiting for each: `<project>-condb-<env>`
makes the database roles and schema, and `<project>-coninit-<env>` makes the
broker's LiteLLM key. With `knowledge_hub.enabled` a third,
`<project>-conknow-<env>`, follows. If the realm job fails, the deploy stops
with `Infrastructure deployed, but the Keycloak realm was not applied`; if a
console job fails, with `Infrastructure deployed, but ... did not finish`. When
the job ran and failed or timed out, the message includes the `az` commands to
read its logs. Every deploy runs the jobs again, so fix the cause and deploy
again.

Mail needs one more round. Azure links the domain to the Communication Service
only once its DNS records are verified, so the first deploy creates the domain
without linking it and exports the records as
`console_mail_verification_records`. Add them at your DNS host, verify the
domain in Azure, then set `console.mail.domain_verified: true` and deploy again.
Until then invitations fail with `mail_failed`.

To check it worked, open the `console_url` output and sign in as one of the
`admin_subjects`. The realm has no self sign-up, so invitees need Keycloak
accounts before they can accept; create them first, from an IP in
`keycloak.admin_allowed_ips`, with
`llmoxie infra keycloak-users --csv people.csv --out passwords.csv`.
