# LLMoxie PostgreSQL Backup

Secondary backup safety net for the Azure PostgreSQL Flexible Server. It runs
independently of the Azure-native point-in-time backups so that an accidental
database deletion (which would also delete those backups) does not result in
data loss.

## How it works

```
┌─────────────────────────────────────────────────┐
│  Main stack  (rg-{project}-{location})          │
│                                                 │
│  Container Apps Environment (VNet-integrated)   │
│    └── Container Apps Job  ──scheduled daily──► │──┐
│         pg_dump (streams, no disk write)        │  │
└─────────────────────────────────────────────────┘  │
                                                     │ az:// connection string
┌─────────────────────────────────────────────────┐  │
│  Backup storage stack  (azure.resource_group)   │  │
│                                                 │◄─┘
│  Storage Account (Standard LRS)                 │
│    └── pg-backups/                              │
│         └── llmaven/                            │
│              └── {db}/{YYYY-MM-DDTHH-MM-SSZ}.dump│
└─────────────────────────────────────────────────┘
```

The Container Apps Job runs inside the same VNet as the database, so PostgreSQL
does not need a public endpoint. `pg_dump` stdout is streamed directly to Azure
Blob Storage via [fsspec](https://filesystem-spec.readthedocs.io/) — no bytes
are written to local disk.

### Two Pulumi stacks, intentionally separated

| Stack              | Config file                  | What it owns                            |
| ------------------ | ---------------------------- | --------------------------------------- |
| **Main**           | `llmoxie-config.yaml`        | Container Apps Job, everything else     |
| **Backup storage** | `llmoxie-backup-config.yaml` | Storage account, `pg-backups` container |

The backup storage stack creates its own resource group and provisions the
storage account and container within it. Keeping everything in a separate stack
means destroying the main stack (e.g. tearing down a dev environment) does not
touch the backup data.

### Authentication

Storage access uses the storage account key embedded in a connection string. No
role assignments are required anywhere. The main stack stores the connection
string in its Key Vault as `backup-storage-connection-string`, and the job reads
it through its managed identity. It never appears in config files, and Pulumi
masks it in diffs and encrypts it in state.

---

## Configuration

Backup job settings live in the main config (`llmoxie-config.yaml`) under
`backup_job`:

```yaml
backup_job:
  enabled: true
  image: ghcr.io/uw-ssec/llmoxie-backup:latest
  schedule: "0 10 * * *" # daily at 10:00 UTC
  destination: "az://pg-backups/llmaven/"
  keep_last_n: 7 # retain the 7 most recent dumps, delete older ones
  cpu: 0.25
  memory: 0.5Gi
  replica_timeout: 1800 # abort if the job runs longer than 30 minutes
  connection_string_env: LLMOXIE_SECRETS_BACKUP_STORAGE_CONNECTION_STRING
  database: llmaven # one database per job; must be in database.databases
```

All fields have defaults; set `enabled: true` to activate. `database` defaults
to `llmaven`, not to `litellm_db` or `mlflow_db`, which hold the LiteLLM and
MLflow data, and one job backs up one database. Set it to the database you need.

With `backup_job_failures` in `monitoring.alerts.enabled_alerts`, the main stack
also emails the alert receivers when a backup run times out or uses up its
retries. See the Alerting section of
[Azure deployment](https://llmoxie.readthedocs.io/en/latest/azure-deployment/).

---

## Operator runbook

### First-time setup

**Step 1 — Deploy the backup storage stack**

```bash
llmoxie backup-infra deploy --config llmoxie-backup-config.yaml
```

This provisions the storage account and `pg-backups` container in the isolated
backup stack, in the resource group it creates from `azure.resource_group` in
the config. On completion, the stack prints its outputs including
`backup_storage_connection_string` (shown as `(secret)`).

**Step 2 — Retrieve the connection string**

```bash
# Using the llmoxie CLI (requires the stack to be deployed):
llmoxie backup-infra output \
  --config llmoxie-backup-config.yaml \
  --secret backup_storage_connection_string

# Or read the account key with the Azure CLI, then build the connection string
# from it in the format shown in step 3:
az storage account keys list \
  --resource-group <backup-resource-group> \
  --account-name <storage-account-name> \
  --query '[0].value' -o tsv
```

**Step 3 — Set the connection string in your environment**

```bash
export LLMOXIE_SECRETS_BACKUP_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=https;AccountName=...;AccountKey=...;EndpointSuffix=core.windows.net"
```

**Step 4 — Enable the backup job in the main config**

Add or update `backup_job` in `llmoxie-config.yaml`:

```yaml
backup_job:
  enabled: true
```

**Step 5 — Deploy the main stack**

```bash
llmoxie infra deploy --config llmoxie-config.yaml
```

The job is created in the existing Container Apps Environment and will run on
its first scheduled trigger.

---

### Day-to-day

The job runs automatically on the configured schedule (`0 10 * * *` by default).
No operator action is required.

Monitor job history in the Azure Portal:

> Container Apps → Jobs → `llmaven-backup-{env}` → Execution history

Or via the Azure CLI:

```bash
az containerapp job execution list \
  --name llmaven-backup-dev \
  --resource-group <main-resource-group> \
  --output table
```

---

### Trigger a manual backup

```bash
az containerapp job start \
  --name llmaven-backup-dev \
  --resource-group <main-resource-group>
```

---

### Verify a backup landed

```bash
az storage blob list \
  --account-name <backup-storage-account> \
  --container-name pg-backups \
  --prefix llmaven/ \
  --output table \
  --account-key <key>
```

---

### Restore from a backup

**Step 1 — Download the dump file**

```bash
az storage blob download \
  --account-name <backup-storage-account> \
  --container-name pg-backups \
  --name "llmaven/<database>/<timestamp>.dump" \
  --file restore.dump \
  --account-key <key>
```

**Step 2 — Inspect the dump (optional)**

```bash
pg_restore --list restore.dump | head -30
```

**Step 3 — Restore to the target database**

```bash
pg_restore \
  --host <server-fqdn> \
  --username <admin-login> \
  --dbname llmaven \
  --no-owner \
  --no-privileges \
  --verbose \
  restore.dump
```

`pg_restore` will prompt for the password unless `PGPASSWORD` is set.

---

### Rotate the storage account key

The account has two keys, so hand over to the one the job isn't using. This
keeps backups running if the deploy fails, because the current key stays valid
until the last step:

1. Build a connection string from the other key, regenerating that key first if
   it may also be exposed.
2. Export it in the variable named by `backup_job.connection_string_env`.
3. Re-deploy the main stack, which updates the Key Vault secret:

   ```bash
   llmoxie infra deploy --config llmoxie-config.yaml
   ```

4. Start the job and confirm a new dump appears. Container Apps can take up to
   30 minutes to pick up a new Key Vault secret version, so wait for that first.
5. Regenerate the old key.

**Upgrading from an inline secret:** earlier versions stored the connection
string in the job's configuration without marking it secret, so it sits in plain
text in the Pulumi state. The first deploy after upgrading can still show that
old value in its diff, and fixing the code does not remove it from older state
checkpoints or saved logs. Use the handover above for that deploy, keep its
output private, and treat the old key as exposed until step 5 is done.

---

## Local testing

See [`scripts/testing.md`](../../../scripts/testing.md) for instructions on
running the backup script locally against Azurite (Azure Blob emulator) and the
docker-compose PostgreSQL instance.
