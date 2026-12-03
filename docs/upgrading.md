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
[docker/README.md](https://github.com/uw-ssec/llmoxie/blob/main/docker/README.md#upgrading-from-minio):
update `.env`, rebuild MLflow, create a new experiment and point LiteLLM at it.
Experiments created before the switch, including `Default`, keep their old
`s3://` location.
