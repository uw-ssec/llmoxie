"""Helpers for the restore drills.

WARNING: a drill deletes the k3d cluster `llmoxie` and every byte in it, then
builds it again with scripts/k3s/up.sh. It never touches `llmoxie-offsite`,
where the backups live, or any other cluster. Each leaves the rebuilt cluster
running.

The drills run only with both LLMOXIE_CLUSTER_TESTS=1 and
LLMOXIE_CLUSTER_DRILLS=1 (pixi tasks k3s-drill-pitr and k3s-drill-pgdump). An
LLMOXIE_EXTRA_VALUES file set when a drill starts is kept under the drill's
own values when it rebuilds, so a laptop can keep its local settings.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
import yaml

from ..backups import bucket
from ..conftest import NAMESPACE, RELEASE, Kube, Store

ROOT = Path(__file__).resolve().parents[3]
CHART = ROOT / "charts" / "llmoxie"
UP = ROOT / "scripts" / "k3s" / "up.sh"
# The only cluster a drill deletes. Its kubeconfig context, as k3d names it.
CLUSTER = "llmoxie"
CONTEXT = f"k3d-{CLUSTER}"

DB_MODEL = "db-mock"
DB_MODEL_REPLY = "Hello from a model stored in the database"

# A rebuilt cluster installs its prerequisites again, and LiteLLM starts only
# after PostgreSQL is recovered, its logins are set and migrations have run.
REBUILD_TIMEOUT = 2400
READY_TIMEOUT = 900
# A model added through the API reaches every replica's router a moment later.
CHAT_TIMEOUT = 180

_forwards = contextlib.ExitStack()


@pytest.fixture(scope="session", autouse=True)
def drill_stack(values: dict) -> Iterator[None]:
    """Skip unless the release is the local bundled stack a drill can rebuild;
    close the port-forwards `reconnect` opened when the session ends."""
    context = subprocess.run(
        ["kubectl", "config", "current-context"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if context != CONTEXT:
        pytest.skip(
            f"KUBECONFIG's context is {context or 'unset'}, not {CONTEXT}: "
            "a drill rebuilds only the local k3d cluster"
        )
    mode = values["postgres"]["mode"]
    if mode != "bundled" or not values["backup"]["enabled"]:
        pytest.skip(
            f"postgres.mode is {mode}, backup.enabled is {values['backup']['enabled']}: "
            "the drills rebuild the bundled configuration with backups on"
        )
    with _forwards:
        yield


def describe(response: httpx.Response, *secrets: str) -> str:
    """A response's status and the start of its body, with `secrets` blanked."""
    body = response.text[:500]
    for secret in secrets:
        if secret:
            body = body.replace(secret, "<redacted>")
    return f"HTTP {response.status_code}: {body}"


def _post(url: str, key: str, path: str, body: dict) -> httpx.Response:
    return httpx.post(
        f"{url}{path}",
        headers={"Authorization": f"Bearer {key}"},
        json=body,
        timeout=120,
    )


def chat_until_ok(
    chat: Callable[..., httpx.Response],
    key: str,
    model: str,
    url: str,
    timeout: int = CHAT_TIMEOUT,
) -> httpx.Response:
    """Chat until one answers 200 or the deadline passes; the last response."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            response = chat(key, model, url=url)
        except httpx.TransportError:
            # A replica being replaced can drop the forwarded connection.
            if time.monotonic() >= deadline:
                raise
        else:
            if response.status_code == 200 or time.monotonic() >= deadline:
                return response
        time.sleep(5)


def seed(litellm_url: str, master_key: str) -> str:
    """A new virtual key, and the model DB_MODEL stored in the database with a
    provider credential, which LiteLLM encrypts with the salt key. Returns the
    virtual key once it answers on DB_MODEL."""
    response = _post(
        litellm_url,
        master_key,
        "/key/generate",
        {"key_alias": f"restore-drill-{uuid.uuid4().hex[:8]}"},
    )
    assert response.status_code == 200, (
        f"/key/generate: {describe(response, master_key)}"
    )
    key = response.json()["key"]
    response = _post(
        litellm_url,
        master_key,
        "/model/new",
        {
            "model_name": DB_MODEL,
            "litellm_params": {
                "model": f"openai/{DB_MODEL}",
                "api_key": "provider-credential-for-the-drill",
                "mock_response": DB_MODEL_REPLY,
            },
        },
    )
    assert response.status_code == 200, f"/model/new: {describe(response, master_key)}"

    def send(key: str, model: str, url: str) -> httpx.Response:
        return _post(
            url,
            key,
            "/v1/chat/completions",
            {"model": model, "messages": [{"role": "user", "content": "Hi"}]},
        )

    response = chat_until_ok(send, key, DB_MODEL, litellm_url)
    assert response.status_code == 200, (
        f"the new key on {DB_MODEL} before the disaster: {describe(response, key)}"
    )
    return key


def _keys_secret(kube: Kube, fullname: str) -> str:
    """The Secret LiteLLM reads its master key from, as its Deployment names it."""
    deployment = kube.json("get", "deployment", f"{fullname}-litellm")
    [container] = [
        c
        for c in deployment["spec"]["template"]["spec"]["containers"]
        if c["name"] == "litellm"
    ]
    [ref] = [
        e["valueFrom"]["secretKeyRef"]["name"]
        for e in container["env"]
        if e["name"] == "LITELLM_MASTER_KEY"
    ]
    return ref


def save_keys(
    kube: Kube, fullname: str, directory: Path, as_name: str = "llmoxie-restored-keys"
) -> Path:
    """The LiteLLM keys Secret as a manifest for Secret `as_name`, written to
    `directory` (pytest's tmp_path) readable only by its owner. What a site
    keeps outside the cluster beside its backups."""
    source = _keys_secret(kube, fullname)
    data = kube.json("get", "secret", source)["data"]
    missing = {"master-key", "salt-key"} - data.keys()
    assert not missing, f"Secret {source} has no {sorted(missing)}"
    manifest = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": as_name},
        "type": "Opaque",
        "data": {k: data[k] for k in ("master-key", "salt-key")},
    }
    path = directory / f"{as_name}.json"
    path.touch(mode=0o600)
    path.write_text(json.dumps(manifest))
    return path


def deep_merge(base: dict, over: dict) -> dict:
    merged = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def rebuild(extra_values: dict, pre_install: Path) -> None:
    """Delete the k3d cluster `llmoxie`, then build it again with
    `up.sh bundled`, which applies `pre_install` to the namespace and adds
    `extra_values` after the CI values."""
    local = os.environ.get("LLMOXIE_EXTRA_VALUES")
    base = (yaml.safe_load(Path(local).read_text()) or {}) if local else {}
    values_file = pre_install.parent / "drill-values.json"
    values_file.write_text(json.dumps(deep_merge(base, extra_values)))
    subprocess.run(["k3d", "cluster", "delete", CLUSTER], check=True, timeout=600)
    subprocess.run(
        ["bash", str(UP), "bundled"],
        check=True,
        timeout=REBUILD_TIMEOUT,
        env={
            **os.environ,
            "LLMOXIE_EXTRA_VALUES": str(values_file),
            "LLMOXIE_PRE_INSTALL_MANIFEST": str(pre_install),
        },
    )


def reconnect(kube: Kube, fullname: str) -> str:
    """A new URL for LiteLLM once it is rolled out and ready; the session's
    port-forwards died with the cluster they pointed at."""
    service = f"{fullname}-litellm"
    kube.run(
        "rollout", "status", f"deployment/{service}", f"--timeout={READY_TIMEOUT}s"
    )
    url = _forwards.enter_context(kube.port_forward(service, 4000))
    deadline = time.monotonic() + READY_TIMEOUT
    why = ""
    while time.monotonic() < deadline:
        try:
            response = httpx.get(f"{url}/health/readiness", timeout=30)
            if response.status_code == 200:
                return url
            why = describe(response)
        except httpx.TransportError as error:
            why = repr(error)
        time.sleep(5)
    raise AssertionError(
        f"LiteLLM at {service} not ready after {READY_TIMEOUT}s: {why}"
    )


def current_server_name(values: dict, fullname: str) -> str:
    """The archive the release's Cluster writes to under the destination."""
    return values["backup"]["continuous"].get("serverName") or f"{fullname}-postgres"


def fresh_server_name(backup_store: Store, values: dict, fullname: str) -> str:
    """`<fullname>-postgres-r<n>` for the lowest n the destination holds
    nothing under: a new Cluster refuses to archive into a used name."""
    base = f"{fullname}-postgres-r"
    used = {key.split("/", 1)[0] for key in backup_store.list(bucket(values), base)}
    n = 1
    while f"{base}{n}" in used:
        n += 1
    return f"{base}{n}"


def psql_as_litellm(kube: Kube, sql: str) -> str:
    """Run `sql` in LiteLLM's database as LiteLLM's login, in a pod made from
    the setup Job's (the backup image, with its psql); its unaligned output.
    The login reaches the pod only by reference to its Secret."""
    selector = (
        f"app.kubernetes.io/instance={RELEASE},"
        "app.kubernetes.io/component=postgres-setup"
    )
    (job,) = kube.json("get", "jobs", "-l", selector)["items"]
    pod = json.loads(json.dumps(job["spec"]["template"]))
    pod["metadata"] = {"labels": {"app.kubernetes.io/name": "drill-psql"}}
    container = pod["spec"]["containers"][0]
    env = {var["name"]: var for var in container["env"]}
    container["env"] = [
        *(
            env[name]
            for name in ("PGHOST", "PGPORT", "PGSSLMODE", "PGSSLROOTCERT", "HOME")
            if name in env
        ),
        {"name": "PGUSER", "valueFrom": env["LOGIN_LITELLM_USERNAME"]["valueFrom"]},
        {"name": "PGPASSWORD", "valueFrom": env["LOGIN_LITELLM_PASSWORD"]["valueFrom"]},
        {"name": "PGDATABASE", "value": env["DB_LITELLM_NAME"]["value"]},
        {"name": "SQL", "value": sql},
    ]
    container["command"] = [
        "bash",
        "-c",
        'psql -X -q -At -v ON_ERROR_STOP=1 -c "$SQL"',
    ]
    name = f"drill-psql-{uuid.uuid4().hex[:6]}"
    manifest = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 600, "template": pod},
    }
    kube.run("apply", "-f", "-", input=json.dumps(manifest))
    try:
        kube.wait_job(name, timeout=300)
        return kube.run("logs", f"job/{name}").strip()
    finally:
        kube.run("delete", "job", name, "--wait=false", check=False)


def wait_for_no_litellm_pods(kube: Kube, timeout: int = 300) -> None:
    selector = (
        f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=litellm"
    )
    deadline = time.monotonic() + timeout
    while True:
        pods = [
            p["metadata"]["name"]
            for p in kube.json("get", "pods", "-l", selector)["items"]
        ]
        if not pods:
            return
        if time.monotonic() >= deadline:
            raise AssertionError(f"LiteLLM pods still there after {timeout}s: {pods}")
        time.sleep(3)


@pytest.fixture
def helm_upgrade(tmp_path: Path) -> Callable[..., None]:
    """`helm_upgrade(litellm_replicas=None, restore=None)`: upgrade the release
    with the values it was installed with plus these. The first call records
    those values (`helm get values`), so call it only after a rebuild."""
    installed: dict = {}

    def upgrade(*, litellm_replicas: int | None = None, restore: dict | None = None):
        if not installed:
            out = subprocess.run(
                ["helm", "get", "values", RELEASE, "-n", NAMESPACE, "-o", "json"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            installed.update(json.loads(out) or {})
        over: dict = {}
        if litellm_replicas is not None:
            over["litellm"] = {"replicas": litellm_replicas}
        if restore is not None:
            over["backup"] = {"pgDump": {"restore": restore}}
        values_file = tmp_path / f"upgrade-{uuid.uuid4().hex[:6]}.json"
        values_file.write_text(json.dumps(deep_merge(installed, over)))
        result = subprocess.run(
            [
                "helm",
                "upgrade",
                RELEASE,
                str(CHART),
                "-n",
                NAMESPACE,
                "--reset-values",
                "-f",
                str(values_file),
                "--wait",
                "--timeout",
                "15m",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"helm upgrade failed:\n{result.stderr}"

    return upgrade
