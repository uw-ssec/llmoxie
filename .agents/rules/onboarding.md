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

## Devcontainer

[`.devcontainer/`](../../.devcontainer/) defines a CPU-only Ubuntu 24.04
container for VS Code or GitHub Codespaces. It comes with Pixi and the Docker
CLI, runs `pixi install -e llmoxie` and installs the pre-commit hooks when it is
created, and mounts the host's Docker socket so the local stack can be started
from inside it. It forwards ports 4000, 8000 and 8080.

## Local Services

```bash
# Create the local env file (gitignored) and fill in API keys
cp docker/.env.example docker/.env
# Generate the two required keys; without them the stack does not start
echo "LITELLM_MASTER_KEY=sk-$(openssl rand -hex 32)" >> docker/.env
echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> docker/.env

pixi run -e llmoxie up       # start the stack (docker/README.md lists the services)
pixi run -e llmoxie status   # check the containers
pixi run -e llmoxie down     # stop them (keeps data)
```

Service URLs: the console <http://console.localhost:8000> (sign in as `alice` /
`alice123`), LiteLLM <http://localhost:4000>, MLflow <http://localhost:8080>.

## Where to Go Next

- [`CONTRIBUTING.md`](../../CONTRIBUTING.md) — the human contributor workflow
- [repository-map.md](repository-map.md) — what lives where
- [infrastructure.md](infrastructure.md) — Azure deployment (needs `az login`
  and a `llmoxie-config.yaml`)
