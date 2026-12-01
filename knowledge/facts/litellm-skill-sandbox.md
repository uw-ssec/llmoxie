---
type: Fact
title: Running LiteLLM skill code in a Docker-in-Docker sandbox
description: "llm-sandbox needs the docker SDK, which the fork image lacks; a privileged dind service keeps skill containers off the host daemon, and dind's own TLS CA is rejected by Python 3.13, so certificates are made with openssl."
tags: [litellm, skills, docker, sandbox, security]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:28:00Z" }
status: stable
---

**Status at 31e7c10:** observed on the fork image (`sha-3867628`, v1.108.6) with Docker 23.0.1 and Compose 2.16 on the host, 2026-11-30 to 2026-12-01.

Running skill code on the gateway uses `llm-sandbox` (0.3.39 in the image), which starts a fresh container per run.

- **The fork image lacks the `docker` SDK.** `llm-sandbox` is installed without its `docker` extra, so every run fails until it is added. `RUN python -m pip install --no-cache-dir "docker==7.1.0"` on top of the upstream Dockerfile fixed it (the venv has pip after `ensurepip`, as in that Dockerfile). Test the import from outside `/app`: there `python -c "import docker"` finds the repo's `/app/docker/` directory as a namespace package and reports no `from_env`. The proxy process isn't affected, because a regular package elsewhere on the path wins.
- **Where the containers run:** the client is `docker.from_env()`, so `DOCKER_HOST`, `DOCKER_TLS_VERIFY` and `DOCKER_CERT_PATH` choose the daemon. Mounting the host's socket into LiteLLM would make LiteLLM (and any model run through it) root on the host, so a private Docker-in-Docker service was used instead: `docker:27-dind`, `privileged`, on the compose network only, with nothing published. The skill containers live inside it and can't see the host daemon. They do have outbound network access.
- **dind's own TLS certificates fail under Python 3.13:** with `DOCKER_TLS_CERTDIR=/certs`, the generated CA has no keyUsage extension, and Python 3.13's strict verification rejects it ("CA cert does not include key usage extension"). Certificates made with openssl (CA with `basicConstraints=critical,CA:TRUE` and `keyUsage=critical,keyCertSign,cRLSign`; server with `subjectAltName=DNS:sandbox`, `extendedKeyUsage=serverAuth`; client with `clientAuth`), passed to dockerd as `--tlsverify --tlscacert --tlscert --tlskey` with `DOCKER_TLS_CERTDIR=""`, work. Create the CA from a minimal config file: OpenSSL 1.1.1's default `v3_ca` section adds a second `subjectKeyIdentifier` and `basicConstraints`, and that CA fails `openssl verify`.
- **Image and timing:** the default image is `ghcr.io/vndee/sandbox-python-311-bullseye`, with Python 3.11 and the standard library, set by `llm-sandbox`. Pre-pull it inside the dind daemon. A run takes about 16 s, mostly container start; files go to `/sandbox/`, the working directory is `/sandbox`, and a `requirements.txt` in the skill is pip-installed first (read in code; not tried). On a host whose Docker uses fuse-overlayfs, dind with a named volume for `/var/lib/docker` chose zfs and worked.
- **Check:** with all 29 stored skills extracted into one sandbox, the 20 that have `scripts/verify.py --self-test` all passed it.

**Sources:** `litellm/llms/litellm_proxy/skills/sandbox_executor.py`, `llm_sandbox/const.py` and `llm_sandbox/docker.py` in the fork image; `docker/dockerfiles/litellm.dockerfile`

# Related Concepts
- [The LiteLLM image has no pip, wget or curl, and needs mlflow-skinny](litellm-image-install-quirks.md): Another package the fork image lacks, added the same ensurepip way
- [Running the core gateway on one shared host with Compose](single-host-compose-deployment.md): Why the host's Docker socket isn't mounted
