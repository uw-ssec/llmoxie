---
type: Architecture
title: "LiteLLM's config and logger are mounted at deploy time on Container Apps; the Helm chart's image carries the logger"
description: "On Container Apps both are inline secrets mounted together because LiteLLM finds callbacks beside its config; the chart's LiteLLM image carries the loggers at /app/llmoxie/ with config.yaml mounted beside them; the logger writes S3 when LLMOXIE_LOG_BUCKET is set, else Azure Blob."
tags: [litellm, container-apps, config]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T09:34:29Z" }
status: stable
code_refs: [src/llmoxie/infrastructure/resources/helpers.py, src/llmoxie/infrastructure/resources/adl_logger.py, docker/config.yaml, docker/dockerfiles/litellm.dockerfile, charts/llmoxie/templates/litellm/deployment.yaml, charts/llmoxie/templates/litellm/configmap.yaml]
sources:
  - resource: "PRs #40, #121, #123, #170, #212"
  - resource: src/llmoxie/infrastructure/resources/helpers.py
  - resource: src/llmoxie/infrastructure/resources/container_apps.py
---

**Status at e248584:** implemented. Since 2026-12-03 this holds for the Container Apps program only; the Helm chart's path is in its own section below.

The LiteLLM config and `adl_logger.py` don't ship in the image (#40). `create_litellm_app` reads both at deploy time and stores them as inline Container App secrets, mounted together at `/app/config/`, because LiteLLM only looks for custom callback modules in the same directory as its config (#123). Compose bind-mounts the same logger from `src/`.

Consequences:

- `src/llmoxie/infrastructure/resources/adl_logger.py` runs inside the LiteLLM image, where the `llmaven` package isn't installed, so it can only import what `litellm.dockerfile` provides (inferred).
- Changing it needs a deploy, not an image build.
- A change to these files alone reaches running containers only when a new revision rolls. By default `REFRESH_TRIGGER` forces one. A pinned `litellm.refresh_trigger` needs a bump, and a set `revision_suffix` must change with any template change.
- `apply_redis_router_settings` edits only the mounted copy, so `docker/config.yaml` isn't the whole deployed config.
- `AdlLogger` writes to S3 when `LLMOXIE_LOG_BUCKET` is set and to Azure Blob otherwise. Constructing it raises when neither `LLMOXIE_LOG_BUCKET` nor `AZURE_STORAGE_CONNECTION_STRING` is set, so a stack mounting it with neither fails at startup. Container Apps sets only `AZURE_STORAGE_CONNECTION_STRING`, and that still works.

## The Helm chart (stage 1, 2026-12-03)

- The LiteLLM image now carries the loggers: `docker/dockerfiles/litellm.dockerfile` copies `adl_logger.py` and `spend_logger.py` to `/app/llmoxie/`. The Container Apps program still mounts its own copy beside its config at `/app/config/`.
- The chart mounts its rendered `config.yaml` from the ConfigMap `<fullname>-litellm-config` at `/app/llmoxie/config.yaml` with `subPath`, beside the loggers, for the same reason: LiteLLM loads callback modules only from the config file's directory. A `subPath` mount never sees a ConfigMap change, so the pod template carries a `checksum/config` annotation that rolls the pods when the config changes.
- The file keeps the name `adl_logger.py` and the callback path `adl_logger.proxy_handler_instance`, because deployed LiteLLM configs name it.
- A change to the loggers in the chart path needs an image build, not only an upgrade.
- On S3 the logger reads its own variables, never the standard `AWS_*` ones, which in the LiteLLM process belong to model providers such as Bedrock (codex review, 2026-12-04): `LLMOXIE_LOG_BUCKET`, `LLMOXIE_LOG_ENDPOINT_URL`, `LLMOXIE_LOG_REGION`, `LLMOXIE_LOG_ACCESS_KEY_ID` and `LLMOXIE_LOG_SECRET_ACCESS_KEY`. Each one unset is left to boto3's own chain, so a pod identity on AWS still works.

**Sources:** PRs #40, #121, #123, #170, #212; src/llmoxie/infrastructure/resources/helpers.py; src/llmoxie/infrastructure/resources/container_apps.py; commits bf452a7 and 9771388; docker/dockerfiles/litellm.dockerfile; charts/llmoxie/templates/litellm/

# Related Concepts
- [Making a deploy a true no-op: revisions, probes and the preview gate](../decisions/no-op-deploy-controls.md): Revision controls that decide when a config change takes effect
