---
type: Fact
title: Running the core gateway on one shared host with Compose
description: "On Compose 2.16 an override can't narrow upstream's all-interface ports, so a standalone file binds to 127.0.0.1 for SSH tunnels; drop container_name on a shared daemon, and remember MLflow has no login and the docker group is root."
tags: [docker, compose, deployment, security, self-hosted]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:28:01Z" }
status: stable
---

**Status at 31e7c10:** observed 2026-11-30 to 2026-12-01 while running the core gateway (Postgres, Azurite, MLflow, LiteLLM) on one shared Linux server with Docker 23.0.1 and Compose v2.16.0, reached only through SSH tunnels.

- **A standalone compose file, not an override.** Compose 2.16 merges `ports` lists from an override file with the base file's, so an override can't narrow upstream's bindings, which publish Postgres, MLflow, Azurite and LiteLLM on all interfaces. The resetting tags (`!reset`, `!override`) need a newer Compose (believed 2.24 or later; not checked against the release notes). The deployment copied the core services from `docker/docker-compose.yml` into its own file.
- **Shared Docker daemon:** upstream fixes `container_name` (`llmaven_db`, `llmaven_mlflow`, ...). Leave it out and let Compose name containers and volumes by project, so they can't collide with other users' containers.
- **Tunnel-only:** publishing only `127.0.0.1:4000` (LiteLLM) and `127.0.0.1:${MLFLOW_PORT}` (MLflow) keeps them off the network, but every user logged in to the same machine can still reach them. LiteLLM needs a key; MLflow has no login, so anyone on the machine can read logged prompts there.
- **Docker group membership is root-equivalent on the host.** Whoever runs the stack, and anything with the Docker socket, effectively has root, so a socket-mounted service is a host-level decision.
- **Databases:** `create_service_dbs.sql` makes `litellm_db`, `mlflow_db`, `console_db` and `okf_hub` next to `POSTGRES_DB`; LiteLLM's tables (`LiteLLM_SpendLogs` and the rest) are in `litellm_db`.
- Without Keycloak, the LiteLLM UI signs in with the master key; hand out virtual keys, not the master key.

**Sources:** `docker/docker-compose.yml`, `docker/create_service_dbs.sql`, `docker/config.yaml`

# Related Concepts
- [docker/docker-compose.yml runs the console and everything it needs, as a stopgap until the Helm chart](../decisions/local-console-stack-in-compose.md): The upstream compose file the core services were copied from
- [Serving an OKF bundle through LiteLLM as a stdio MCP server](litellm-mcp-stdio-servers.md): MCP served on the same single-host deployment
