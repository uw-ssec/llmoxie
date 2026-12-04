# LLMoxie

[![UW SSEC Project](https://img.shields.io/endpoint?url=https://uwssec.org/badges/uw-ssec.json&label=Project)](https://escience.washington.edu/software-engineering/ssec/)
[![BSD License](https://badgen.net/badge/license/BSD-3-Clause/blue)](https://github.com/uw-ssec/llmoxie/blob/main/LICENSE)
[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/uw-ssec/llmoxie/main.svg)](https://results.pre-commit.ci/latest/github/uw-ssec/llmoxie/main)
[![CI](https://github.com/uw-ssec/llmoxie/actions/workflows/ci.yml/badge.svg)](https://github.com/uw-ssec/llmoxie/actions/workflows/ci.yml)
[![Documentation](https://readthedocs.org/projects/llmoxie/badge/?version=latest)](https://llmoxie.readthedocs.io/en/latest/)

An open-source AI control plane developed under NSF NAIRR award
[#240292](https://nairrpilot.org/projects/awarded?_requestNumber=NAIRR240292) by
[UW SSEC](https://escience.washington.edu/software-engineering/ssec/) under
Schmidt Sciences
[Virtual Institutes for Scientific Software](https://www.schmidtsciences.org/viss/)
program.

LLMoxie provides open, transparent, and useful AI-based software for scientific
discovery by providing AI infrastructure that can be installed on cloud and HPC
systems to access large language models, observability features, and an
[agentic framework](https://github.com/uw-ssec/savvy) for AI assisted coding for
Research Software Engineering.

## Overview

LLMoxie combines a CLI and Pulumi-based Infrastructure as Code configurations
into a single workflow. A local Docker stack mirrors the cloud architecture: the
same databases, object storage, AI gateway, and experiment tracking services run
locally. The AI harness that defines coding subagents and skills is now
developed as the savvy Claude Code plugins, on top of this infrastructure.

Around the gateway, LLMoxie adds a web console, where organizations manage their
own models, teams and API keys without touching LiteLLM itself; a knowledge hub
that gives each organization a knowledge base, reached as MCP tools through the
gateway; and Keycloak sign-in in front of the console, the LiteLLM UI and
MLflow. Each is optional in the Azure deploy and runs in the local stack. See
[Console](https://llmoxie.readthedocs.io/en/latest/console/),
[Local stack](https://llmoxie.readthedocs.io/en/latest/local-stack/) and
[Azure deployment](https://llmoxie.readthedocs.io/en/latest/azure-deployment/).

Key Components

The architecture has three layers:

Layer 1 — Inference Engine: The models come from any provider LiteLLM supports,
such as Microsoft Foundry Models on Azure, Amazon Bedrock, GCP Vertex AI, or
vLLM on HPC GPU nodes. The Infrastructure as Code in this repository deploys to
Azure. This is the compute layer.

Layer 2 — API Gateway (LiteLLM + MLflow): A lightweight proxy that provides
unified access to the various models from the inference engine. It provides a
single OpenAI-compatible endpoint for all researchers, handling authentication,
rate limiting (RPM/TPM), per-user and per-team budgets, spend tracking, and
request logging to PostgreSQL as well as MLflow. The MLflow application allows
for evaluations of AI agents and observability. This is the main control plane
layer that llmoxie provides.

Layer 3 — [savvy](https://github.com/uw-ssec/savvy): Claude Code plugins for
domain-specific research workflows. This is the application augmentation layer
that emphasizes best research software engineering practices including
reproducibility, testing rigor, and adherence to Scientific Python ecosystem
conventions. savvy provides specialized AI agents and reusable knowledge modules
organized in a Plugin → Agent → Skill hierarchy — covering scientific Python
development (packaging, pytest, pixi environments), scientific domain
application (astronomy, climate science, Earth science), structured AI research
workflows (/research, /plan, /implement, /validate), project management and
onboarding, and HoloViz visualization. Together these give Claude Code the
context needed to guide complex feature development through documented
decision-making phases while following community best practices.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 3 — savvy (Application)                                  │
│  Claude Code agents & skills for research workflows             │
│  /research → /plan → /implement → /validate                    │
├─────────────────────────────────────────────────────────────────┤
│  Layer 2 — API Gateway (Control Plane)                          │
│  LiteLLM (unified endpoint, auth, budgets, spend tracking)     │
│  MLflow (experiment tracking, agent evaluation, observability) │
│  PostgreSQL (request logs, metadata) · Blob (artifacts)        │
├─────────────────────────────────────────────────────────────────┤
│  Layer 1 — Inference Engine (Compute)                           │
│  Any LiteLLM provider: Azure Foundry Models, AWS Bedrock,       │
│  GCP Vertex AI, vLLM (the IaC here deploys to Azure)            │
└─────────────────────────────────────────────────────────────────┘

         CLI (Typer)                    Docker Compose
    llmoxie infra [init|               (local dev stack)
     validate|deploy]        mirrors
                            ←──────→   PostgreSQL:5432
    src/llmoxie/                       MLflow:8080
      deployment/                      LiteLLM:4000
      infrastructure/                  Azurite:10000
      (Pulumi → Azure)                 Traefik:8000 → console,
                                         Keycloak, sign-in, Mailpit
                                       Knowledge hub (via LiteLLM)
```

## Quick Start

### Prerequisites

- [Pixi](https://pixi.sh) package manager
- Docker and Docker Compose
- Azure CLI (for infrastructure deployment)
- Pulumi CLI (for infrastructure deployment): run
  `llmoxie infra install-pulumi`, or `pixi run -e llmoxie install-pulumi` in the
  dev environment

### Install the CLI

The `llmoxie` package needs Python 3.12 or later. It is not on PyPI yet: the
first release publishes it there, through
[`publish.yml`](https://github.com/uw-ssec/llmoxie/blob/main/.github/workflows/publish.yml),
and from then on `pip install llmoxie` installs the CLI. Until then, merges to
`main` publish dev builds to [TestPyPI](https://test.pypi.org/p/llmoxie):

```bash
pip install --pre --index-url https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ llmoxie
llmoxie infra install-pulumi   # the Pulumi CLI that the infra commands drive
```

`llmoxie infra extract` needs the `data` extra and `llmoxie infra loadtest` the
`loadtest` extra, for example `llmoxie[data]`.

### Installation

To work on LLMoxie or run the local stack, clone the repository and install the
`llmoxie` development environment:

```bash
git clone https://github.com/uw-ssec/llmoxie.git
cd llmoxie
pixi install -e llmoxie
```

### Start Local Services

The Docker Compose stack provides a full local development environment:

```bash
# Copy and configure environment variables
cp docker/.env.example docker/.env
# Edit docker/.env with your API keys, then generate the two required keys
echo "LITELLM_MASTER_KEY=sk-$(openssl rand -hex 32)" >> docker/.env
echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> docker/.env

# Start all services
pixi run -e llmoxie up

# Check service status
pixi run -e llmoxie status

# View logs
pixi run -e llmoxie logs

# Stop services
pixi run -e llmoxie down
```

### Upgrading an existing checkout

Coming from a RAG-era or MinIO-era checkout, from before the LLMaven to LLMoxie
rename, or from before the console joined the local stack?
[Upgrading an existing checkout](https://llmoxie.readthedocs.io/en/latest/upgrading/)
has the steps for each.

## Docker Services

The local stack runs PostgreSQL, MLflow, Azurite (blob storage) and LiteLLM on a
shared bridge network, plus the console stack: the console, Keycloak, the
knowledge hub, Mailpit, sign-in proxies and one-shot setup jobs. Browsers reach
the stack through Traefik on `127.0.0.1:8000`, for example
http://console.localhost:8000. The services, ports, startup order and UIs are in
[Local stack](https://llmoxie.readthedocs.io/en/latest/local-stack/)
(`docker/README.md`).

## CLI Reference

LLMoxie provides a CLI built with Typer. Run any command with `--help` for its
options.

```bash
llmoxie version                  # Show the version

# Infrastructure commands
llmoxie infra init               # Generate llmoxie-config.yaml
llmoxie infra validate           # Validate the config and estimate cost
llmoxie infra install-pulumi     # Install the Pulumi CLI the infra commands drive
llmoxie infra deploy             # Deploy to Azure (--preview is a dry run, but may still create the resource group and state storage)
llmoxie infra status             # Show deployment status and outputs
llmoxie infra refresh            # Refresh stack state from the cloud resources
llmoxie infra cancel             # Cancel an in-progress stack operation
llmoxie infra destroy            # Tear down resources
# Create Keycloak accounts for invitees from a CSV
llmoxie infra keycloak-users --csv <invitees.csv> --out <passwords.csv>
# Logs/traces to a JSONL zip (data extra)
llmoxie infra extract --from 2026-01-01 --to 2026-01-31
# Load test LiteLLM with historical requests (loadtest extra)
llmoxie infra loadtest <requests.jsonl> --model <model>

# Backup storage commands
llmoxie backup-infra deploy      # Deploy the backup storage infrastructure
llmoxie backup-infra output --name <key>  # Print a backup stack output value
```

## Azure Infrastructure Deployment

The local Docker services map to Azure managed equivalents (PostgreSQL Flexible
Server, Blob Storage, Container Apps), deployed with the Pulumi Automation API.
`llmoxie infra init`, then `validate`, then `deploy --preview` and
`deploy --yes`. See
[Azure deployment](https://llmoxie.readthedocs.io/en/latest/azure-deployment/)
for the workflow and every resource created, and
[Restricting LiteLLM admin routes](https://llmoxie.readthedocs.io/en/latest/litellm-admin-routes/)
for the optional Traefik edge.

## Development

```bash
# Run every check that gates a commit or PR: pre-commit, okf validate, tests
pixi run -e llmoxie verify

# Run only the tests
pixi run -e llmoxie test

# Docker lifecycle
pixi run -e llmoxie up        # Start services
pixi run -e llmoxie down      # Stop services
pixi run -e llmoxie clean     # Stop + delete all data volumes
```

## Contributing

Contributions are welcome! Please fork the repository, create a feature branch,
and submit a pull request; run `pixi run -e llmoxie verify` before you open it.

See
[CONTRIBUTING.md](https://github.com/uw-ssec/llmoxie/blob/main/CONTRIBUTING.md)
for the workflow,
[AI_POLICY.md](https://github.com/uw-ssec/llmoxie/blob/main/AI_POLICY.md) if you
use AI assistance, and
[CODE_OF_CONDUCT.md](https://github.com/uw-ssec/llmoxie/blob/main/CODE_OF_CONDUCT.md)
for community guidelines.

## License

BSD License - see
[LICENSE](https://github.com/uw-ssec/llmoxie/blob/main/LICENSE) for details.

## Acknowledgments

- [University of Washington Scientific Software Engineering Center (SSEC)](https://escience.washington.edu/software-engineering/ssec/)
- [NSF National Artificial Intelligence Research Resource (NAIRR)](https://nairrpilot.org/)
  — Award
  [#240292](https://nairrpilot.org/projects/awarded?_requestNumber=NAIRR240292)
- [Schmidt Sciences Virtual Institutes for Scientific Software (VISS)](https://www.schmidtsciences.org/viss/)

## Additional Resources

- [savvy](https://github.com/uw-ssec/savvy) - Claude Code plugins for research
  software engineering workflows
- [AGENTS.md](https://github.com/uw-ssec/llmoxie/blob/main/AGENTS.md) - Entry
  point for AI assistants; the detailed rules are under
  [`.agents/rules/`](https://github.com/uw-ssec/llmoxie/tree/main/.agents/rules)
- [GitHub Issues](https://github.com/uw-ssec/llmoxie/issues)
- [SSEC Tutorials](https://github.com/uw-ssec/tutorials)
