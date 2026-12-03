# LLMoxie Docker Infrastructure

LLMoxie provides a complete containerized infrastructure for AI-powered
scientific discovery, featuring LLM proxy services, experiment tracking,
observability, and storage solutions.

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Prerequisites](#prerequisites)
4. [Quick Start](#quick-start)
5. [Services](#services)
6. [The Console Stack](#the-console-stack)
7. [Configuration](#configuration)
8. [Usage](#usage)
9. [Docker Compose Infrastructure](#docker-compose-infrastructure)
10. [Pixi Integration](#pixi-integration)
11. [Monitoring and Logging](#monitoring-and-logging)
12. [Troubleshooting](#troubleshooting)
13. [Advanced Topics](#advanced-topics)
14. [Resources](#resources)

## Overview

This Docker Compose setup is a local development stack for LLMoxie. Every secret
in it is a development value. `docker-compose.yml` defines 16 services:

- **LiteLLM Proxy** (`litellm`): Unified interface for 100+ LLMs with load
  balancing, fallbacks, and cost tracking
- **MLflow** (`mlflow`): Traces of LiteLLM requests, experiment tracking and
  model registry
- **PostgreSQL** (`db`): The databases of LiteLLM, MLflow, the console and the
  knowledge hub
- **Azurite** (`azurite`): Local Azure Blob Storage emulator for MLflow
  artifacts, LiteLLM request logs and the knowledge hub's files
- **The console and what it needs**: Traefik, Keycloak, two oauth2-proxy logins,
  Mailpit, the knowledge hub, the console's three services, the one-shot setup
  jobs, and the console's test suite; see
  [The Console Stack](#the-console-stack)

All services are orchestrated using Docker Compose and can be managed either
directly with `docker-compose` commands or through convenient Pixi tasks.
`docker-compose` (which the `llmoxie` Pixi environment installs) and
`docker compose` both work.

### Directory Structure

```
docker/
├── docker-compose.yml          # Main orchestration file
├── .env.example                # Template for environment variables
├── config.yaml                 # LiteLLM proxy configuration (also the base of Azure's)
├── local_litellm_config.py     # Adds the local-only LiteLLM settings at start
├── create_service_dbs.sql      # PostgreSQL database initialization
├── ensure_blob_container.py    # Creates the MLflow blob container in Azurite
├── dockerfiles/
│   ├── litellm.dockerfile      # LiteLLM image: the uw-ssec fork plus mlflow-skinny
│   ├── mlflow.dockerfile       # Custom MLflow image with dependencies
│   ├── keycloak.dockerfile     # Built by CI for Azure; not used by compose
│   └── backup.dockerfile       # Built by CI for Azure; not used by compose
├── keycloak/
│   └── realm-litellm.json      # Keycloak realm, imported when the container is created
├── traefik/
│   └── dynamic.yml             # Traefik's routes, by hostname
└── README.md                   # This file
```

**Important**: Copy `.env.example` to `.env` and configure your credentials
before starting services.

## Architecture

```mermaid
graph TB
    Browser["Browser"]
    Apps["Applications<br/>Python SDK, cURL, LangChain"]
    Providers["LLM providers<br/>Azure OpenAI, OpenAI, Anthropic"]

    subgraph net["llmoxie-network"]
        Traefik["traefik<br/>127.0.0.1:8000<br/>routes by hostname"]

        subgraph signin["Sign-in"]
            Keycloak["keycloak<br/>realm litellm"]
            LiteLLMAuth["litellm-auth<br/>oauth2-proxy"]
            MLflowAuth["mlflow-auth<br/>oauth2-proxy"]
        end

        subgraph consoleapp["Console"]
            Web["console-web"]
            Broker["console-broker"]
        end

        LiteLLM["litellm<br/>port 4000"]
        MLflow["mlflow<br/>port 8080"]
        Hub["hub<br/>knowledge hub"]
        Mailpit["mailpit"]

        subgraph data["Data"]
            PostgreSQL["db: PostgreSQL, port 5432<br/>llmaven, litellm_db, mlflow_db,<br/>console_db, okf_hub"]
            Azurite["azurite, port 10000<br/>mlflow, litellm-logs,<br/>okf-hub, pg-backups"]
        end

        subgraph oneshot["One-shot jobs"]
            DbInit["db-init"]
            ConsoleDb["console-db"]
            ConsoleInit["console-init"]
        end

        Tests["console-tests<br/>test profile only"]
    end

    Browser --> Traefik
    Apps -->|"gateway.localhost:8000"| Traefik
    Apps -->|"localhost:4000"| LiteLLM
    Traefik --> Web
    Traefik --> Keycloak
    Traefik --> LiteLLMAuth
    Traefik --> MLflowAuth
    Traefik --> LiteLLM
    Traefik --> MLflow
    Traefik --> Mailpit
    Web --> Broker
    Broker --> LiteLLM
    Broker --> Keycloak
    Broker --> Hub
    Broker --> Mailpit
    Broker --> PostgreSQL
    Keycloak --> Mailpit
    LiteLLM -->|"route requests"| Providers
    LiteLLM -->|"traces"| MLflow
    LiteLLM -->|"MCP tools"| Hub
    LiteLLM --> PostgreSQL
    LiteLLM -->|"request logs"| Azurite
    MLflow --> PostgreSQL
    MLflow -->|"artifacts"| Azurite
    Hub --> PostgreSQL
    Hub --> Azurite
    DbInit --> PostgreSQL
    ConsoleDb --> PostgreSQL
    ConsoleInit -->|"makes the broker's admin key"| LiteLLM
    Tests --> Traefik
```

### Data Flow

1. **LLM Requests**: Applications send chat completion requests to LiteLLM
   through Traefik at `http://gateway.localhost:8000`, which passes only
   LiteLLM's AI paths and `/mcp`, or directly to port 4000, using the
   OpenAI-compatible API
2. **Request Routing**: LiteLLM routes requests to configured LLM providers
   (Azure OpenAI, OpenAI, Anthropic, etc.)
3. **Automatic Logging**: LiteLLM sends a trace of each request to MLflow, and
   writes each successful request as a JSON file, with credentials removed, to
   the Azurite `litellm-logs` blob container
4. **Artifact Storage**: MLflow stores model artifacts, plots, and experiment
   data in the Azurite `mlflow` blob container (real Azure Blob Storage in
   production)
5. **Metadata Storage**: Configuration, metrics, and run metadata are stored in
   PostgreSQL databases (mlflow_db, litellm_db)
6. **Console and sign-in**: Browsers reach the console, Keycloak, LiteLLM's UI,
   MLflow and Mailpit through Traefik on `127.0.0.1:8000`; see
   [The Console Stack](#the-console-stack)

## Prerequisites

### Required Software

- **Docker**: Version 20.10 or higher
- **Docker Compose**: Version 2.0 or higher
- **amd64 emulation on Apple Silicon**: the knowledge hub image and the LiteLLM
  fork that the LiteLLM image builds on are published for `linux/amd64` only, so
  on an arm64 Mac Docker has to run them under amd64 emulation

### Optional Software

- **Pixi**: For convenient task management (recommended)
  - Install from [pixi.sh](https://pixi.sh)
  - Provides simplified commands for managing the stack

### System Requirements

- **Minimum**: 4GB RAM, 10GB disk space
- **Recommended**: 8GB RAM, 20GB disk space
- **Ports**: Ensure the following ports are available:
  - 4000: LiteLLM Proxy
  - 5432: PostgreSQL
  - 8080: MLflow
  - 10000: Azurite Blob service
  - 8000: Traefik, on 127.0.0.1 only (the console, Keycloak, the LiteLLM UI,
    MLflow's login and Mailpit; see [The Console Stack](#the-console-stack))

## Quick Start

### 1. Environment Setup

Copy the example environment file and configure your credentials:

```bash
# Navigate to the docker directory
cd docker
cp .env.example .env
```

Add LiteLLM's master key and the knowledge hub's key, which the stack does not
start without. Run this once, in `docker/`:

```bash
echo "LITELLM_MASTER_KEY=sk-$(openssl rand -hex 32)" >> .env
echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> .env
```

Keep both values once the stack has run: see
[LiteLLM Configuration](#litellm-configuration) and
[Knowledge Hub](#knowledge-hub) for what changing them means.

Then edit `.env` for anything else you need. The stack and the console's suite
run with the placeholder Azure values; set real ones only to call the
`gpt-5-mini` model in `config.yaml`:

```bash
# Azure OpenAI credentials, needed only to call gpt-5-mini
AZURE_API_KEY=your-azure-api-key
AZURE_API_BASE=https://your-resource.openai.azure.com/
AZURE_API_VERSION=2024-12-01-preview

# Optional: Change the default database password
POSTGRES_PASSWORD=your-secure-password
```

### 2. Start Services

Choose one of the following methods:

#### Option A: Using Pixi (Recommended)

```bash
# From the project root directory
pixi run -e llmoxie up
```

#### Option B: Using Docker Compose Directly

```bash
# From the docker directory
docker-compose up -d
```

**Note**: The first time you run this command, Docker builds the LiteLLM, MLflow
and console images (`llmoxie-litellm:dev`, `llmoxie-mlflow:dev`,
`llmoxie-console:dev`) and pulls Postgres, Azurite, Keycloak, Traefik,
oauth2-proxy, Mailpit and the knowledge hub. This may take a few minutes.
Subsequent starts will be much faster. Neither command passes `--build`, so
after changes to the console or to a Dockerfile, rebuild with
`docker-compose up -d --build` from `docker/`.

### 3. Verify Services

Check that all services are running:

```bash
# Using Pixi
pixi run -e llmoxie status

# Using Docker Compose
docker-compose ps
```

Expected output should show the long-running services as "healthy" or "running".
`db-init`, `console-db` and `console-init` are one-shot jobs: they run once per
start and exit with code 0, so `docker-compose ps` does not list them.
`docker-compose ps -a` shows them as "Exited (0)".

### 4. Access Services

Once all services are healthy:

- **Console**: http://console.localhost:8000 (sign in as `alice` / `alice123`)
- **LiteLLM UI**: http://litellm.localhost:8000/ui, through a Keycloak sign-in
  (`alice`); the UI no longer takes the master key
- **MLflow UI**: http://analysis.localhost:8000, through a Keycloak sign-in
  (`alice`)
- **LiteLLM API Documentation**: http://localhost:4000/docs (direct port)
- **MLflow UI, direct port**: http://localhost:8080
- **Azurite Blob endpoint**: http://127.0.0.1:10000/devstoreaccount1 (no web UI;
  see [Managing Storage with Azurite](#managing-storage-with-azurite))

The direct ports 4000 and 8080 skip the Keycloak sign-ins and the gateway's path
filter: port 4000 serves LiteLLM's full API (callers still need a LiteLLM key),
and port 8080 serves MLflow with no sign-in at all.

## Services

### LiteLLM Proxy

**Purpose**: Unified API gateway for multiple LLM providers

**Image**: Custom build from `dockerfiles/litellm.dockerfile`

- Base image: `ghcr.io/uw-ssec/llmoxie-litellm-fork`, pinned by digest. It is
  the uw-ssec fork of LiteLLM: upstream v1.108.6 with the 5-user cap on Admin UI
  single sign-on removed, so more than five people can sign in to the UI through
  Keycloak. It is built for amd64 only, and the build fails if the base image is
  not the fork.
- Pre-installed packages: `mlflow-skinny==3.6.0`

**Ports**:

- `4000:4000`: LiteLLM Proxy API - hardcoded mapping

**Features**:

- OpenAI-compatible API interface
- Support for 100+ LLM providers
- Request traces to MLflow
- Cost tracking and usage monitoring
- Load balancing and fallback support
- API key management with master key authentication

**Configuration**: `config.yaml` in the docker directory

- Bind-mounted at `/app/config.yaml`, not copied into the image, so a config
  change needs a restart (`docker-compose restart litellm`), not a rebuild
- Also mounted: `adl_logger.py` and `spend_logger.py` from
  `src/llmoxie/infrastructure/resources/` (at `/app/`), and
  `local_litellm_config.py` (read-only, at `/opt/llmoxie/`)

**Container Name**: `llmoxie_litellm`

**Network**: `llmoxie-network`

**Dependencies**: Waits for PostgreSQL (healthy), MLflow (healthy), and Azurite
(healthy)

**Startup Command**: The compose file overrides the entrypoint. It first runs
`local_litellm_config.py`, which writes `config.yaml` plus the local-only
settings (the `fake-gpt` mock model and Keycloak-only login to the UI) to
`/app/local-config.yaml`, then starts LiteLLM with:

- `--config /app/local-config.yaml`

**Restart Policy**: Not explicitly set (defaults to `no` - doesn't restart
automatically)

**Health Check**:

- Interval: 30s
- Timeout: 10s
- Retries: 3
- Start period: 40s (grace period before first check)
- Uses Python urllib to check the `/health/liveliness` endpoint (the image has
  no `wget` or `curl`)

**Key Environment Variables**:

- `LITELLM_MASTER_KEY`: Master authentication key
- `DATABASE_URL`: PostgreSQL connection string for LiteLLM data
- `MLFLOW_TRACKING_URI`: MLflow server endpoint for logging
- `AZURE_STORAGE_CONNECTION_STRING`: Azurite connection for request logs
- `ADLS_CONTAINER`: Blob container for request logs (default: `litellm-logs`)
- Set in `docker-compose.yml` for the Keycloak sign-in to LiteLLM's UI:
  `PROXY_BASE_URL` (`http://litellm.localhost:8000`), the `GENERIC_*` OIDC
  settings (client `litellm`; realm role `litellm-admin` maps to `proxy_admin`)
  and `AUTO_REDIRECT_UI_LOGIN_TO_SSO`

### MLflow

**Purpose**: Experiment tracking, model registry, and ML lifecycle management

**Image**: Custom build from `dockerfiles/mlflow.dockerfile`

- Base image: `ghcr.io/mlflow/mlflow:v3.6.0`
- Pre-installed packages: `psycopg2-binary==2.9.11`,
  `azure-storage-blob==12.31.0`

**Ports**:

- `${MLFLOW_PORT}:${MLFLOW_PORT}`: MLflow UI/API (default: 8080:8080) - uses
  environment variable

**Features**:

- Experiment tracking and comparison
- Model versioning and registry
- Artifact storage in Azure Blob Storage (Azurite locally)
- Metrics visualization
- Model deployment capabilities
- CORS enabled for cross-origin requests
- Allows connections from all hosts

**Database**: Uses `mlflow_db` in PostgreSQL for backend storage

**Artifact Storage**: Uses the Azurite blob container `mlflow` for artifacts

**Container Name**: `llmoxie_mlflow`

**Network**: `llmoxie-network`

**Dependencies**: Waits for PostgreSQL (healthy) and Azurite (healthy)

**Startup Command**: The compose file overrides the entrypoint to run
`ensure_blob_container.py` (mounted read-only at `/opt/llmoxie/`), which creates
the `mlflow` blob container if it is missing, then `exec mlflow server` with:

- `--allowed-hosts '*'`: Accepts connections from any hostname
- `--cors-allowed-origins '*'`: Enables CORS for all origins

**Restart Policy**: `always` - automatically restarts if the container stops

**Health Check**:

- Interval: 10s
- Timeout: 5s
- Retries: 30
- Uses Python urllib to check `/health` endpoint

**Key Environment Variables**:

- `MLFLOW_BACKEND_STORE_URI`: PostgreSQL connection for metadata
- `MLFLOW_DEFAULT_ARTIFACT_ROOT`: Blob path for artifacts
  (`wasbs://mlflow@devstoreaccount1.blob.core.windows.net/`)
- `AZURE_STORAGE_CONNECTION_STRING`: Azurite connection string; supplies the
  real blob endpoint (`http://azurite:10000/devstoreaccount1`)

### PostgreSQL

**Purpose**: Relational database for service metadata and configurations

**Image**: `postgres:16`

**Ports**:

- `${POSTGRES_PORT}:5432`: PostgreSQL database (default: 5432:5432) - uses
  environment variable

**Volume Mounts**:

- `postgres_data:/var/lib/postgresql/data`: PostgreSQL data directory
- `./create_service_dbs.sql:/docker-entrypoint-initdb.d/create_service_dbs.sql`:
  Database initialization script

**Databases Created**:

- `llmaven`: Main database (default)
- `mlflow_db`: MLflow backend storage
- `litellm_db`: LiteLLM proxy storage
- `console_db`: The console's database
- `okf_hub`: The knowledge hub's database

**Initialization**: Postgres runs `docker/create_service_dbs.sql` when it
creates an empty data volume, and the one-shot `db-init` service runs it again
on every start. The script is idempotent, so a volume made before a database was
added to it gets that database too. `console-db` then creates the console's and
the hub's roles and the console's schema.

**Data Persistence**: Uses named volume `llmaven_postgres_data`

The volume names, `POSTGRES_DB=llmaven` and `POSTGRES_USER=llmaven-admin` keep
the project's old name on purpose, so existing local data keeps working.

**Container Name**: `llmoxie_db`

**Network**: `llmoxie-network` (bridge driver)

**Restart Policy**: `always` - automatically restarts if the container stops

**Health Check**:

- Interval: 10s
- Timeout: 5s
- Retries: 5
- Command: `pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}`

**Key Environment Variables**:

- `POSTGRES_USER`: Database admin user (default: llmaven-admin)
- `POSTGRES_PASSWORD`: Database password
- `POSTGRES_DB`: Default database name
- `POSTGRES_PORT`: Exposed port (default: 5432)

### Azurite

**Purpose**: Local Azure Blob Storage emulator for MLflow artifacts and LiteLLM
request logs. Production uses the same Blob mechanism against real Azure
Storage.

**Image**: `mcr.microsoft.com/azure-storage/azurite`

**Blob Containers**:

- `mlflow`: MLflow artifacts (models, plots, data), created by
  `ensure_blob_container.py` before MLflow starts
- `litellm-logs`: LiteLLM request logs (`ADLS_CONTAINER`), created by the
  LiteLLM ADLS logger on startup
- `okf-hub`: The knowledge hub's files (`BLOB_CONTAINER` of the `hub` service)
- `pg-backups`: Database dumps, created by `scripts/backup_postgres_dev.sh` when
  you run it

**Ports**:

- `10000:10000`: Blob service - hardcoded mapping

**Volume Mounts**:

- `azurite_data:/data`: Azurite data directory

**Server Command**:
`azurite-blob --blobHost 0.0.0.0 --blobPort 10000 --location /data --skipApiVersionCheck`

- Runs only the Blob service on port 10000
- Persists data in `/data`

**Data Persistence**: Uses named volume `llmaven_azurite_data`

**Container Name**: `llmoxie_azurite`

**Network**: `llmoxie-network` (bridge driver)

**Restart Policy**: Not explicitly set (defaults to `no` - doesn't restart
automatically)

**Health Check**:

- Interval: 5s
- Timeout: 3s
- Retries: 10
- Start period: 5s
- Command: `nc -z 127.0.0.1 10000`

**Credentials**: Azurite uses the well-known development account
`devstoreaccount1` and its public account key (see `.env.example`). Services
connect through `AZURE_STORAGE_CONNECTION_STRING`, whose `BlobEndpoint` uses the
compose hostname `azurite`.

## The Console Stack

`docker-compose.yml` also runs the
[LLMoxie console](https://llmoxie.readthedocs.io/en/latest/console/) and
everything it needs, so the console can be tried and its end-to-end suite run on
one machine. CI runs that suite the same way (the `console-e2e` job in
`.github/workflows/ci.yml`). It is a stopgap until the Helm chart (#236)
replaces docker-compose as the laptop and CI stack.

| Service                                         | What it is                                                                                                                                                                             |
| ----------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `traefik`                                       | The only entrypoint for browsers: `127.0.0.1:8000`, routed by hostname (`traefik/dynamic.yml`). The gateway hostname exposes only LiteLLM's AI paths, `/mcp` and liveness, as on Azure |
| `keycloak`                                      | Sign-in, realm `litellm` imported from `keycloak/realm-litellm.json` each time the container is created                                                                                |
| `litellm-auth`, `mlflow-auth`                   | oauth2-proxy logins in front of LiteLLM's UI (realm role `litellm-admin`) and MLflow (`mlflow-user`)                                                                                   |
| `mailpit`                                       | Catches all mail (invitations, Keycloak's verification emails)                                                                                                                         |
| `hub`                                           | The knowledge hub ([uw-ssec/okf-hub](https://github.com/uw-ssec/okf-hub)), the image dev runs; reached only as MCP tools through LiteLLM                                               |
| `db-init`, `console-db`                         | One-shot: create `console_db` and `okf_hub`, then run `services/console/db_setup.py` (the job Azure runs) to make the roles and the console's schema                                   |
| `console-init`, `console-broker`, `console-web` | The console, built from `services/console`                                                                                                                                             |
| `console-tests`                                 | The suite, only under the `test` profile                                                                                                                                               |

Addresses, all on port 8000:

| Address                        | What                                                |
| ------------------------------ | --------------------------------------------------- |
| http://console.localhost:8000  | The console                                         |
| http://gateway.localhost:8000  | LiteLLM's AI paths and `/mcp`, for API keys         |
| http://litellm.localhost:8000  | LiteLLM's own UI, for realm role `litellm-admin`    |
| http://analysis.localhost:8000 | MLflow, for realm role `mlflow-user`                |
| http://auth.localhost:8000     | Keycloak; its admin console takes `admin` / `admin` |
| http://mail.localhost:8000     | Mailpit                                             |

Account: `alice` / `alice123` is an SSEC admin in the console and has every
realm role; sign up for others on the Keycloak page. Keycloak keeps no volume,
so accounts made while it runs (including the suite's) go away when its
container is recreated, and edits to the realm file take effect then.

`config.yaml` is also the base of the LiteLLM config the Azure deploy writes, so
the local-only LiteLLM settings (the `fake-gpt` mock model and Keycloak-only
login to the UI) are added at start by `local_litellm_config.py`; put local-only
settings there, not in `config.yaml`.

Every secret in `docker-compose.yml` is a local development value. The console's
and the hub's database roles reuse `POSTGRES_PASSWORD`, and `LITELLM_MASTER_KEY`
and `OKF_HUB_MASTER_KEY_HEX` are set per install; all three come from `.env`.

What differs from Azure: Keycloak runs in dev mode on its own storage, there is
no TLS, and LiteLLM has no ceil-dlp guardrail, so
`services/console/tests/test_dlp.py` is left out of the suite here.

### Running the console's suite

```bash
pixi run -e llmoxie up             # start the stack; the first build takes a while
pixi run -e llmoxie console-test   # build the suite's image and run it against the stack
```

The suite creates organizations, teams and accounts with a random suffix on
every run and leaves them in place. `pixi run -e llmoxie clean` removes them
along with every other volume.

`console-test` builds the suite's image, not the console images the running
stack uses, and `up` does not rebuild images. After changing the console,
rebuild and restart the stack from `docker/` before running the suite:

```bash
docker-compose up -d --build
```

A database volume made before the console was added gets its databases from
`db-init`, which runs on every start.

## Configuration

### Environment Variables

The `.env` file contains all configuration for the Docker stack. See
`.env.example` for a complete reference.

**Important**: All services load environment variables from the `.env` file
using `env_file: - .env` in their Docker Compose configuration. Make sure the
`.env` file exists before starting services.

#### Core Database Configuration

```bash
# Postgres Configuration
POSTGRES_HOST=${POSTGRES_HOST:-db}  # Database hostname (defaults to 'db')
POSTGRES_DB=llmaven                 # Default database
POSTGRES_USER=llmaven-admin         # Admin user
POSTGRES_PASSWORD=dbpassword9090    # Change in production!
POSTGRES_PORT=5432                  # PostgreSQL port
```

#### Azurite Configuration

```bash
# Azurite — MLflow artifacts and the ADLS logger
AZURE_STORAGE_CONNECTION_STRING=DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=<well-known Azurite key>;BlobEndpoint=http://azurite:10000/devstoreaccount1;
ADLS_CONTAINER=litellm-logs                                    # Blob container for LiteLLM request logs
```

**Note**: The account key is the well-known public Azurite development key; the
full value is in `.env.example`. The `azurite` hostname resolves only inside the
compose network. From the host, use
`BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1` with the same account
name and key.

#### MLflow Configuration

```bash
# MLflow Configuration
MLFLOW_HOST=${MLFLOW_HOST:-mlflow}                                                              # MLflow hostname (defaults to 'mlflow')
MLFLOW_PORT=8080                                                                                 # MLflow UI/API port
MLFLOW_BACKEND_STORE_URI=postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/mlflow_db
MLFLOW_DEFAULT_ARTIFACT_ROOT=wasbs://mlflow@devstoreaccount1.blob.core.windows.net/
```

**Note**: MLflow's parser requires the account hostname form
(`devstoreaccount1.blob.core.windows.net`) in the artifact URI. The real
endpoint comes from `AZURE_STORAGE_CONNECTION_STRING`, which points at Azurite
locally.

**Note**: The MLflow Docker image is built with `psycopg2-binary` and
`azure-storage-blob` pre-installed (see `dockerfiles/mlflow.dockerfile`).

#### LiteLLM Configuration

```bash
# LiteLLM Configuration
LITELLM_DB=litellm_db
LITELLM_DATABASE_URL=postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}:${POSTGRES_PORT}/litellm_db
DATABASE_URL=${LITELLM_DATABASE_URL}                                  # Required by LiteLLM
MLFLOW_TRACKING_URI=http://${MLFLOW_HOST}:${MLFLOW_PORT}             # Uses MLflow variables
MLFLOW_EXPERIMENT_NAME="Default"
LITELLM_MASTER_KEY=                                                   # Required, see below
```

**Master key**: LiteLLM 1.106+ refuses to start when `LITELLM_MASTER_KEY` is
unset, empty, or one of the publicly known defaults (including `sk-1234`).
Generate a key before the first start, only if `.env` doesn't already have one
(a new key on an existing database needs the migration below):

```bash
echo "LITELLM_MASTER_KEY=sk-$(openssl rand -hex 32)" >> .env
```

Docker Compose reads `.env` for the containers, but it doesn't set anything in
your host shell. The client examples under [Usage](#usage) read
`LITELLM_MASTER_KEY` from your shell, so export the configured key there first:

```bash
export LITELLM_MASTER_KEY="$(sed -n 's/^LITELLM_MASTER_KEY=\([^[:space:]#]*\).*/\1/p' .env | tail -n 1)"
```

When `LITELLM_SALT_KEY` is unset, the master key also encrypts the provider
credentials stored in the database. Changing it on an existing database is a
migration, not a config edit:

1. Set `LITELLM_MIGRATE_FROM_MASTER_KEY=<old key>` next to the new
   `LITELLM_MASTER_KEY`.
2. Start the proxy once. It re-encrypts the stored values and logs that the old
   key can be removed.
3. Remove `LITELLM_MIGRATE_FROM_MASTER_KEY`.

A local database created with `sk-1234` needs these steps, or can be recreated
by stopping the stack and removing the `llmaven_postgres_data` volume (this
deletes all local Postgres data).

**Note**: The LiteLLM Docker image is built with `mlflow-skinny` pre-installed
(see `dockerfiles/litellm.dockerfile`).

#### LLM Provider API Keys

```bash
# Azure OpenAI (needed only to call gpt-5-mini from config.yaml)
AZURE_API_KEY=your-azure-api-key
AZURE_API_BASE=https://your-resource.openai.azure.com/
AZURE_API_VERSION=2024-12-01-preview

# OpenAI (Optional)
# OPENAI_API_KEY=your-openai-api-key

# Anthropic (Optional)
# ANTHROPIC_API_KEY=your-anthropic-api-key
```

The stack and the console's suite start with the placeholder Azure values; CI
runs the suite that way.

#### Knowledge Hub

```bash
OKF_HUB_MASTER_KEY_HEX=   # Required, see below
```

The knowledge hub encrypts the secrets it stores with this key. Compose refuses
to start the stack while it is unset or empty. Set it once and keep it: a new
value cannot read what the old one wrote. Generate it before the first start:

```bash
echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> .env
```

### LiteLLM Model Configuration

The file `config.yaml` defines LLM models and routing:

```yaml
model_list:
  # Azure OpenAI Models
  - model_name: gpt-5-mini
    litellm_params:
      model: azure/gpt-5-mini
      api_base: os.environ/AZURE_API_BASE
      api_key: os.environ/AZURE_API_KEY
      api_version: os.environ/AZURE_API_VERSION

# Logging Configuration - Push to MLflow
litellm_settings:
  success_callback: ["mlflow"]
  failure_callback: ["mlflow"]
  callbacks:
    [adl_logger.proxy_handler_instance, spend_logger.proxy_handler_instance]

# General settings
general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
  database_url: os.environ/DATABASE_URL
  store_prompts_in_spend_logs: true
  store_model_in_db: true
```

#### Adding More Models

`config.yaml` is also the base of the LiteLLM config the Azure deploy writes, so
a model you add there for local experiments would also be deployed. Add
local-only models in `local_litellm_config.py` instead, next to `fake-gpt`, in
the same shape as in `config.yaml`:

```python
config.setdefault("model_list", []).append(
    {
        "model_name": "my-model",
        "litellm_params": {
            "model": "anthropic/<model-id>",
            "api_key": "os.environ/ANTHROPIC_API_KEY",
        },
    }
)
```

Then add the corresponding API keys to your `.env` file and recreate LiteLLM
with `docker-compose up -d litellm` (a restart does not re-read `.env`).

#### Request Logging to Azure Blob Storage

In addition to MLflow, `config.yaml` registers the ADLS logger
(`src/llmoxie/infrastructure/resources/adl_logger.py`, mounted into the LiteLLM
container at `/app/adl_logger.py`):

```yaml
litellm_settings:
  callbacks:
    [adl_logger.proxy_handler_instance, spend_logger.proxy_handler_instance]
```

It writes one JSON file per successful request to the `ADLS_CONTAINER` blob
container (default `litellm-logs`), at
`logs/<yyyy>/<mm>/<dd>/<request_id>.json`, using
`AZURE_STORAGE_CONNECTION_STRING`, which points at Azurite locally. Provider
keys and the caller's key are removed from each record before it is written;
prompts are kept. Failed requests are not written.

#### Spend lines

The second callback, `spend_logger`
(`src/llmoxie/infrastructure/resources/spend_logger.py`, mounted at
`/app/spend_logger.py`), writes one line to stdout for every successful request:

```text
LLMOXIE_SPEND {"ts":"...","request_id":"...","key_alias":"...","key_hash":"...","user_id":"...","team_alias":"...","model":"...","spend":0.0012,"total_tokens":345}
```

The line is the `LLMOXIE_SPEND ` prefix followed by compact JSON with the fields
`ts` (UTC ISO 8601), `request_id`, `key_alias`, `key_hash` (SHA-256 hex digest
only, otherwise `null`), `user_id`, `team_alias`, `model`, `spend` (response
cost in USD; `null` with a stderr warning when the cost is not a finite number)
and `total_tokens`. Prompts, responses and raw API keys are never written.

In Azure, Container Apps forwards stdout to `ContainerAppConsoleLogs_CL`, and
the `llm_spend` alert reads these lines from there. Locally the lines only
appear in the LiteLLM container logs. Postgres (the LiteLLM spend logs) stays
the source of truth for spend; the lines exist only to feed the alert.

### Custom Docker Images

LLMoxie uses custom Docker images for LiteLLM and MLflow to pre-install required
dependencies, improving startup time and reliability.

#### MLflow Dockerfile

Located at `dockerfiles/mlflow.dockerfile`:

```dockerfile
FROM ghcr.io/mlflow/mlflow:v3.6.0

RUN pip install --no-cache-dir "psycopg2-binary==2.9.11" "azure-storage-blob==12.31.0"

ENTRYPOINT ["mlflow", "server"]
```

Pre-installs PostgreSQL database adapter and Azure Blob Storage client for
artifact storage. The image's `ENTRYPOINT` is unchanged; only the local compose
file overrides it to run `ensure_blob_container.py` first.

#### LiteLLM Dockerfile

[`dockerfiles/litellm.dockerfile`](https://github.com/uw-ssec/llmoxie/blob/main/docker/dockerfiles/litellm.dockerfile)
builds on the uw-ssec LiteLLM fork (see [LiteLLM Proxy](#litellm-proxy)) and
installs only `mlflow-skinny==3.6.0`, pinned back to the MLflow server's
version; the fork already ships the Azure packages. It does not re-pin
`litellm`, which would replace the fork's patched package with upstream's. Two
checks fail the build: one if the base image is not the fork, and one if
`mlflow` and LiteLLM's proxy do not import together. The image holds no config;
compose mounts it at start.

**Building the Images**: The images are automatically built when you run
`docker-compose up` or `pixi run -e llmoxie up`. To rebuild after changes:

```bash
# Rebuild all custom images
docker-compose build

# Rebuild specific service
docker-compose build mlflow
docker-compose build litellm

# Force rebuild without cache
docker-compose build --no-cache
```

### Database Initialization

The file `create_service_dbs.sql` creates the required databases. Postgres runs
it when it initializes an empty volume, and the `db-init` service runs it again
on every start:

- Creates `mlflow_db` for MLflow backend storage
- Creates `litellm_db` for LiteLLM proxy data
- Creates `console_db` and `okf_hub`, empty; `console-db` then creates their
  roles and the console's schema
- Grants appropriate privileges to the configured user on `mlflow_db` and
  `litellm_db`
- Script is idempotent (safe to run multiple times)

## Usage

### Making LLM Requests

These examples read `LITELLM_MASTER_KEY` from your shell. In a new shell, run
the `export` from [LiteLLM Configuration](#litellm-configuration) in the
`docker/` directory first.

#### Using cURL

```bash
curl http://localhost:4000/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -d '{
    "model": "gpt-5-mini",
    "messages": [
      {"role": "user", "content": "Explain quantum entanglement"}
    ]
  }'
```

#### Using OpenAI Python SDK

```python
import os

from openai import OpenAI

# Configure client to use LiteLLM proxy
client = OpenAI(
    base_url="http://localhost:4000",
    api_key=os.environ["LITELLM_MASTER_KEY"],
)

# Make a chat completion request
response = client.chat.completions.create(
    model="gpt-5-mini",
    messages=[
        {"role": "system", "content": "You are a helpful scientific assistant."},
        {"role": "user", "content": "What is the significance of the Higgs boson?"},
    ],
)

print(response.choices[0].message.content)
```

#### Using LangChain

```python
import os

from langchain_openai import ChatOpenAI

# Configure LangChain to use LiteLLM proxy
llm = ChatOpenAI(
    model="gpt-5-mini",
    openai_api_key=os.environ["LITELLM_MASTER_KEY"],
    openai_api_base="http://localhost:4000",
)

# Make a request
response = llm.invoke("Explain the theory of relativity")
print(response.content)
```

### Tracking Experiments with MLflow

LiteLLM sends each request to MLflow as a trace, not as a run. Open the
experiment in the MLflow UI (http://analysis.localhost:8000, or the direct port
http://localhost:8080) and use its **Traces** tab to:

- View request/response history
- Compare model performance
- Track token usage
- Analyze response patterns

**Note**: By default, LiteLLM logs to the "Default" experiment. You can
customize this by setting `MLFLOW_EXPERIMENT_NAME` in your `.env` file.

#### Programmatic MLflow Access

```python
import mlflow

# Set tracking URI
mlflow.set_tracking_uri("http://localhost:8080")

# Search the traces in the "Default" experiment
mlflow.set_experiment("Default")
traces = mlflow.search_traces(max_results=10)
print(traces[["trace_id", "request_time", "state", "request", "response"]])
```

### Managing Storage with Azurite

Azurite has no web console. Use the Azure CLI, Azure Storage Explorer, or the
Python SDK against the host endpoint. The connection string in `.env` uses the
hostname `azurite`, which resolves only inside the compose network; from the
host, use `127.0.0.1` instead:

```bash
export AZURITE_CONN="DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
```

The account key is the well-known public Azurite development key from
`.env.example`.

#### Using Azure CLI

```bash
# List blob containers
az storage container list --connection-string "$AZURITE_CONN" -o table

# List MLflow artifacts
az storage blob list --container-name mlflow --connection-string "$AZURITE_CONN" -o table

# List LiteLLM request logs
az storage blob list --container-name litellm-logs --connection-string "$AZURITE_CONN" -o table
```

#### Using Python azure-storage-blob

```python
import os

from azure.storage.blob import BlobServiceClient

client = BlobServiceClient.from_connection_string(os.environ["AZURITE_CONN"])

# List containers
for container in client.list_containers():
    print(container.name)

# List MLflow artifacts
for blob in client.get_container_client("mlflow").list_blobs():
    print(blob.name)
```

#### Upgrading from MinIO

Earlier versions of this stack stored MLflow artifacts in MinIO. Two things do
not change on their own when you pull this version:

- Your existing `docker/.env` still sets
  `MLFLOW_DEFAULT_ARTIFACT_ROOT=s3://mlflow/`. Updating `.env.example` does not
  touch it, and with that value even new experiments get an `s3://` location
  that the MLflow image can no longer write to.
- Existing MLflow experiments, including `Default`, keep the `s3://mlflow/...`
  artifact location stored in Postgres. Changing the default root only affects
  experiments created afterwards.

Upgrade in this order:

1. Edit your existing `docker/.env` in place, keeping your API keys and other
   credentials. Set
   `MLFLOW_DEFAULT_ARTIFACT_ROOT=wasbs://mlflow@devstoreaccount1.blob.core.windows.net/`
   and check that `AZURE_STORAGE_CONNECTION_STRING` matches `.env.example`
   (`BlobEndpoint=http://azurite:10000/devstoreaccount1`). The old `MINIO_*`,
   `S3_ENDPOINT_URL`, `MLFLOW_S3_*` and `AWS_*` lines are unused and can be
   removed.
2. Rebuild MLflow and recreate the stack. `pixi run -e llmoxie up` runs
   `docker-compose up -d` without `--build`, so build explicitly from `docker/`:

   ```bash
   docker-compose up -d --build --remove-orphans
   ```

   `--remove-orphans` removes the leftover MinIO containers only. It does not
   delete volumes, so the old MinIO data stays on disk unless you deliberately
   remove that volume yourself.

3. Create a new experiment in the MLflow UI (<http://localhost:8080> by default,
   or your `MLFLOW_PORT`) and check that its artifact location starts with
   `wasbs://mlflow@`.
4. Point LiteLLM at it: set `MLFLOW_EXPERIMENT_NAME` in `docker/.env` to the new
   experiment's name, then run `docker-compose up -d litellm` to recreate
   LiteLLM with the new value.

Runs in the old experiments keep their metadata, but MLflow can no longer read
their artifacts. Keep the old MinIO running separately if you need them.

## Docker Compose Infrastructure

### Volumes

The Docker Compose setup uses three persistent volumes:

```yaml
volumes:
  postgres_data:
    name: llmaven_postgres_data # Named volume for Postgres data persistence
  azurite_data:
    name: llmaven_azurite_data # Named volume for Azurite blob data (MLflow artifacts, LiteLLM logs)
  console_secrets:
    name: llmaven_console_secrets # The broker's LiteLLM admin key, written by console-init
```

- **llmaven_postgres_data**: Named volume for PostgreSQL database files
  - Persists database data across container restarts and recreations
  - Explicitly named as `llmaven_postgres_data`
  - Contains all PostgreSQL databases (`llmaven`, `mlflow_db`, `litellm_db`,
    `console_db`, `okf_hub`)

- **llmaven_azurite_data**: Named volume for Azurite blob storage
  - Mounted at `/data` (Azurite `--location /data`)
  - Persists blob data (MLflow artifacts, LiteLLM request logs, the knowledge
    hub's files, database dumps)
  - Contains the `mlflow`, `litellm-logs` and `okf-hub` blob containers, and
    `pg-backups` once `scripts/backup_postgres_dev.sh` has run

- **llmaven_console_secrets**: Holds the LiteLLM admin key that `console-init`
  creates for `console-broker`, mounted at `/run/console`

### Networks

All services communicate through a single bridge network:

```yaml
networks:
  llmoxie-network:
    driver: bridge # Bridge network for service communication
```

- **llmoxie-network**: Bridge network connecting all services
  - Driver: `bridge` (default Docker network driver)
  - Enables container-to-container communication
  - Services can reference each other by service name (e.g., `db`, `azurite`,
    `mlflow`, `litellm`)
  - Internal DNS resolution provided by Docker

Ports published on the host:

| Port    | Service   | Bound to                              |
| ------- | --------- | ------------------------------------- |
| `5432`  | `db`      | All host interfaces (`POSTGRES_PORT`) |
| `8080`  | `mlflow`  | All host interfaces (`MLFLOW_PORT`)   |
| `4000`  | `litellm` | All host interfaces                   |
| `10000` | `azurite` | All host interfaces                   |
| `8000`  | `traefik` | `127.0.0.1` only                      |

Only Traefik is limited to this machine. The other four ports are reachable from
other machines on your network unless a firewall stops them, and ports 4000 and
8080 skip the Keycloak sign-ins and the gateway's path filter. No other service
publishes a port.

### Service Dependencies

`depends_on` enforces this start order. An arrow points from a service to the
one it waits for; "done" means the one-shot job exited with code 0:

```mermaid
graph LR
    mlflow -->|healthy| db
    mlflow -->|healthy| azurite
    litellm -->|healthy| db
    litellm -->|healthy| mlflow
    litellm -->|healthy| azurite
    dbinit["db-init"] -->|healthy| db
    consoledb["console-db"] -->|done| dbinit
    keycloak -->|healthy| mailpit
    litellmauth["litellm-auth"] -->|healthy| keycloak
    mlflowauth["mlflow-auth"] -->|healthy| keycloak
    hub -->|done| consoledb
    hub -->|healthy| keycloak
    hub -->|healthy| azurite
    consoleinit["console-init"] -->|healthy| litellm
    broker["console-broker"] -->|done| consoleinit
    broker -->|done| consoledb
    broker -->|healthy| keycloak
    broker -->|healthy| mailpit
    broker -->|healthy| hub
    web["console-web"] -->|healthy| broker
    tests["console-tests"] -->|healthy| web
```

`db`, `azurite`, `mailpit` and `traefik` wait for nothing. `mlflow` creates the
`mlflow` blob container before its server starts. `console-tests` runs only
under the `test` profile.

## Pixi Integration

LLMoxie integrates with [Pixi](https://pixi.sh), a modern package manager for
reproducible development environments. The docker infrastructure is managed
through the `llmoxie` Pixi environment.

### Available Pixi Tasks

From the `pixi.toml` configuration in the project root:

```bash
# Start all services
pixi run -e llmoxie up

# Stop all services
pixi run -e llmoxie down

# View service logs (follow mode)
pixi run -e llmoxie logs

# Check service status
pixi run -e llmoxie status

# Restart all services
pixi run -e llmoxie restart

# Run the console's end-to-end suite against the running stack
pixi run -e llmoxie console-test

# Clean up (stops services and removes volumes - WARNING: deletes data)
pixi run -e llmoxie clean
```

### How Pixi Tasks Work

Each task is defined in `pixi.toml` under the `[feature.docker.tasks]` section:

```toml
[feature.docker.tasks]
up = { cmd = "docker-compose up -d", cwd = "docker" }
down = { cmd = "docker-compose down", cwd = "docker" }
logs = { cmd = "docker-compose logs -f", cwd = "docker" }
status = { cmd = "docker-compose ps", cwd = "docker" }
restart = { cmd = "docker-compose restart", cwd = "docker" }
console-test = { cmd = "docker-compose --profile test run --rm --build console-tests", cwd = "docker" }
clean = { cmd = "docker-compose down -v", cwd = "docker" }
```

The `cwd = "docker"` ensures commands run from the correct directory.

### Installing Pixi

If you don't have Pixi installed:

```bash
# macOS/Linux
curl -fsSL https://pixi.sh/install.sh | bash

# Or using Homebrew (macOS)
brew install pixi
```

The workspace supports `linux-64` and `osx-arm64` only. After installation,
initialize the environment:

```bash
# Navigate to the project root
cd path/to/llmoxie
pixi install -e llmoxie
```

## Monitoring and Logging

### Service Health Checks

All services include health checks configured in `docker-compose.yml`:

#### PostgreSQL Health Check

```bash
# Check database health
docker-compose exec db pg_isready -U llmaven-admin -d llmaven

# Connect to database
docker-compose exec db psql -U llmaven-admin -d llmaven
```

#### LiteLLM Health Check

```bash
# Check liveness (used by Docker health check)
curl http://localhost:4000/health/liveliness

# Inside the container (as used by Docker health check)
docker exec llmoxie_litellm python -c "import urllib.request; urllib.request.urlopen('http://localhost:4000/health/liveliness', timeout=5)"
```

#### MLflow Health Check

```bash
# Check MLflow health endpoint
curl http://localhost:8080/health

# Using Python (as used by Docker health check)
python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"
```

#### Azurite Health Check

```bash
# Check the Blob port (as used by Docker health check)
docker-compose exec azurite nc -z 127.0.0.1 10000

# From the host
nc -z 127.0.0.1 10000
```

### Viewing Logs

#### All Services

```bash
# Using Pixi
pixi run -e llmoxie logs

# Using Docker Compose
docker-compose logs -f
```

#### Specific Service

```bash
# LiteLLM logs
docker-compose logs -f litellm

# MLflow logs
docker-compose logs -f mlflow

# PostgreSQL logs
docker-compose logs -f db

# Azurite logs
docker-compose logs -f azurite
```

#### Last N Lines

```bash
# Last 100 lines of LiteLLM logs
docker-compose logs --tail=100 litellm
```

### MLflow Experiment Tracking

LiteLLM sends each request to MLflow as a trace:

1. Open MLflow UI: http://analysis.localhost:8000 (or the direct port
   http://localhost:8080)
2. Navigate to the experiment (default: "Default", or custom name set via
   `MLFLOW_EXPERIMENT_NAME`)
3. Open the **Traces** tab, which shows for each request:
   - Prompt and completion
   - Response time

## Troubleshooting

### Services Fail to Start

**Symptom**: Services exit or restart repeatedly

**Diagnosis**:

```bash
# Check service status
docker-compose ps

# View logs for failing service
docker-compose logs <service-name>
```

**Common Causes**:

1. **Port conflicts**: Another service using required ports

   ```bash
   # Check port usage
   lsof -i :4000
   lsof -i :5432
   lsof -i :8000
   lsof -i :8080
   lsof -i :10000
   ```

   **Solution**: Stop conflicting services. Only the PostgreSQL and MLflow ports
   are read from `.env` (`POSTGRES_PORT`, `MLFLOW_PORT`); ports 4000, 8000 and
   10000 are fixed in `docker-compose.yml`. `POSTGRES_PORT` is also the port in
   the connection strings that MLflow and LiteLLM use inside the network, where
   Postgres always listens on 5432, so changing it alone breaks them.

2. **Missing environment variables**: Required variables not set in `.env`

   **Solution**: Ensure all required variables from `.env.example` are set

3. **Database initialization failure**: PostgreSQL startup issues

   ```bash
   # Check PostgreSQL logs
   docker-compose logs db
   ```

   **Solution**: Verify database credentials in `.env`

### LiteLLM Connection Errors

**Symptom**: 500 errors when calling LiteLLM API

**Diagnosis**:

```bash
# Check LiteLLM logs
docker-compose logs litellm

# Test health endpoint
curl http://localhost:4000/health/liveliness
```

**Common Causes**:

1. **Invalid API keys**: Azure/OpenAI credentials incorrect

   **Solution**: Verify API keys in `.env` are correct

2. **Database connection failure**: Cannot connect to PostgreSQL

   **Solution**: Ensure PostgreSQL is healthy and credentials match

3. **MLflow connection failure**: Cannot connect to MLflow

   **Solution**: Verify MLflow is running and healthy

### MLflow Cannot Store Artifacts

**Symptom**: MLflow logs show Azure Blob connection errors

**Diagnosis**:

```bash
# Check MLflow logs (includes ensure_blob_container.py output)
docker-compose logs mlflow

# Verify Azurite is running
docker-compose ps azurite

# Check Azurite logs
docker-compose logs azurite
```

**Common Causes**:

1. **Azurite not ready**: Azurite is not healthy, so MLflow does not start

   **Solution**: Check `docker-compose logs azurite` and ensure port 10000 is
   free

2. **Wrong connection string**: `AZURE_STORAGE_CONNECTION_STRING` missing or
   incorrect

   **Solution**: Ensure it matches `.env.example` and that `BlobEndpoint` uses
   the `azurite` hostname (not `127.0.0.1`) inside the compose stack

3. **Missing container**: The `mlflow` blob container doesn't exist

   **Solution**: `ensure_blob_container.py` creates it on every MLflow start;
   restart MLflow and check its logs:

   ```bash
   docker-compose restart mlflow
   docker-compose logs mlflow | grep -i "blob container"
   ```

4. **Old experiments still point at MinIO**: Experiments created before the
   switch keep their old artifact location

   **Solution**: See [Upgrading from MinIO](#upgrading-from-minio)

### Database Connection Refused

**Symptom**: Services cannot connect to PostgreSQL

**Diagnosis**:

```bash
# Check PostgreSQL is running
docker-compose ps db

# Test connection
docker-compose exec db psql -U llmaven-admin -d llmaven -c "SELECT 1;"
```

**Common Causes**:

1. **PostgreSQL not started**: Database container not running

   **Solution**: Start database:

   ```bash
   docker-compose up -d db
   ```

2. **Wrong credentials**: Username/password mismatch

   **Solution**: Verify `POSTGRES_USER` and `POSTGRES_PASSWORD` in `.env`

3. **Database not initialized**: Service databases not created

   **Solution**: `db-init` creates the databases on every start and `console-db`
   creates the console's and the hub's roles and schema. Check their logs and
   exit codes:

   ```bash
   docker-compose ps -a db-init console-db
   docker-compose logs db-init console-db
   ```

### Complete Reset

If all else fails, perform a complete reset:

```bash
# Stop all services and remove volumes
pixi run -e llmoxie clean

# Or using Docker Compose
docker-compose down -v

# Start fresh
pixi run -e llmoxie up
```

**WARNING**: This deletes all data including:

- PostgreSQL databases (LiteLLM, MLflow, the console, the knowledge hub)
- MLflow experiments
- Azurite blob data (MLflow artifacts, LiteLLM request logs, the knowledge hub's
  files, database dumps)
- The console broker's LiteLLM admin key (`console-init` makes a new one)

`docker volume prune` is not needed here, and it would also remove unused
volumes that belong to other Docker projects.

### The Console Stack Does Not Start

- **`set OKF_HUB_MASTER_KEY_HEX in docker/.env`**: Compose stops before starting
  anything while the hub's key is unset or empty. Set it as in
  [Knowledge Hub](#knowledge-hub).
- **LiteLLM does not become healthy**: check that `LITELLM_MASTER_KEY` is set;
  see [LiteLLM Configuration](#litellm-configuration).
- **`console-init` fails**: it needs LiteLLM healthy and a master key LiteLLM
  accepts. Check `docker-compose logs console-init`; the broker and the web app
  do not start until it succeeds.
- **Accounts or Keycloak settings disappear**: Keycloak keeps no volume. Its
  realm is imported from `keycloak/realm-litellm.json` each time the container
  is created, so anything changed in the running Keycloak is lost when the
  container is recreated.
- **A `*.localhost` address does not resolve**: browsers send these names to
  this machine on their own; some other tools do not. Add the names you need to
  `/etc/hosts`, for example `127.0.0.1 console.localhost`.
- **The hub or LiteLLM will not run on Apple Silicon**: both images are amd64
  only, so Docker needs amd64 emulation (see [Prerequisites](#prerequisites)).

## Advanced Topics

### Production Deployment Considerations

This stack is for local development. For a deployment, see the
[Azure deployment guide](https://llmoxie.readthedocs.io/en/latest/azure-deployment/).

#### Security Hardening

1. **Change Default Passwords**:

   ```bash
   # In .env
   POSTGRES_PASSWORD=<strong-random-password>
   LITELLM_MASTER_KEY=sk-<strong-random-key>
   ```

2. **Use Secret Management**:
   - Store credentials in HashiCorp Vault, AWS Secrets Manager, or Azure Key
     Vault
   - Mount secrets as files instead of environment variables

3. **Enable TLS/HTTPS**:
   - Configure reverse proxy (nginx, Traefik) with SSL certificates
   - Enable HTTPS for all services

4. **Network Isolation**:
   - Use Docker networks to isolate services
   - Expose only necessary ports to host
   - Use firewall rules to restrict access

#### Scaling Considerations

1. **PostgreSQL**:
   - Use managed database service (AWS RDS, Azure Database, Google Cloud SQL)
   - Configure connection pooling
   - Set up replication for high availability

2. **Azurite**:
   - Local development only; use Azure Blob Storage in production (same
     `wasbs://` artifact root and connection-string mechanism)

3. **LiteLLM**:
   - Run multiple instances behind load balancer
   - Use Redis for shared caching
   - Configure rate limiting and quotas

4. **MLflow**:
   - Use managed artifact store
   - Deploy MLflow on Kubernetes for auto-scaling
   - Configure authentication and authorization

#### Backup Strategies

1. **PostgreSQL Backup**:

   ```bash
   # Backup all databases (-T keeps carriage returns out of the dump)
   docker-compose exec -T db pg_dumpall -U llmaven-admin > backup_$(date +%Y%m%d).sql

   # Restore
   docker-compose exec -T db psql -U llmaven-admin -d postgres < backup_20240101.sql
   ```

   `scripts/backup_postgres_dev.sh` runs the same backup job as Azure
   (`scripts/backup_postgres.py`) against this stack: it dumps `litellm_db` into
   the Azurite `pg-backups` container and downloads the dump to the current
   directory. It needs the Azure CLI (`az`) and the `backup` Pixi environment.

2. **Azurite Backup**:

   ```bash
   # Download MLflow artifacts from Azurite to a local directory
   az storage blob download-batch --source mlflow --destination ./mlflow-backup \
     --connection-string "$AZURITE_CONN"
   ```

3. **Automated Backups**:
   - Set up cron jobs for regular backups
   - Use volume snapshots for quick recovery
   - Store backups in separate location/region

### Custom Model Integration

#### Adding Local LLaMA Model

1. Download model weights
2. Add the model in `local_litellm_config.py`, as in
   [Adding More Models](#adding-more-models), with these parameters:

   ```yaml
   model_list:
     - model_name: llama-2-7b
       litellm_params:
         model: ollama/llama2
         api_base: http://ollama:11434
   ```

3. Add Ollama service to `docker-compose.yml`:
   ```yaml
   ollama:
     image: ollama/ollama:latest
     container_name: llmoxie_ollama
     ports:
       - "11434:11434"
     volumes:
       - ollama_data:/root/.ollama
     networks:
       - llmoxie-network
   ```

#### Adding HuggingFace Model

Add the model in `local_litellm_config.py`, as in
[Adding More Models](#adding-more-models), with these parameters:

```yaml
model_list:
  - model_name: falcon-7b
    litellm_params:
      model: huggingface/tiiuae/falcon-7b-instruct
      api_key: os.environ/HUGGINGFACE_API_KEY
```

Add `HUGGINGFACE_API_KEY` to `.env`.

### Custom Logging and Callbacks

LiteLLM supports multiple callback integrations. For local experiments, set them
in `local_litellm_config.py` rather than `config.yaml`, which is also the base
of the Azure config. Add to the lists `config.yaml` already has instead of
replacing them, and keep `callbacks` (`adl_logger.proxy_handler_instance`,
`spend_logger.proxy_handler_instance`), or the request logs and spend lines
stop. The settings in LiteLLM's terms:

```yaml
litellm_settings:
  # Multiple callbacks, added to the existing "mlflow"
  success_callback: ["mlflow", "s3", "langfuse"]
  failure_callback: ["mlflow", "s3"]

  # Langfuse configuration
  langfuse_public_key: os.environ/LANGFUSE_PUBLIC_KEY
  langfuse_secret_key: os.environ/LANGFUSE_SECRET_KEY

  # Weights & Biases
  wandb_api_key: os.environ/WANDB_API_KEY
  wandb_project: "llmoxie"
```

### Performance Tuning

#### PostgreSQL Optimization

Create `postgres.conf` and mount it:

```ini
# Performance tuning
shared_buffers = 256MB
effective_cache_size = 1GB
work_mem = 16MB
maintenance_work_mem = 128MB
max_connections = 100

# Logging
log_statement = 'all'
log_duration = on
```

Mount in `docker-compose.yml`:

```yaml
db:
  volumes:
    - ./postgres.conf:/etc/postgresql/postgresql.conf
  command: postgres -c config_file=/etc/postgresql/postgresql.conf
```

#### LiteLLM Caching

Enable Redis caching in `local_litellm_config.py` (not `config.yaml`, which is
also the base of the Azure config), with these settings:

```yaml
litellm_settings:
  cache: true
  cache_params:
    type: "redis"
    host: "redis"
    port: 6379
```

Add Redis service to `docker-compose.yml`:

```yaml
redis:
  image: redis:7-alpine
  container_name: llmoxie_redis
  ports:
    - "6379:6379"
  volumes:
    - redis_data:/data
  networks:
    - llmoxie-network
```

### Integration with LLMoxie Applications

Applications reach the services at these host addresses. Nothing in this
repository reads `LITELLM_*` variables for them; pass the LiteLLM address and
key to your client directly, as in [Usage](#usage). The agentic RAG application
that used this stack now lives in
[uw-ssec/llmoxie-rag](https://github.com/uw-ssec/llmoxie-rag).

```bash
# MLflow Tracking
export MLFLOW_TRACKING_URI=http://localhost:8080

# Azurite Blob Storage (host endpoint, well-known Azurite account key)
export AZURE_STORAGE_CONNECTION_STRING="DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;BlobEndpoint=http://127.0.0.1:10000/devstoreaccount1;"
```

## Resources

### Official Documentation

- **LiteLLM**: https://docs.litellm.ai/
  - [Proxy Server](https://docs.litellm.ai/docs/proxy/quick_start)
  - [Supported Models](https://docs.litellm.ai/docs/providers)
  - [Logging & Observability](https://docs.litellm.ai/docs/proxy/logging)

- **MLflow**: https://mlflow.org/docs/latest/index.html
  - [Tracking](https://mlflow.org/docs/latest/tracking.html)
  - [Models](https://mlflow.org/docs/latest/models.html)
  - [Model Registry](https://mlflow.org/docs/latest/model-registry.html)

- **Azurite**:
  https://learn.microsoft.com/en-us/azure/storage/common/storage-use-azurite
  - [Connect to Azurite](https://learn.microsoft.com/en-us/azure/storage/common/storage-connect-azurite?tabs=blob-storage)

- **PostgreSQL**: https://www.postgresql.org/docs/16/
  - [Docker Official Images](https://hub.docker.com/_/postgres)
  - [Performance Tuning](https://wiki.postgresql.org/wiki/Performance_Optimization)

### LLMoxie Project

- **Main Repository**: https://github.com/uw-ssec/llmoxie
- **Pixi Documentation**: https://pixi.sh/latest/
- **Issue Tracker**: https://github.com/uw-ssec/llmoxie/issues

### Community and Support

- **LiteLLM Discord**: https://discord.com/invite/wuPM9dRgDw
- **MLflow Slack**: https://mlflow.org/slack

---

**Note**: This documentation is for the LLMoxie Docker infrastructure. For
information about the main LLMoxie application and features, see the
[root README](https://github.com/uw-ssec/llmoxie/blob/main/README.md).
