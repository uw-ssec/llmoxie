"""The LiteLLM image is the uw-ssec fork, without the 5-user SSO cap."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "docker" / "dockerfiles" / "litellm.dockerfile"

FORK_IMAGE = (
    "ghcr.io/uw-ssec/llmoxie-litellm-fork:sha-386762834d2c9beea86b87a97d2be99c8885634d"
    "@sha256:bd61a2bd9aff04f21c003f123b33930ddaf423c31d3f531eb124eba104ae9d16"
)


def test_litellm_base_is_the_fork():
    first_from = next(
        line for line in DOCKERFILE.read_text().splitlines() if line.startswith("FROM ")
    )
    assert first_from == f"FROM {FORK_IMAGE}"


def test_litellm_is_not_reinstalled_from_pypi():
    # A litellm== pin would replace the fork's patched package with upstream's
    # and bring the SSO cap back.
    assert "litellm==" not in DOCKERFILE.read_text()


def test_build_checks_the_sso_cap_is_gone():
    text = DOCKERFILE.read_text()
    match = re.search(
        r"^RUN python -c .*_raise_if_sso_exceeds_free_user_limit.*$", text, re.M
    )
    assert match, "build must assert the upstream cap function is absent"
    assert "ui_sso" in match.group(0)
    assert "assert not hasattr" in match.group(0)


def test_build_checks_the_mlflow_and_proxy_imports():
    # The full MLflow server install and the proxy must import together; CI
    # builds this image natively on amd64 only, so the build is the only check.
    # `timeout` (busybox in the fork image) fails a hang instead of stalling CI.
    text = DOCKERFILE.read_text()
    assert re.search(
        r'^RUN timeout 600 python -c "import mlflow, litellm\.proxy\.proxy_server"$',
        text,
        re.M,
    )


def test_workflow_builds_litellm_for_amd64_only():
    # The fork base image is amd64 only, so an arm64 leg would fail the build.
    import yaml

    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "build-services.yml").read_text()
    )
    job = workflow["jobs"]["build-images"]
    platforms = {
        s["name"]: s["platforms"] for s in job["strategy"]["matrix"]["service"]
    }
    assert platforms["litellm"] == "linux/amd64"
    for name in ("mlflow", "backup", "keycloak"):
        assert platforms[name] == "linux/amd64,linux/arm64"
    build = next(
        s for s in job["steps"] if str(s.get("name", "")).startswith("Build and push")
    )
    assert build["with"]["platforms"] == "${{ matrix.service.platforms }}"


LOGGERS = (
    "src/llmoxie/infrastructure/resources/adl_logger.py",
    "src/llmoxie/infrastructure/resources/spend_logger.py",
)


def test_image_carries_both_loggers_beside_the_config():
    # LiteLLM loads callback modules only from its config file's directory, so
    # the chart mounts config.yaml in /app/llmoxie/.
    assert (
        f"COPY {' '.join(LOGGERS)} /app/llmoxie/" in DOCKERFILE.read_text().splitlines()
    )


def test_litellm_builds_from_the_repository_root():
    import yaml

    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "build-services.yml").read_text()
    )
    services = {
        s["name"]: s
        for s in workflow["jobs"]["build-images"]["strategy"]["matrix"]["service"]
    }
    assert services["litellm"]["context"] == "."
    # PyYAML reads the bare `on:` key as True.
    paths = workflow[True]["push"]["paths"]
    for path in LOGGERS:
        assert path in paths

    compose = yaml.safe_load((REPO_ROOT / "docker" / "docker-compose.yml").read_text())
    build = compose["services"]["litellm"]["build"]
    assert build == {
        "context": "..",
        "dockerfile": "docker/dockerfiles/litellm.dockerfile",
    }


def test_dockerignore_keeps_the_build_inputs():
    ignored = [
        line.strip()
        for line in (REPO_ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    for pattern in (".git", ".pixi", "node_modules", "site", ".kube", "**/__pycache__"):
        assert pattern in ignored
    for kept in (*LOGGERS, "scripts/backup_postgres.py", "docker", "src"):
        assert not any(kept == p or kept.startswith(p + "/") for p in ignored)
