# Upgrading an existing checkout

Steps for moving a local checkout across a change to the stack.

## Upgrading from a RAG-era checkout

The agentic RAG system now lives in
[uw-ssec/llmoxie-rag](https://github.com/uw-ssec/llmoxie-rag):
`llmaven agentic ...` is now `llmoxie-rag ...` there. Run this once to clear an
old `llmaven_qdrant` container:

```bash
pixi run -e llmoxie docker-compose -f docker/docker-compose.yml down --remove-orphans
```

## Upgrading from a MinIO-era checkout

The local stack no longer runs MinIO. New MLflow artifacts go to the `mlflow`
container in Azurite, which keeps its data in the `llmaven_azurite_data` volume.
No volumes are deleted, so your old MinIO data stays on disk.

Your existing `docker/.env` still points MLflow at `s3://mlflow/`, and
`pixi run -e llmoxie up` does not rebuild images. Until you update both, even
new experiments get an `s3://` location that MLflow can no longer write to.
Follow the ordered steps in
[Upgrading from MinIO](local-stack.md#upgrading-from-minio): update `.env`,
rebuild MLflow, create a new experiment and point LiteLLM at it. Experiments
created before the switch, including `Default`, keep their old `s3://` location.

## Upgrading across the LLMaven to LLMoxie rename

The project, its package and its CLI are now `llmoxie`. In a checkout:

- Install and run in the `llmoxie` environment: `pixi install -e llmoxie`, then
  `pixi run -e llmoxie <task>`. `-e llmaven` still works for this release.
- Rename `llmaven-config.yaml` to `llmoxie-config.yaml` and
  `llmaven-backup-config.yaml` to `llmoxie-backup-config.yaml`. The CLI still
  reads an old file, with a warning, when the new one is absent, but the
  `backup` Pixi task reads only the new name.
- Rename `LLMAVEN_SECRETS_*` variables to `LLMOXIE_SECRETS_*`. The old prefix
  still works, with a warning.
- The local containers are now `llmoxie_*` and the network is `llmoxie-network`.
  The volumes keep their `llmaven_*` names, so local data stays; update anything
  that addresses a container or the network by name.

The full list, including what changed with no fallback, is under **Upgrade
notes** in the
[changelog](https://github.com/uw-ssec/llmoxie/blob/main/CHANGELOG.md).

## Upgrading to the local console stack

`pixi run -e llmoxie up` now also starts the console, Keycloak, the knowledge
hub, Traefik and Mailpit (see
[The Console Stack](local-stack.md#the-console-stack)). Before you run it on an
existing checkout:

- Add `OKF_HUB_MASTER_KEY_HEX` to `docker/.env`. Compose refuses to start
  without it. Set it once and keep it: a new value can't read what the hub
  stored under the old one.

  ```bash
  echo "OKF_HUB_MASTER_KEY_HEX=$(openssl rand -hex 32)" >> docker/.env
  ```

- Make sure `127.0.0.1:8000` is free: Traefik binds it for every browser address
  of the stack.
