# Repository Map

**Load when:** you need to know what this repository is, where a file lives, or
how it is built and deployed.

## Repository Overview

**LLMoxie** (formerly **LLMaven**; the GitHub repository is `uw-ssec/llmoxie`
and the package, CLI, and Pixi environment are `llmoxie`) is an open-source AI
control plane from UW SSEC. It packages AI infrastructure that can be installed
on cloud and HPC systems:

- **Layer 1 — Inference engine:** provided by the cloud or HPC (Azure Foundry
  Models, AWS Bedrock, GCP Vertex AI, vLLM).
- **Layer 2 — API gateway (this repo's core):** LiteLLM for a single
  OpenAI-compatible endpoint with auth, budgets, and spend tracking; MLflow for
  tracking and agent evaluation; PostgreSQL and object storage behind them.
  Around them this repo deploys the console (`services/console/`), where
  organizations manage their own teams, models and API keys on the shared
  gateway; Keycloak for sign-in to the console, LiteLLM's UI and MLflow; a
  Traefik edge that routes each hostname; and the knowledge hub
  ([uw-ssec/okf-hub](https://github.com/uw-ssec/okf-hub)), reached as MCP tools
  through LiteLLM.
- **Layer 3 — savvy:** Claude Code plugins, developed in
  [uw-ssec/savvy](https://github.com/uw-ssec/savvy), not here.

**Repository Stats:**

- **Type:** Python package (`src/` layout, hatchling) plus deployment code
- **Language:** Python 3.12 (`requires-python = ">=3.12"`)
- **CLI:** `llmoxie` (Typer, `src/llmoxie/cli.py`)
- **Infrastructure:** Pulumi Automation API targeting Azure
- **Package manager:** Pixi (see [pixi-environments.md](pixi-environments.md))

## Project Structure & Key Files

```
.
├── .agents/
│   ├── rules/                   # On-demand rules and domain guides referenced by AGENTS.md
│   └── skills/                  # User-invocable skills (/commit, /verify, ...)
├── .claude/
│   └── skills -> ../.agents/skills  # Symlink so Claude Code discovers the skills
├── .cursorrules -> AGENTS.md    # Cursor reads the same entry point
├── .devcontainer/               # Dev container (devcontainer.json, Dockerfile)
├── .github/
│   ├── copilot-instructions.md -> ../AGENTS.md  # Copilot reads the same entry point
│   ├── ISSUE_TEMPLATE/          # Bug report and feature request forms
│   ├── pull_request_template.md # PR template (includes AI disclosure)
│   └── workflows/               # ci, build-services, docs, publish, check-links, zizmor; see README.md there
├── charts/llmoxie/              # Helm chart (stage 1); see its README.md
├── docker/
│   ├── docker-compose.yml       # Local stack mirroring the cloud architecture
│   ├── config.yaml              # LiteLLM config for the local stack
│   ├── dockerfiles/             # litellm, mlflow, backup, keycloak images
│   ├── keycloak/                # Local Keycloak realm
│   ├── traefik/                 # Local edge routes (dynamic.yml)
│   └── .env.example             # Copy to docker/.env (gitignored)
├── docs/                        # Docs site pages (Zensical); docs/superpowers/ holds working notes, not site pages
├── knowledge/                   # OKF project memory, managed by the okf CLI
├── scripts/                     # Postgres backup/export helpers
│   ├── restore_postgres.py      # pg_dump restore, run by the backup image (the chart's restore Job)
│   └── k3s/                     # The two-cluster local k3d stack the chart is proven on (k3s-* tasks)
├── services/
│   └── console/                 # The console: its own Pixi workspace, image, front end and end-to-end tests
├── src/llmoxie/
│   ├── cli.py                   # Typer CLI: version, infra, backup-infra
│   ├── data/                    # Readers that flatten LiteLLM request logs, and session grouping
│   ├── deployment/              # `llmoxie infra` and `backup-infra` command logic
│   ├── infrastructure/          # Pulumi resources for Azure
│   └── infrastructure_backup/   # Pulumi program for the backup stack
├── tests/                       # pytest suite: data/, infrastructure/ (with golden fixtures), version and platform-scope guards
│   ├── chart/                   # Helm chart render tests (helm template) and the chart's scripts against stubs
│   ├── cluster/                 # The chart on a live cluster, and drills/; skipped unless LLMOXIE_CLUSTER_TESTS=1
│   └── test_backup_postgres.py  # The backup and restore scripts, fsspec stubbed
├── tools/release_version.py     # CalVer version helper for publish.yml
├── pixi.toml / pixi.lock        # Environments, tasks, and lock file (don't hand-edit the lock)
├── pyproject.toml               # Package metadata, extras (test, loadtest, data)
├── zensical.toml                # Docs site config
├── .readthedocs.yaml            # Read the Docs build of the docs site
├── lychee.toml                  # External link check config (check-links.yml)
├── AGENTS.md                    # Entry point for AI assistants
├── AI_POLICY.md                 # AI-assistance disclosure policy (Assisted-by trailer)
├── CHANGELOG.md                 # Release notes (CalVer)
├── CLAUDE.md                    # Points Claude Code at AGENTS.md (@AGENTS.md)
├── CONTRIBUTING.md              # Human contributor guide
├── DESIGN.md                    # The console's design system
└── PRODUCT.md                   # The console's product record
```

## Local Stack

`pixi run -e llmoxie up` starts `docker/docker-compose.yml`: PostgreSQL (5432),
MLflow (8080), Azurite blob storage (10000, which also holds MLflow artifacts)
and LiteLLM (4000), plus Keycloak, the console (`console-web`, `console-broker`
and its one-shot jobs), the knowledge hub, Mailpit, two oauth2-proxy sign-in
gates, and a Traefik edge on `127.0.0.1:8000` that serves them at
`*.localhost:8000` hostnames (the console at <http://console.localhost:8000>).
`docker/README.md` lists every service. It reads `docker/.env`, created from
`docker/.env.example`; `LITELLM_MASTER_KEY` and `OKF_HUB_MASTER_KEY_HEX` must be
generated into it first (the commands are in `.env.example`), or the stack does
not start. `pixi run -e llmoxie console-test` runs the console's end-to-end
suite against the running stack. `pixi run -e llmoxie clean` runs
`docker-compose down -v` and **deletes the stack's data** — ask first.

## Deployment

- `llmoxie infra init|validate|install-pulumi|deploy|status|refresh|cancel|destroy`
  drives Pulumi against Azure; `infra keycloak-users`, `extract` and `loadtest`
  work against a deployed stack. Configuration lives in `llmoxie-config*.yaml`,
  which is gitignored and holds secrets. See
  [infrastructure.md](infrastructure.md).
- `llmoxie backup-infra deploy|output` manages the separate backup storage stack
  (`src/llmoxie/infrastructure_backup/`), configured in the gitignored
  `llmoxie-backup-config*.yaml`.
- `.github/workflows/build-services.yml` builds the mlflow, litellm, backup,
  keycloak and console images and pushes them to GHCR on pushes to `main` that
  touch `docker/**`, `services/console/**`, `scripts/backup_postgres.py`,
  `scripts/restore_postgres.py`, the two request loggers in
  `src/llmoxie/infrastructure/resources/` or the workflow file itself, on
  published releases, and on manual runs.
- `deploy` and `destroy` change real cloud resources. Even `deploy --preview`
  can create the resource group and Pulumi state storage first, so get explicit
  human approval before running any of them.
- Real environment configs (Azure dev/prod, UW HYAK) live in the private
  `uw-ssec/llmaven-deploy` repository, not here.

## CI

Six workflows live in `.github/workflows/`; its `README.md` describes each.

- `ci.yml` runs on pushes to `main` and `feature/**`, on PRs to `main`, and on
  manual runs, on Blacksmith Ubuntu runners. Its jobs: `test-linux`
  (`pytest tests/`, the full suite, in the `llmoxie` environment), `pre-commit`
  (`pre-commit-all`), `console-e2e` (builds and starts the Docker stack, then
  runs the console's end-to-end suite), `k3s-bundled` and `k3s-site` (install
  the Helm chart on the k3d local stack and run `tests/cluster/`; the bundled
  job then runs both restore drills), and `summary`, which fails the run unless
  all five succeeded.
- `docs.yml` builds the docs site (`pixi run -e docs docs-build`, strict) on PRs
  to `main`, pushes to `main`, and manual runs; Read the Docs publishes it.
- `build-services.yml` builds and pushes the service images (see Deployment).
- `publish.yml` builds the sdist and wheel; a push to `main` publishes a dev
  build to TestPyPI, and a published, non-pre-release GitHub Release publishes
  to PyPI, both through trusted publishing.
- `check-links.yml` checks external URLs in Markdown with lychee on pushes to
  `main` that touch Markdown, weekly, and on manual runs; never on PRs.
- `zizmor.yml` lints workflow files for security problems on PRs and pushes to
  `main` that touch `.github/workflows/`.
