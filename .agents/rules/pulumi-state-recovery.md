# Recovering Lost Pulumi State

**Load when:** reviewing or planning recovery after losing Pulumi state.

Recovery imports, deployments, and password updates change live resources or
state and require explicit human approval under
[infrastructure.md](infrastructure.md).

If the Pulumi state file is empty (e.g. after a failed deploy created a fresh
stack, or the blob was accidentally reset), all resources will show as `+create`
in the preview even though they exist in Azure. Fix this by importing each
resource before deploying.

### Symptoms

- `llmoxie infra deploy --preview` shows 30+ resources to create
- The state blob exists at `.pulumi/stacks/llmaven/<stack-name>.json` but has 0
  resources
- Azure portal shows all resources already exist

### Verify the state is empty

```bash
az storage blob download \
  --account-name <pulumi_state_store> \
  --container-name pulumi-state \
  --name ".pulumi/stacks/llmaven/<stack-name>.json" \
  --file /tmp/state.json
python3 -c "import json; s=json.load(open('/tmp/state.json')); print(len(s['checkpoint']['latest']['resources']), 'resources')"
```

### Import resources

Set these env vars before every `pulumi import` call:

```bash
export PULUMI_BACKEND_URL="azblob://pulumi-state?storage_account=<pulumi_state_store>"
export AZURE_STORAGE_ACCOUNT="<pulumi_state_store>"
export AZURE_STORAGE_KEY=$(az storage account keys list \
  --resource-group <resource_group> \
  --account-name <pulumi_state_store> \
  --query "[0].value" -o tsv)
export PULUMI_CONFIG_PASSPHRASE=""
```

Then import each resource using its Pulumi logical name (from the code) and
Azure resource ID:

```bash
pixi run -e llmoxie pulumi import <pulumi-type> <logical-name> <azure-resource-id> \
  --stack <stack-name> --yes
```

That needs the Pulumi CLI in the pixi environment: run
`pixi run -e llmoxie install-pulumi` first. `llmoxie infra install-pulumi`
installs into `~/.pulumi/versions/<version>`, which is not on `PATH`.

When the imports are done, unset `PULUMI_BACKEND_URL`, `AZURE_STORAGE_ACCOUNT`
and `AZURE_STORAGE_KEY` before running `llmoxie infra` for another config in the
same shell. `get_stack` in `deployment/deploy.py` sets them only when they are
unset, so it would otherwise use this stack's state backend.

### Resource map for this deployment

Stack name: `{project.name}-{project.environment}` (e.g. `llmaven-iss-prod`)

Built from `src/llmoxie/infrastructure/main.py`, the modules in
`src/llmoxie/infrastructure/resources/` and
`tests/infrastructure/fixtures/program_console_off_resources.txt`. `{region}` is
the first four characters of `project.location`. A resource whose "Created when"
names a flag exists only while that flag is on.

| Pulumi type                                         | Logical name                                                                                                                          | Azure resource                                                                | Created when                                          |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | ----------------------------------------------------- |
| `azure-native:network:VirtualNetwork`               | `vnet`                                                                                                                                | `vnet-{stack}`                                                                | always                                                |
| `azure-native:network:Subnet`                       | `container-apps-subnet`                                                                                                               | `.../subnets/container-apps-subnet`                                           | always                                                |
| `azure-native:network:Subnet`                       | `postgres-subnet`                                                                                                                     | `.../subnets/postgres-subnet`                                                 | always                                                |
| `azure-native:network:Subnet`                       | `private-endpoints-subnet`                                                                                                            | `.../subnets/private-endpoints-subnet`                                        | `redis.enabled`                                       |
| `azure-native:privatedns:PrivateZone`               | `postgres-private-dns-zone-{env}`                                                                                                     | `{server}.private.postgres.database.azure.com`                                | always                                                |
| `azure-native:privatedns:VirtualNetworkLink`        | `postgres-dns-vnet-link-{env}`                                                                                                        | `{server}-vnet-link`                                                          | always                                                |
| `azure-native:keyvault:Vault`                       | `key-vault-{env}`                                                                                                                     | `kv-{project}-{env}-{region}`, cut to 24 characters                           | always                                                |
| `azure-native:keyvault:Secret`                      | `kv-secret-{name}-{env}`                                                                                                              | secret name in the main vault                                                 | always                                                |
| `azure-native:keyvault:AccessPolicy`                | `kv-access-policy-apps-identity-read`                                                                                                 | the shared identity's entry in the main vault's access policies               | always                                                |
| `azure-native:storage:StorageAccount`               | `storage-account-{env}`                                                                                                               | `{project}{env}{region}st`, hyphens dropped, cut to 24 characters             | always                                                |
| `azure-native:storage:BlobContainer`                | `blob-container-{name}-{env}`                                                                                                         | container name, one per `storage.containers` entry                            | always                                                |
| `azure-native:operationalinsights:Workspace`        | `log-analytics`                                                                                                                       | `log-{stack}`                                                                 | `monitoring.enable_log_analytics`                     |
| `azure-native:managedidentity:UserAssignedIdentity` | `managed-identity-{stack}-apps-identity`                                                                                              | `{stack}-apps-identity`                                                       | always                                                |
| `azure-native:dbforpostgresql:Server`               | `postgres-server-{env}`                                                                                                               | `{project}-postgres-{env}`                                                    | always                                                |
| `azure-native:dbforpostgresql:Database`             | `postgres-db-{db}-{env}`                                                                                                              | database name                                                                 | always                                                |
| `azure-native:app:ManagedEnvironment`               | `container-apps-env-{env}`                                                                                                            | `{project}-containerenv-{env}`                                                | always                                                |
| `azure-native:app:ContainerApp`                     | `container-app-{app}-{env}`                                                                                                           | `{app}-{env}`, where `{app}` is `{stack}-{suffix}`                            | see the suffixes below                                |
| `azure-native:app:Job`                              | `backup-job-{env}`                                                                                                                    | `{project}-backup-{env}`                                                      | `backup_job.enabled`                                  |
| `azure-native:redisenterprise:RedisEnterprise`      | `redis-{env}`                                                                                                                         | `{project}-redis-{env}`                                                       | `redis.enabled`                                       |
| `azure-native:redisenterprise:Database`             | `redis-db-{env}`                                                                                                                      | `default`                                                                     | `redis.enabled`                                       |
| `azure-native:privatedns:PrivateZone`               | `redis-private-dns-zone-{env}`                                                                                                        | `privatelink.redis.azure.net`                                                 | `redis.enabled`                                       |
| `azure-native:privatedns:VirtualNetworkLink`        | `redis-dns-vnet-link-{env}`                                                                                                           | `{project}-redis-{env}-vnet-link`                                             | `redis.enabled`                                       |
| `azure-native:network:PrivateEndpoint`              | `redis-private-endpoint-{env}`                                                                                                        | `{project}-redis-{env}-pe`                                                    | `redis.enabled`                                       |
| `azure-native:network:PrivateDnsZoneGroup`          | `redis-private-dns-zone-group-{env}`                                                                                                  | `default`, on the private endpoint                                            | `redis.enabled`                                       |
| `azure-native:cognitiveservices:Account`            | `foundry-account-{env}`                                                                                                               | `foundry.account_name`, default `{project}-foundry-{env}`                     | `foundry.enabled`                                     |
| `azure-native:cognitiveservices:Deployment`         | `foundry-deployment-{name}-{env}`                                                                                                     | deployment name                                                               | `foundry.enabled`                                     |
| `azure-native:app:Job`                              | `realm-job-{env}`                                                                                                                     | `{project}-realm-{env}`                                                       | `keycloak.enabled`                                    |
| `azure-native:managedidentity:UserAssignedIdentity` | `managed-identity-{stack}-console-web`, `managed-identity-{stack}-console-broker`                                                     | `{stack}-console-web`, `{stack}-console-broker`                               | `console.enabled`                                     |
| `azure-native:keyvault:Vault`                       | `console-web-vault-{env}`, `console-broker-vault-{env}`                                                                               | `kv-{project}-{env}-cw`, `kv-{project}-{env}-cb`, cut to 24                   | `console.enabled`                                     |
| `azure-native:keyvault:Secret`                      | `kv-secret-console-{web\|broker\|main}-{name}-{env}`                                                                                  | secret name in that vault                                                     | `console.enabled`                                     |
| `azure-native:storage:StorageAccount`               | `console-storage-{env}`                                                                                                               | `{project}{env}{region}con`, hyphens dropped                                  | `console.enabled`                                     |
| `azure-native:storage:FileShare`                    | `console-share-{env}`                                                                                                                 | `console-run`                                                                 | `console.enabled`                                     |
| `azure-native:app:ManagedEnvironmentsStorage`       | `console-run-rw-{env}`, `console-run-ro-{env}`                                                                                        | `console-run-rw`, `console-run-ro`                                            | `console.enabled`                                     |
| `azure-native:app:Job`                              | `console-db-job-{env}`, `console-init-job-{env}`, `console-know-job-{env}`                                                            | `{project}-condb-{env}`, `{project}-coninit-{env}`, `{project}-conknow-{env}` | `console.enabled` (`console-know` also needs the hub) |
| `azure-native:communication:EmailService`           | `console-email-{env}`                                                                                                                 | `{project}-{env}-mail`                                                        | `console.enabled`                                     |
| `azure-native:communication:Domain`                 | the value of `console.mail.domain`                                                                                                    | the mail domain                                                               | `console.enabled`                                     |
| `azure-native:communication:SenderUsername`         | `console-sender-{env}`                                                                                                                | `console.mail.sender`                                                         | `console.enabled`                                     |
| `azure-native:communication:CommunicationService`   | `console-acs-{env}`                                                                                                                   | `{project}-{env}-acs`                                                         | `console.enabled`                                     |
| `azure-native:managedidentity:UserAssignedIdentity` | `managed-identity-{stack}-okf-hub`                                                                                                    | `{stack}-okf-hub`                                                             | `knowledge_hub.enabled`                               |
| `azure-native:keyvault:Vault`                       | `okf-hub-vault-{env}`                                                                                                                 | `kv-{project}-{env}-kh`, cut to 24                                            | `knowledge_hub.enabled`                               |
| `azure-native:keyvault:Secret`                      | `kv-secret-okf-hub-{hub\|main}-{name}-{env}`                                                                                          | secret name in that vault                                                     | `knowledge_hub.enabled`                               |
| `azure-native:storage:StorageAccount`               | `okf-hub-storage-{env}`                                                                                                               | `{project}{env}{region}okf`, hyphens dropped                                  | `knowledge_hub.enabled`                               |
| `azure-native:storage:BlobContainer`                | `okf-hub-blob-{env}`                                                                                                                  | `okf-hub`                                                                     | `knowledge_hub.enabled`                               |
| `azure-native:monitor:ActionGroup`                  | `alerts-action-group`                                                                                                                 | named by Pulumi from the logical name                                         | any `monitoring.alerts.enabled_alerts`                |
| `azure-native:monitor:MetricAlert`                  | `alert-gateway-errors`, `alert-gateway-latency`, `alert-replica-restarts-{litellm\|mlflow\|edge}`, `alert-db-storage`, `alert-db-cpu` | named by Pulumi from the logical name                                         | that alert in `monitoring.alerts.enabled_alerts`      |
| `azure-native:monitor:ScheduledQueryRule`           | `alert-backup-job-failures`, `alert-llm-spend-hourly`, `alert-llm-spend-daily`                                                        | named by Pulumi from the logical name                                         | that alert in `monitoring.alerts.enabled_alerts`      |
| `azure-native:consumption:Budget`                   | `budget-monthly`                                                                                                                      | `{project}-{env}-monthly`                                                     | `cloud_budget` in `monitoring.alerts.enabled_alerts`  |

Container app suffixes: `mlflow` (`mlflow.enabled`), `litellm`
(`litellm.enabled`), `traefik` (`edge.enabled`), `keycloak`
(`keycloak.enabled`), `ml-auth` and `llm-auth` (`mlflow.login.enabled` and
`litellm.login.enabled`), `con-web` and `con-broker` (`console.enabled`) and
`okf-hub` (`knowledge_hub.enabled`).

The program also holds `random` provider resources: the generated passwords
(`postgres-admin-password-{env}`, the Keycloak ones as `{secret}-{env}`, the
console's and the hub's as `console-{name}-{env}`) and the access policy's
`kv-access-policy-suffix-apps-identity-read`. They are not Azure resources, so
this map gives no Azure ID for them. Recreated, they generate new values; see
"Preserve database credentials before deploying" below.

### Import tolerances

The code ignores these imported properties because the program does not
currently configure them:

- **PostgreSQL Server** (`database.py`): `authConfig`, `availabilityZone`,
  `dataEncryption`, `maintenanceWindow`, `replica`, `replicationRole`
- **ManagedEnvironment** (`container_apps.py`): `workloadProfiles`,
  `infrastructureResourceGroup`, `peerAuthentication`,
  `openTelemetryConfiguration`, `daprAIConnectionString`,
  `daprAIInstrumentationKey`, `availabilityZones`, `peerTrafficConfiguration`,
  `publicNetworkAccess`
- **Backup Job** (`container_apps.py`): `workloadProfileName`

If the program starts configuring any of these fields, remove its ignore at the
same time. Do not ignore declared settings to silence a recovery preview:
PostgreSQL password/storage/HA/network, environment logging/network/zone
redundancy, and backup configuration/identity/template remain managed. Their
intentional changes must continue to appear in previews and updates.

### Preserve database credentials before deploying

Recover the existing `random.RandomPassword` state where available, or provide
the existing PostgreSQL admin credential through
`LLMOXIE_SECRETS_POSTGRESQL_ADMIN_PASSWORD` before the first deployment. The
SecretsManager supports this override and uses it for both the server and
database connection strings. Obtain it through an approved secret source; do not
print it or commit it to a config file.

If neither the original random-resource state nor an override exists, Pulumi
will generate a new password and may rotate the server credential during the
next deployment. Inspect the preview and explicitly plan that rotation,
connection-string updates and service reconnection before approving it. Do not
rely on deploying mismatched credentials and manually fixing PostgreSQL
afterward.
