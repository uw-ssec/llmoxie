# Changelog

LLMoxie uses calendar versioning, `vYYYY.M.MICRO` (see the release section of
[CONTRIBUTING.md](https://github.com/uw-ssec/llmoxie/blob/main/CONTRIBUTING.md#releases)).
A version number says when a release was cut, not whether it breaks anything, so
every release lists its breaking changes and the steps to upgrade under
**Upgrade notes**.

The [GitHub releases](https://github.com/uw-ssec/llmoxie/releases) list every
merged change. This file records what an operator or user has to know before
upgrading.

## Unreleased

### Upgrade notes

- **The project is renamed from LLMaven to LLMoxie**
  ([#271](https://github.com/uw-ssec/llmoxie/pull/271),
  [#272](https://github.com/uw-ssec/llmoxie/pull/272),
  [#274](https://github.com/uw-ssec/llmoxie/pull/274),
  [#275](https://github.com/uw-ssec/llmoxie/pull/275),
  [#276](https://github.com/uw-ssec/llmoxie/pull/276)). These old names keep
  working for this release with a deprecation warning, and will be removed in a
  later one:
  - The CLI command is `llmoxie`. `llmaven` still runs, with a warning.
  - Secrets are read from `LLMOXIE_SECRETS_*`. `LLMAVEN_SECRETS_*` values are
    still picked up with a warning; setting the same secret under both prefixes
    with different values is an error. Key Vault secret names don't change.
  - The default config files are `llmoxie-config.yaml` and
    `llmoxie-backup-config.yaml`. An existing `llmaven-*` file is still used,
    with a warning, when the new one is absent. `llmoxie infra init` writes the
    new name.
  - The Pixi development environment is `llmoxie`. `-e llmaven` still works.

  These changed with no fallback:
  - The Python package and distribution are `llmoxie`; `import llmaven` no
    longer works. `LLMavenConfig` is now `LLMoxieConfig`.

- **The Pixi `backup` task now reads `llmoxie-backup-config.yaml`**, with no
  fallback ([#276](https://github.com/uw-ssec/llmoxie/pull/276)). Rename
  `llmaven-backup-config.yaml` before running `pixi run -e backup backup`.
- **Local Docker container and network names changed**
  ([#276](https://github.com/uw-ssec/llmoxie/pull/276)): the compose containers
  are `llmoxie_*`, the network is `llmoxie-network`, and mounts are under
  `/opt/llmoxie/`. The volumes keep their `llmaven_*` names, so local data
  survives; anything that addresses a container or the network by name needs
  updating.
- Deployed Azure resources, the Postgres database and user, the Keycloak
  `llmaven-cli` client and the Pulumi project keep their `llmaven` names, so a
  deploy renames nothing.
- **The default images are now `ghcr.io/uw-ssec/llmoxie-*`**
  ([#265](https://github.com/uw-ssec/llmoxie/pull/265)). The `llmaven-*`
  packages stopped receiving builds at the rename. A config that leaves the
  MLflow, LiteLLM or backup job `image` unset now gets the `llmoxie-*` images,
  so the next deploy rolls out new revisions. A config that names the
  `llmaven-*` images, as one written by an earlier `llmoxie infra init` does,
  keeps the frozen pre-rename images until you change it. The `llmaven_api`
  block is gone; a config that still has it loads, and the block is ignored.
- **`pixi run -e llmoxie up` now also runs the console stack**
  ([#254](https://github.com/uw-ssec/llmoxie/pull/254)): Keycloak, Traefik, the
  knowledge hub, Mailpit, the console and their one-shot setup jobs, about
  eleven more containers. Traefik binds `127.0.0.1:8000`, so that port must be
  free. An existing `docker/.env` needs `OKF_HUB_MASTER_KEY_HEX`, or `up` fails;
  generate it with `openssl rand -hex 32` and keep it, since a new value can't
  read what the hub stored under the old one.
- **The backup image is rebuilt**
  ([#236](https://github.com/uw-ssec/llmoxie/issues/236)): it is based on
  `python:3.12-slim-trixie`, carries the PostgreSQL 16 and 17 clients from the
  PostgreSQL project's apt repository and runs the `pg_dump` whose major version
  equals the server's, runs as the non-root user `10001`, also accepts `s3://`
  destinations, hands the connection to `pg_dump` through `PG*` environment
  variables rather than its command line, and ships `restore_postgres.py` beside
  `backup_postgres.py`. The Container Apps backup job picks it up on the next
  deploy; run it once afterwards to confirm it still writes its dump.

### Added

- The LLMoxie console, Keycloak sign-in and the knowledge hub, each an optional
  part of the Azure deploy ([#240](https://github.com/uw-ssec/llmoxie/pull/240),
  [#246](https://github.com/uw-ssec/llmoxie/pull/246),
  [#252](https://github.com/uw-ssec/llmoxie/pull/252)).
- `llmoxie infra install-pulumi` installs the Pulumi CLI the infra commands
  drive, and `infra validate` checks for it
  ([#282](https://github.com/uw-ssec/llmoxie/pull/282)).
- The package declares its runtime dependencies, so a pip install of it gives a
  working CLI; `infra extract` needs the `data` extra and `infra loadtest` the
  `loadtest` extra ([#277](https://github.com/uw-ssec/llmoxie/pull/277)).
- Merges to `main` publish a dev build to TestPyPI, and releases publish to PyPI
  ([#279](https://github.com/uw-ssec/llmoxie/pull/279)).
- A documentation site at <https://llmoxie.readthedocs.io/en/latest/>
  ([#283](https://github.com/uw-ssec/llmoxie/pull/283)).
- A Helm chart, `charts/llmoxie` (stage 1), that installs LiteLLM, MLflow,
  PostgreSQL (bundled through CloudNativePG, or the site's own), Redis and
  object storage (bundled RustFS, or the site's own S3 or Azure Blob) with
  backups and restores on a plain Kubernetes cluster
  ([#236](https://github.com/uw-ssec/llmoxie/issues/236)). Its README lists what
  a cluster must already have and the Secrets it reads.

### Changed

- The locally built MLflow and LiteLLM images are named `llmoxie-mlflow:dev` and
  `llmoxie-litellm:dev` instead of `docker-mlflow` and `docker-litellm`
  ([#267](https://github.com/uw-ssec/llmoxie/pull/267)).
- The package version now comes from the git tag through hatch-vcs, so
  `llmoxie version` reports the release (for example `2026.12.0`) instead of a
  fixed `0.1.0`. Builds between tags report `YYYY.M.MICRO.devN`
  ([#213](https://github.com/uw-ssec/llmoxie/issues/213)).
- The LiteLLM image now carries the request and spend loggers (`adl_logger.py`,
  `spend_logger.py`) at `/app/llmoxie/` and is built from the repository root
  ([#236](https://github.com/uw-ssec/llmoxie/issues/236)). The Container Apps
  program still mounts its own copy beside its config.
- The request logger also writes to S3 when `LLMOXIE_LOG_BUCKET` is set, with
  its own `LLMOXIE_LOG_ENDPOINT_URL`, `LLMOXIE_LOG_REGION`,
  `LLMOXIE_LOG_ACCESS_KEY_ID` and `LLMOXIE_LOG_SECRET_ACCESS_KEY`; with only
  `AZURE_STORAGE_CONNECTION_STRING` set it writes to Azure Blob as before
  ([#236](https://github.com/uw-ssec/llmoxie/issues/236)).
- The MLflow image adds `boto3`, so the server can keep artifacts in an S3 store
  ([#236](https://github.com/uw-ssec/llmoxie/issues/236)).

## v2026.11.3

### Upgrade notes

- **Multi-replica configs now provision Azure Managed Redis automatically**
  ([#212](https://github.com/uw-ssec/llmoxie/pull/212)). When LiteLLM runs with
  `max_replicas` above 1, which every default and existing config does, the next
  `llmoxie infra deploy` creates an Azure Managed Redis cluster on a private
  endpoint (with a new `private-endpoints-subnet`, private DNS zone and three
  Key Vault secrets) and points LiteLLM at it, so rate limits and budgets are
  shared across replicas. This adds monthly cost. Setting `redis.enabled: false`
  with more than one replica is a config error; single-replica stacks can opt in
  with `redis.enabled: true`.

## Earlier releases

Releases up to v2026.11.7 predate this changelog; apart from the v2026.11.3 note
above, see their
[GitHub release notes](https://github.com/uw-ssec/llmoxie/releases).
