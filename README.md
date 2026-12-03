# LLMoxie

[![UW SSEC Project](https://img.shields.io/endpoint?url=https://uwssec.org/badges/uw-ssec.json&label=Project)](https://escience.washington.edu/software-engineering/ssec/)
[![BSD License](https://badgen.net/badge/license/BSD-3-Clause/blue)](https://github.com/uw-ssec/llmoxie/blob/main/LICENSE)
[![pre-commit.ci status](https://results.pre-commit.ci/badge/github/uw-ssec/llmoxie/main.svg)](https://results.pre-commit.ci/latest/github/uw-ssec/llmoxie/main)
[![CI](https://github.com/uw-ssec/llmoxie/actions/workflows/ci.yml/badge.svg)](https://github.com/uw-ssec/llmoxie/actions/workflows/ci.yml)

An open-source AI control plane developed under NSF NAIRR award
[#240292](https://nairrpilot.org/projects/awarded?_requestNumber=NAIRR240292) by
[UW SSEC](https://escience.washington.edu/software-engineering/ssec/) under
Schmidt Sciences
[Virtual Institutes for Scientific Software](https://www.schmidtsciences.org/viss/)
program.

LLMoxie provides open, transparent, and useful AI-based software for scientific
discovery by providing AI infrastructure that can be installed on cloud and HPC
systems to access large language models, observability features, and an
[agentic framework](https://github.com/uw-ssec/rse-plugins) for AI assisted
coding for Research Software Engineering.

## Overview

LLMoxie leverages CLI and Pulumi-based Infrastructure as Code configurations
into a single workflow. A local stack utilizing docker mirrors the cloud
architecture: the same databases, object storage, AI gateway, and experiment
tracking services run locally. AI harness that defines coding subagents and
skills are developed, now, as Claude Code RSE-Plugins on top of this
infrastructure.

Key Components

The architecture has three layers:

Layer 1 — Inference Engine: The inference engine is provided by each cloud
provider or HPC. Azure via Microsoft Foundry Models, AWS via Amazon Bedrock, and
GCP via Vertex AI. For local inference in HPC GPU nodes, users can utilize vLLM.
This is the compute layer.

Layer 2 — API Gateway (LiteLLM + MLFlow): A lightweight proxy that provides
unified access to the various models from the inference engine. It provides a
single OpenAI-compatible endpoint for all researchers, handling authentication,
rate limiting (RPM/TPM), per-user and per-team budgets, spend tracking, PII
masking via Microsoft Presidio, and request logging to PostgreSQL as well as
MLFlow. The MLFlow application allows for evaluations of AI Agents and
observability. This is the main control plane layer that llmoxie provides.

Layer 3 — [RSE-Plugins](https://github.com/uw-ssec/rse-plugins): Claude Code
plugins for domain-specific research workflows. This is the application
augmentation layer that emphasizes best research software engineering practices
including reproducibility, testing rigor, and adherence to Scientific Python
ecosystem conventions. RSE-Plugins provides specialized AI agents and reusable
knowledge modules organized in a Plugin → Agent → Skill hierarchy — covering
scientific Python development (packaging, pytest, pixi environments), scientific
domain application (astronomy, climate science, Earth science), structured AI
research workflows (/research, /plan, /implement, /validate), project management
and onboarding, and HoloViz visualization. Together these give Claude Code the
context needed to guide complex feature development through documented
decision-making phases while following community best practices.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Layer 3 — RSE-Plugins (Application)                            │
│  Claude Code agents & skills for research workflows             │
│  /research → /plan → /implement → /validate                    │
├─────────────────────────────────────────────────────────────────┤
│  Layer 2 — API Gateway (Control Plane)                          │
│  LiteLLM (unified endpoint, auth, budgets, spend tracking)     │
│  MLflow (experiment tracking, agent evaluation, observability) │
│  PostgreSQL (request logs, metadata) · Blob (artifacts)        │
├─────────────────────────────────────────────────────────────────┤
│  Layer 1 — Inference Engine (Compute)                           │
│  Azure Foundry Models · AWS Bedrock · GCP Vertex AI · vLLM    │
└─────────────────────────────────────────────────────────────────┘

         CLI (Typer)                    Docker Compose
    llmoxie infra [init|               (local dev stack)
     validate|deploy]        mirrors
                            ←──────→   PostgreSQL:5432
    deployment/                        MLflow:8080
    infrastructure/                    LiteLLM:4000
      (Pulumi → Azure)                Azurite:10000
```

## Quick Start

### Prerequisites

- [Pixi](https://pixi.sh) package manager
- Docker and Docker Compose
- Azure CLI (for infrastructure deployment)
- Pulumi CLI (for infrastructure deployment): run
  `llmoxie infra install-pulumi`, or `pixi run -e llmoxie install-pulumi` in the
  dev environment

### Installation

```bash
git clone https://github.com/uw-ssec/llmoxie.git
cd llmoxie
pixi install
```

### Start Local Services

The Docker Compose stack provides a full local development environment:

```bash
# Copy and configure environment variables
cp docker/.env.example docker/.env
# Edit docker/.env with your API keys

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

Coming from a RAG-era or MinIO-era checkout?
[Upgrading an existing checkout](https://llmoxie.readthedocs.io/en/latest/upgrading/)
has the steps for each.

## Docker Services

The local stack runs PostgreSQL, MLflow, Azurite (blob storage) and LiteLLM on a
shared bridge network. The services, ports, startup order and UIs are in
[Local stack](https://llmoxie.readthedocs.io/en/latest/local-stack/)
(`docker/README.md`).

## CLI Reference

LLMoxie provides a CLI built with Typer:

```bash
llmoxie version                           # Show version

# Infrastructure commands
llmoxie infra init --environment dev      # Generate llmoxie-config.yaml
llmoxie infra validate --config llmoxie-config.yaml  # Validate config + cost estimate
llmoxie infra deploy --preview            # Dry run (may still create the resource group and state storage)
llmoxie infra deploy --yes                # Deploy to Azure
llmoxie infra status                      # View deployment status
llmoxie infra extract --from 2026-01-01 --to 2026-01-31  # Logs/traces to a JSONL zip
llmoxie infra destroy --yes               # Tear down resources

# Backup storage commands
llmoxie backup-infra deploy --yes         # Deploy the backup storage infrastructure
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
# Run tests
pixi shell -e llmoxie
pytest

# Run pre-commit hooks
pre-commit run --all-files

# Docker lifecycle
pixi run -e llmoxie up        # Start services
pixi run -e llmoxie down      # Stop services
pixi run -e llmoxie clean     # Stop + delete all data volumes
```

## Contributing

Contributions are welcome! Please fork the repository, create a feature branch,
and submit a pull request.

See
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

- [RSE-Plugins](https://github.com/uw-ssec/rse-plugins) - Claude Code plugins
  for research software engineering workflows
- [AGENTS.md](https://github.com/uw-ssec/llmoxie/blob/main/AGENTS.md) -
  Technical reference for developers and AI assistants
- [GitHub Issues](https://github.com/uw-ssec/llmoxie/issues)
- [SSEC Tutorials](https://github.com/uw-ssec/tutorials)
