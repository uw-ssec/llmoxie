# Onboarding

**Load when:** setting up this repository for the first time, or helping a new
contributor get started.

## First-Time Setup

```bash
# Install the development environment
pixi install -e llmoxie

# Install the git hooks
pixi run -e llmoxie pre-commit-install

# Confirm the CLI is on the path
pixi run -e llmoxie llmoxie version
```

## Local Services

```bash
# Create the local env file (gitignored) and fill in API keys
cp docker/.env.example docker/.env

pixi run -e llmoxie up       # start PostgreSQL, MLflow, Azurite, LiteLLM
pixi run -e llmoxie status   # check the containers
pixi run -e llmoxie down     # stop them (keeps data)
```

Service URLs: LiteLLM <http://localhost:4000>, MLflow <http://localhost:8080>.

## Where to Go Next

- [`CONTRIBUTING.md`](../../CONTRIBUTING.md) — the human contributor workflow
- [repository-map.md](repository-map.md) — what lives where
- [infrastructure.md](infrastructure.md) — Azure deployment (needs `az login`
  and a `llmoxie-config.yaml`)
