"""Fixtures for the kubeconfig suite.

Every test here is skipped unless `LLMOXIE_CLUSTER_TESTS=1`, and tests under
`drills/` also need `LLMOXIE_CLUSTER_DRILLS=1`. The cluster comes from
`KUBECONFIG`; release and namespace from `LLMOXIE_RELEASE` and
`LLMOXIE_NAMESPACE` (default `llmoxie` for both). Nothing here assumes k3d, so
the suite runs unchanged against any cluster holding the release.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

RELEASE = os.environ.get("LLMOXIE_RELEASE", "llmoxie")
NAMESPACE = os.environ.get("LLMOXIE_NAMESPACE", "llmoxie")

HERE = Path(__file__).resolve().parent
DRILLS = HERE / "drills"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "replaces_litellm_pods: run after every other test, because it replaces"
        " the LiteLLM pods the session's port-forward reaches",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list) -> None:
    # A stable sort: everything else keeps its order.
    items.sort(key=lambda item: bool(item.get_closest_marker("replaces_litellm_pods")))
    cluster_tests = os.environ.get("LLMOXIE_CLUSTER_TESTS") == "1"
    drills = os.environ.get("LLMOXIE_CLUSTER_DRILLS") == "1"
    no_cluster = pytest.mark.skip(reason="set LLMOXIE_CLUSTER_TESTS=1 to run")
    no_drills = pytest.mark.skip(reason="set LLMOXIE_CLUSTER_DRILLS=1 to run")
    for item in items:
        path = Path(item.path).resolve()
        if not path.is_relative_to(HERE):
            continue
        if not cluster_tests:
            item.add_marker(no_cluster)
        elif path.is_relative_to(DRILLS) and not drills:
            item.add_marker(no_drills)


class Kube:
    """kubectl against one namespace of the cluster `KUBECONFIG` names."""

    def __init__(self, namespace: str) -> None:
        self.namespace = namespace

    def run(self, *args: str, input: str | None = None, check: bool = True) -> str:
        """`kubectl -n <namespace> <args>`; its stdout. Raises with stderr on failure."""
        result = subprocess.run(
            ["kubectl", "-n", self.namespace, *args],
            input=input,
            capture_output=True,
            text=True,
            check=False,
        )
        if check and result.returncode != 0:
            raise AssertionError(
                f"kubectl {' '.join(args)} exited {result.returncode}:\n{result.stderr}"
            )
        return result.stdout

    def json(self, *args: str) -> dict:
        return json.loads(self.run(*args, "-o", "json"))

    def secret(self, name: str, key: str) -> str:
        data = self.json("get", "secret", name)["data"]
        assert key in data, f"Secret {name} has no key {key}; keys: {sorted(data)}"
        return base64.b64decode(data[key]).decode()

    def run_once(
        self, image: str, command: list[str], env: dict[str, str], timeout: int = 300
    ) -> str:
        """Run `command` in a new pod, remove the pod, and return its log.

        Fails, printing the log, unless the command exits 0.
        """
        name = f"run-once-{uuid.uuid4().hex[:8]}"
        pod = {
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": name, "labels": {"app.kubernetes.io/name": name}},
            "spec": {
                "restartPolicy": "Never",
                "enableServiceLinks": False,
                "automountServiceAccountToken": False,
                "securityContext": {
                    "runAsNonRoot": True,
                    "runAsUser": 65534,
                    "runAsGroup": 65534,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [
                    {
                        "name": "run",
                        "image": image,
                        "command": command,
                        "env": [{"name": k, "value": v} for k, v in env.items()],
                        "securityContext": {
                            "allowPrivilegeEscalation": False,
                            "capabilities": {"drop": ["ALL"]},
                            "readOnlyRootFilesystem": True,
                        },
                        "resources": {
                            "requests": {"cpu": "50m", "memory": "64Mi"},
                            "limits": {"cpu": "500m", "memory": "256Mi"},
                        },
                    }
                ],
            },
        }
        self.run("apply", "-f", "-", input=json.dumps(pod))
        try:
            deadline = time.monotonic() + timeout
            phase = ""
            while time.monotonic() < deadline:
                phase = self.json("get", "pod", name).get("status", {}).get("phase", "")
                if phase in ("Succeeded", "Failed"):
                    break
                time.sleep(1)
            log = self.run("logs", name, check=False)
            assert phase == "Succeeded", (
                f"pod {name} ({image}) ended {phase or 'unfinished'} "
                f"after running {command}:\n{log}"
            )
            return log
        finally:
            self.run("delete", "pod", name, "--wait=false", check=False)

    def wait_job(self, name: str, timeout: int = 600) -> None:
        """Return once Job `name` completes; fail at once, with its log, if it fails."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.json("get", "job", name).get("status", {})
            done = {
                c["type"]
                for c in status.get("conditions", [])
                if c.get("status") == "True"
            }
            if "Complete" in done:
                return
            if "Failed" in done:
                raise AssertionError(f"Job {name} failed:\n{self._job_log(name)}")
            time.sleep(2)
        raise AssertionError(
            f"Job {name} did not finish in {timeout}s:\n{self._job_log(name)}"
        )

    @contextlib.contextmanager
    def port_forward(self, service: str, port: int, timeout: int = 60) -> Iterator[str]:
        """Forward a free local port to `port` of Service `service`; yields its URL.

        Waits until the forward accepts a connection, and always stops kubectl.
        """
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            local = probe.getsockname()[1]
        target = service if "/" in service else f"svc/{service}"
        proc = subprocess.Popen(
            [
                "kubectl",
                "-n",
                self.namespace,
                "port-forward",
                "--address",
                "127.0.0.1",
                target,
                f"{local}:{port}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + timeout
            while True:
                if proc.poll() is not None:
                    raise AssertionError(
                        f"kubectl port-forward {target} exited {proc.returncode}:\n"
                        f"{proc.stderr.read()}"
                    )
                try:
                    socket.create_connection(("127.0.0.1", local), timeout=1).close()
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise AssertionError(
                            f"kubectl port-forward {target} did not answer in {timeout}s"
                        ) from None
                    time.sleep(0.2)
            yield f"http://127.0.0.1:{local}"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stderr.close()

    def exec_python(
        self, workload: str, code: str, env: dict[str, str] | None = None
    ) -> str:
        """Run Python `code` in the first container of `workload` (such as
        `deployment/<name>`), with `env` added; its stdout.

        The code and `env` reach the interpreter on stdin, never on a command
        line, so a credential in `env` shows in no process list.
        """
        prelude = (
            "import json as _json, os as _os\n"
            f"_os.environ.update(_json.loads({json.dumps(json.dumps(env or {}))}))\n"
        )
        return self.run(
            "exec", "-i", workload, "--", "python", "-", input=prelude + code
        )

    def _job_log(self, name: str) -> str:
        return self.run(
            "logs", f"job/{name}", "--all-containers", "--tail=200", check=False
        )


# Each reads STORE_BUCKET and STORE_PREFIX or STORE_KEY, and the SDK's own
# credentials from the environment.
_STORE_CODE = {
    "s3": {
        "list": """
import json, os, boto3
s3 = boto3.client("s3", endpoint_url=os.environ.get("AWS_ENDPOINT_URL") or None)
keys = []
try:
    pages = s3.get_paginator("list_objects_v2").paginate(
        Bucket=os.environ["STORE_BUCKET"], Prefix=os.environ["STORE_PREFIX"])
    for page in pages:
        keys += [o["Key"] for o in page.get("Contents", [])]
except s3.exceptions.NoSuchBucket:
    pass
print(json.dumps(keys))
""",
        "read": """
import base64, os, boto3
s3 = boto3.client("s3", endpoint_url=os.environ.get("AWS_ENDPOINT_URL") or None)
body = s3.get_object(Bucket=os.environ["STORE_BUCKET"], Key=os.environ["STORE_KEY"])
print(base64.b64encode(body["Body"].read()).decode())
""",
    },
    "azureBlob": {
        "list": """
import json, os
from azure.core.exceptions import ResourceNotFoundError
from azure.storage.blob import ContainerClient
c = ContainerClient.from_connection_string(
    os.environ["AZURE_STORAGE_CONNECTION_STRING"], os.environ["STORE_BUCKET"])
try:
    keys = [b.name for b in c.list_blobs(name_starts_with=os.environ["STORE_PREFIX"])]
except ResourceNotFoundError:
    keys = []
print(json.dumps(keys))
""",
        "read": """
import base64, os
from azure.storage.blob import ContainerClient
c = ContainerClient.from_connection_string(
    os.environ["AZURE_STORAGE_CONNECTION_STRING"], os.environ["STORE_BUCKET"])
print(base64.b64encode(c.download_blob(os.environ["STORE_KEY"]).readall()).decode())
""",
    },
}


class Store:
    """Object storage over either protocol, reached from inside `workload`
    (the LiteLLM pod) with that pod's own libraries; `env`, laid over the pod's
    own variables, names the store and its credentials."""

    def __init__(
        self,
        kube: Kube,
        workload: str,
        protocol: str,
        env: dict[str, str] | None = None,
    ) -> None:
        assert protocol in _STORE_CODE, protocol
        self.kube = kube
        self.workload = workload
        self.protocol = protocol
        self.env = env or {}

    def _run(self, op: str, **env: str) -> str:
        return self.kube.exec_python(
            self.workload, _STORE_CODE[self.protocol][op], {**self.env, **env}
        )

    def list(self, bucket: str, prefix: str = "") -> list[str]:
        return json.loads(self._run("list", STORE_BUCKET=bucket, STORE_PREFIX=prefix))

    def read(self, bucket: str, key: str) -> bytes:
        return base64.b64decode(self._run("read", STORE_BUCKET=bucket, STORE_KEY=key))


def _require_kubeconfig() -> None:
    # A KUBECONFIG naming no file makes kubectl fall back to localhost:8080,
    # which may be anything.
    paths = [p for p in os.environ.get("KUBECONFIG", "").split(os.pathsep) if p]
    # With none, kubectl would use ~/.kube/config: a cluster nobody named.
    assert paths, "KUBECONFIG names no path; set KUBECONFIG to the cluster's kubeconfig"
    missing = [p for p in paths if not Path(p).is_file()]
    assert not missing, f"KUBECONFIG names no file at {missing}; is the cluster up?"


@pytest.fixture(scope="session")
def kube() -> Kube:
    _require_kubeconfig()
    return Kube(NAMESPACE)


@pytest.fixture(scope="session")
def values() -> dict:
    """The release's computed values: `helm get values --all -o json`."""
    _require_kubeconfig()
    result = subprocess.run(
        ["helm", "get", "values", RELEASE, "-n", NAMESPACE, "--all", "-o", "json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"helm get values {RELEASE} -n {NAMESPACE} failed:\n{result.stderr}"
    )
    return json.loads(result.stdout)


@pytest.fixture(scope="session")
def fullname(values: dict) -> str:
    """The prefix of every object name, as the chart's `llmoxie.fullname` builds it."""
    return (values.get("fullnameOverride") or RELEASE)[:35].removesuffix("-")


@pytest.fixture(scope="session")
def litellm(kube: Kube, fullname: str) -> str:
    """The LiteLLM Deployment, as `deployment/<name>`, once its rollout is done."""
    workload = f"deployment/{fullname}-litellm"
    # Helm's --wait can return before the Deployment is ready, and a replica
    # starts only after the migration Job.
    kube.run("rollout", "status", workload, "--timeout=900s")
    return workload


@pytest.fixture(scope="session")
def litellm_url(kube: Kube, litellm: str, fullname: str) -> Iterator[str]:
    with kube.port_forward(f"{fullname}-litellm", 4000) as url:
        yield url


@pytest.fixture(scope="session")
def mlflow(kube: Kube, values: dict, fullname: str) -> str:
    """The MLflow Deployment, as `deployment/<name>`, once its rollout is done."""
    if not values["mlflow"]["enabled"]:
        pytest.skip("mlflow.enabled is false in this release")
    workload = f"deployment/{fullname}-mlflow"
    # Helm's --wait can return before the Deployment is ready.
    kube.run("rollout", "status", workload, "--timeout=600s")
    return workload


@pytest.fixture(scope="session")
def mlflow_url(kube: Kube, mlflow: str, fullname: str) -> Iterator[str]:
    with kube.port_forward(f"{fullname}-mlflow", 8080) as url:
        yield url


@pytest.fixture(scope="session")
def master_key(kube: Kube, values: dict, fullname: str) -> str:
    keys = values["litellm"]["keys"]["existingSecret"] or f"{fullname}-litellm-keys"
    return kube.secret(keys, "master-key")


@pytest.fixture(scope="session")
def storage(kube: Kube, litellm: str, values: dict, fullname: str) -> Store:
    """Application storage, in whichever protocol the release uses, with the
    store's Secret's credentials.

    The LiteLLM pod keeps the store's S3 settings in the request logger's own
    variables, not the standard ones, so every variable is set here.
    """
    storage = values["objectStorage"]
    mode = storage["mode"]
    if mode == "azureBlob":
        secret = (
            storage["azureBlob"]["existingSecret"]
            or f"{fullname}-object-storage-azure-blob"
        )
        env = {
            "AZURE_STORAGE_CONNECTION_STRING": kube.secret(secret, "connection-string")
        }
        return Store(kube, litellm, "azureBlob", env)
    if mode == "bundled":
        secret = storage["bundled"]["existingSecret"] or f"{fullname}-object-storage"
        endpoint = f"http://{fullname}-object-storage:9000"
        region = "us-east-1"  # what the chart gives RustFS's clients
    else:
        s3 = storage["s3"]
        secret = s3["existingSecret"] or f"{fullname}-object-storage-s3"
        endpoint, region = s3["endpoint"], s3["region"]
    env = {
        "AWS_ACCESS_KEY_ID": kube.secret(secret, "access-key"),
        "AWS_SECRET_ACCESS_KEY": kube.secret(secret, "secret-key"),
        "AWS_DEFAULT_REGION": region,
        "AWS_ENDPOINT_URL": endpoint,
    }
    return Store(kube, litellm, "s3", env)


@pytest.fixture(scope="session")
def backup_store(kube: Kube, litellm: str, values: dict) -> Store:
    """The backup destination, in whichever protocol it speaks, reached from
    the LiteLLM pod with the destination Secret's credentials.

    Store lays its env over the pod's own, which may hold the application
    store's settings, so every variable the destination needs is set here, the
    endpoint included (empty for AWS itself).
    """
    backup = values["backup"]
    if not backup["enabled"]:
        pytest.skip("backup.enabled is false in this release")
    destination = backup["destination"]
    secret = destination["existingSecret"]
    if destination["protocol"] == "azureBlob":
        env = {
            "AZURE_STORAGE_CONNECTION_STRING": kube.secret(secret, "connection-string")
        }
        return Store(kube, litellm, "azureBlob", env)
    s3 = destination["s3"]
    env = {
        "AWS_ACCESS_KEY_ID": kube.secret(secret, "access-key"),
        "AWS_SECRET_ACCESS_KEY": kube.secret(secret, "secret-key"),
        "AWS_DEFAULT_REGION": s3["region"],
        "AWS_ENDPOINT_URL": s3["endpoint"],
    }
    return Store(kube, litellm, "s3", env)


@pytest.fixture(scope="session")
def chat(litellm_url: str):
    """`chat(key, model, url=None)`: one chat completion; url defaults to LiteLLM's."""

    def send(key: str, model: str, url: str | None = None) -> httpx.Response:
        return httpx.post(
            f"{url or litellm_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={"model": model, "messages": [{"role": "user", "content": "Hi"}]},
            timeout=120,
        )

    return send
