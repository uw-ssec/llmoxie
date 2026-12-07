# Testing the PostgreSQL backup script by hand

Runs `scripts/backup_postgres.py` against the docker-compose stack
(`docker/docker-compose.yml`), backing up the `litellm_db` database to Azurite
(Azure Blob emulator).

Once the prerequisites are in place and `db` and `azurite` are up (step 1),
`scripts/backup_postgres_dev.sh` is a shortcut: it does steps 2, 3 and 5 and
downloads the newest dump to the current directory. It reads the database
credentials from `docker/.env` and writes to `az://pg-backups/litellm_db/`,
without the `llmaven/` prefix used below.

## Prerequisites

### PostgreSQL client tools, version 16 or newer

The stack runs PostgreSQL 16, and `pg_dump` refuses to dump a server with a
newer major version than its own, so the client must be version 16 or newer. The
script also runs `psql`, to read the server's version. Where Debian's
`/usr/lib/postgresql/` exists, it runs the client of exactly the server's major
version from there, so install `postgresql-client-16`.

**macOS:**

```bash
brew install libpq
# libpq is keg-only — add it to PATH for this session (or add to your shell profile)
export PATH="/opt/homebrew/opt/libpq/bin:$PATH"   # Apple Silicon
```

**Linux (Debian/Ubuntu):** the distribution's own `postgresql-client` is older
than 16 on Debian 12 and Ubuntu 22.04, so install it from the PostgreSQL apt
repository:

```bash
sudo apt-get install -y postgresql-common
sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
sudo apt-get install -y postgresql-client-16
```

Check the version with `pg_dump --version`.

### Azure CLI

Steps 3, 6 and 8 use `az storage`. Install the Azure CLI with
`brew install azure-cli` on macOS, or see
[Install the Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli)
for Linux. No `az login` is needed: every command passes Azurite's connection
string.

### Python dependencies

Activate the pixi backup environment (installs fsspec, adlfs, pyyaml):

```bash
pixi run -e backup python --version  # triggers environment solve on first run
```

### `docker/.env`

Compose reads `docker/.env`. If you don't have one yet, create it from the
example. Compose checks the whole file, so `OKF_HUB_MASTER_KEY_HEX` must be set
even though this walkthrough doesn't start the knowledge hub. From the
repository root:

```bash
cp docker/.env.example docker/.env
echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> docker/.env
```

The [local stack guide](https://llmoxie.readthedocs.io/en/latest/local-stack/)
covers the rest of the file.

## Azure Blob (Azurite)

### 1. Start required services

```bash
cd docker
docker compose up -d db azurite
docker compose ps db azurite  # wait for both to be healthy
```

`litellm_db` is created when the database volume is first initialized. It holds
LiteLLM's keys, teams and spend logs once LiteLLM has run against it. On a fresh
volume it is empty, which is still enough to test the backup.

### 2. Set environment variables

Pull DB credentials from `docker/.env`:

```bash
export DATABASE_URL="postgresql://<POSTGRES_USER>:<POSTGRES_PASSWORD>@localhost:<POSTGRES_PORT>/litellm_db"

# Azurite fixed dev credentials — public, safe to use as-is
export AZURE_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
```

### 3. Create the blob container

```bash
az storage container create \
  --name pg-backups \
  --connection-string "$AZURE_STORAGE_CONNECTION_STRING"
```

### 4. Create the config file

`pixi run -e backup backup` reads `llmoxie-backup-config.yaml` in the repository
root. The file is gitignored and the repository has no copy of it, so create it
there:

```yaml
pg_backup:
  destination: "az://pg-backups/llmaven/"
  keep_last_n: 7
```

`destination` matches the container created above. `keep_last_n` is optional and
defaults to 7. The script reads the database URL from the environment variable
named by `database_url_env`, which defaults to `DATABASE_URL`.

Without a config file, the script reads its settings from environment variables
instead: `DATABASE_URL`, `BACKUP_DESTINATION` and, optionally,
`BACKUP_KEEP_LAST_N`. Run it then as
`pixi run -e backup python scripts/backup_postgres.py`.

### 5. Run the backup

From the repository root (`cd ..` if you are still in `docker/`):

```bash
pixi run -e backup backup
# or directly:
pixi run -e backup python scripts/backup_postgres.py --config llmoxie-backup-config.yaml
```

Expected output:

```
Backing up 'litellm_db' (PostgreSQL 16, pg_dump) → az://pg-backups/llmaven/litellm_db/2026-05-08T02-00-00Z.dump
Upload complete.
Done. Retained 1 backup(s) under az://pg-backups/llmaven/litellm_db/
```

### 6. Verify the backup landed

```bash
az storage blob list \
  --container-name pg-backups \
  --prefix llmaven/ \
  --connection-string "$AZURE_STORAGE_CONNECTION_STRING" \
  --output table
```

### 7. Test retention

Set `keep_last_n: 2` in the config and run the backup until more than two dumps
exist. From then on each run prints a `Deleted old backup:` line, and only 2
files remain in Azurite.

### 8. Verify the dump is valid

```bash
BLOB_NAME=$(az storage blob list \
  --container-name pg-backups \
  --prefix llmaven/litellm_db/ \
  --connection-string "$AZURE_STORAGE_CONNECTION_STRING" \
  --query '[-1].name' -o tsv)

az storage blob download \
  --container-name pg-backups \
  --name "$BLOB_NAME" \
  --file /tmp/test.dump \
  --connection-string "$AZURE_STORAGE_CONNECTION_STRING"

pg_restore --list /tmp/test.dump | head -20
```

`scripts/dbexport.sh` turns a dump into a JSONL file of LiteLLM's spend logs. It
looks by default for dumps under `llmaven/litellm_db/` in `pg-backups`, where
this walkthrough writes them; for a dump from `backup_postgres_dev.sh`, pass the
file with `--dump`.
