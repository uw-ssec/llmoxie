"""Redis: a bundled Valkey that keeps nothing on disk, the site's own Redis, or
none, and the helper LiteLLM uses to reach it."""

from __future__ import annotations

import shutil
from base64 import b64decode
from pathlib import Path

import pytest
import yaml

from .helm import (
    CHART,
    EXTERNAL_REDIS,
    NO_REDIS,
    PRODUCTION,
    LOCAL,
    env_of,
    find,
    merge,
    render,
    render_error,
)

VALKEY_DIGEST = (
    "sha256:169567d6288e5f08aa141847c0c3e0864a32e727682ca6f052a20567c7103ef8"
)

# A template that renders the Redis helper into a ConfigMap, so a test can read
# what a later consumer's container would get.
PROBE = """\
apiVersion: v1
kind: ConfigMap
metadata:
  name: probe
data:
  env: {{ include "llmoxie.redis.env" . | quote }}
"""


@pytest.fixture
def probe(tmp_path: Path):
    """Render the helper: the env a consumer gets, by name."""
    chart = tmp_path / "llmoxie"
    shutil.copytree(CHART, chart)
    (chart / "templates" / "zz-probe.yaml").write_text(PROBE)

    def run(values: dict | None = None, **kw) -> dict:
        data = find(render(values, chart=chart, **kw), "ConfigMap", "probe")["data"]
        return env_of({"env": yaml.safe_load(data["env"]) or []})

    return run


def valkey(docs: list[dict]) -> dict:
    """The bundled Valkey's pod spec."""
    return find(docs, "Deployment", "redis")["spec"]["template"]["spec"]


def secret_ref(name: str, key: str) -> dict:
    return {"secretKeyRef": {"name": name, "key": key}}


# --- The bundled Valkey ------------------------------------------------------------


def test_bundled_valkey_keeps_nothing_on_disk():
    pod = valkey(render())
    c = pod["containers"][0]
    assert c["image"].startswith("docker.io/valkey/valkey:9.2.1@sha256:")
    assert c["image"].endswith("@" + VALKEY_DIGEST)
    assert c["args"][:5] == ["valkey-server", "--save", "", "--appendonly", "no"]
    assert "--requirepass" in c["args"]
    assert not pod.get("volumes") or all(
        "persistentVolumeClaim" not in v for v in pod["volumes"]
    )


def test_bundled_valkey_runs_as_its_image_user_on_a_scratch_volume():
    docs = render()
    pod = valkey(docs)
    assert pod["securityContext"]["runAsUser"] == 999
    assert pod["securityContext"]["runAsGroup"] == 999
    c = pod["containers"][0]
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    volumes = {v["name"]: v for v in pod["volumes"]}
    mounts = {m["mountPath"]: m["name"] for m in c["volumeMounts"]}
    assert "emptyDir" in volumes[mounts["/data"]]
    assert find(docs, "Deployment", "redis")["spec"]["replicas"] == 1


def test_bundled_valkey_is_probed_on_its_port():
    c = valkey(render())["containers"][0]
    ports = {p["name"]: p["containerPort"] for p in c["ports"]}
    for probe in ("readinessProbe", "livenessProbe"):
        port = c[probe]["tcpSocket"]["port"]
        assert ports.get(port, port) == 6379, probe


def test_the_password_is_not_left_in_an_init_process():
    # The image's entrypoint runs under tini, whose own command line would
    # keep the expanded password; docker-entrypoint.sh execs valkey-server,
    # which overwrites its command line with its title.
    c = valkey(render())["containers"][0]
    assert c["command"] == ["docker-entrypoint.sh"]


@pytest.mark.parametrize(
    "base,secret",
    [(LOCAL, "llmoxie-redis"), (PRODUCTION, "site-redis")],
    ids=["generated", "existing"],
)
def test_the_password_comes_from_the_secret(base, secret):
    c = valkey(render(base=base))["containers"][0]
    [name] = [
        var["name"]
        for var in c["env"]
        if var.get("valueFrom") == secret_ref(secret, "redis-password")
    ]
    i = c["args"].index("--requirepass")
    assert c["args"][i + 1] == f"$({name})"


def test_the_password_never_appears_in_the_manifest():
    docs = render()
    secret = find(docs, "Secret", "redis")
    password = b64decode(secret["data"]["redis-password"]).decode()
    assert len(password) >= 32
    others = [d for d in docs if d is not secret]
    assert password not in yaml.safe_dump_all(others)


def test_generated_redis_password():
    s = find(render(), "Secret", "redis")
    assert set(s["data"]) == {"redis-password"}
    assert s["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"


def test_the_service_reaches_valkey():
    docs = render()
    svc = find(docs, "Service", "redis")
    [port] = svc["spec"]["ports"]
    assert port["port"] == 6379
    labels = find(docs, "Deployment", "redis")["spec"]["template"]["metadata"]["labels"]
    assert svc["spec"]["selector"].items() <= labels.items()
    container = valkey(docs)["containers"][0]
    assert port["targetPort"] in {p["name"] for p in container["ports"]}


def test_bundled_valkey_resources_come_from_values():
    pod = valkey(
        render({"redis": {"bundled": {"resources": {"limits": {"memory": "1Gi"}}}}})
    )
    assert pod["containers"][0]["resources"]["limits"]["memory"] == "1Gi"


def test_bundled_env_reaches_the_service(probe):
    assert probe() == {
        "REDIS_HOST": "llmoxie-redis",
        "REDIS_PORT": "6379",
        "REDIS_PASSWORD": secret_ref("llmoxie-redis", "redis-password"),
    }


# --- The site's own Redis ----------------------------------------------------------


def test_external_reads_host_port_and_password(probe):
    assert probe(EXTERNAL_REDIS) == {
        "REDIS_HOST": "redis.site.example",
        "REDIS_PORT": "6380",
        "REDIS_PASSWORD": secret_ref("site-redis", "redis-password"),
    }


def test_external_tls_sets_redis_ssl(probe):
    env = probe(merge(EXTERNAL_REDIS, {"redis": {"external": {"tls": True}}}))
    assert env["REDIS_SSL"] == "true"


def test_external_renders_no_valkey():
    names = {(d["kind"], d["metadata"]["name"]) for d in render(EXTERNAL_REDIS)}
    for kind in ("Deployment", "Service", "Secret"):
        assert (kind, "llmoxie-redis") not in names


def test_external_needs_a_host():
    values = merge(EXTERNAL_REDIS, {"redis": {"external": {"host": ""}}})
    assert "redis.external.host" in render_error(values)


# --- No Redis ----------------------------------------------------------------------


def test_disabled_renders_nothing(probe):
    docs = render(NO_REDIS)
    assert not [d for d in docs if "redis" in d["metadata"]["name"]]
    assert probe(NO_REDIS) == {}


def test_redis_mode_must_be_named():
    # Helm drops a key set to null before the schema runs.
    assert "redis.mode" in render_error({"redis": {"mode": None}})
