"""Object storage: a bundled RustFS, the site's own S3 store, or the site's own
Azure storage account, and the helpers every consumer uses to reach it."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from .helm import (
    AZURE_STORAGE,
    CHART,
    LOCAL,
    PRODUCTION,
    S3_STORAGE,
    env_of,
    find,
    merge,
    pod_specs,
    render,
    render_error,
)

RUSTFS_DIGEST = (
    "sha256:69bd3c4d8d79b74723bfd68c9fbd9085155d4d4b44a5a136d87502f3075cc68c"
)
STORE_URL = "http://llmoxie-object-storage:9000"

# A template that renders the storage helpers into a ConfigMap, so a test can
# read what a later consumer's container would get.
PROBE = """\
apiVersion: v1
kind: ConfigMap
metadata:
  name: probe
data:
  protocol: {{ include "llmoxie.objectStorage.protocol" . | quote }}
  env: {{ include "llmoxie.objectStorage.env" . | quote }}
  ensureInit: {{ include "llmoxie.objectStorage.ensureInit" (list $ .Values.objectStorage.buckets.mlflow .Values.mlflow.image) | quote }}
"""


@pytest.fixture
def probe(tmp_path: Path):
    """Render the helpers: (protocol, env by name, the ensureInit container)."""
    chart = tmp_path / "llmoxie"
    shutil.copytree(CHART, chart)
    (chart / "templates" / "zz-probe.yaml").write_text(PROBE)

    def run(values: dict | None = None, **kw) -> tuple[str, dict, dict]:
        data = find(render(values, chart=chart, **kw), "ConfigMap", "probe")["data"]
        env = env_of({"env": yaml.safe_load(data["env"])})
        [init] = yaml.safe_load(data["ensureInit"])
        return data["protocol"], env, init

    return run


def store(docs: list[dict]) -> dict:
    """The bundled store's pod spec."""
    return find(docs, "StatefulSet", "object-storage")["spec"]["template"]["spec"]


def secret_ref(name: str, key: str) -> dict:
    return {"secretKeyRef": {"name": name, "key": key}}


# --- The bundled RustFS ------------------------------------------------------------


def test_bundled_rustfs():
    c = find(render(), "StatefulSet", "object-storage")["spec"]["template"]["spec"][
        "containers"
    ][0]
    assert c["image"].startswith("docker.io/rustfs/rustfs:1.0.7@sha256:")
    assert c["image"].endswith("@" + RUSTFS_DIGEST)
    assert c["command"] == ["/usr/bin/rustfs"]
    assert (
        env_of(c)["RUSTFS_VOLUMES"] == "/data"
        and env_of(c)["RUSTFS_CONSOLE_ENABLE"] == "false"
    )
    assert c["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health"
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert {"/data", "/tmp", "/logs"} <= {m["mountPath"] for m in c["volumeMounts"]}


def test_bundled_rustfs_runs_as_its_image_user_on_its_own_volume():
    docs = render({"objectStorage": {"bundled": {"storage": {"size": "2Gi"}}}})
    pod = store(docs)
    assert pod["securityContext"]["runAsUser"] == 10001
    assert pod["securityContext"]["runAsGroup"] == 10001
    assert pod["securityContext"]["fsGroup"] == 10001
    volumes = {v["name"]: v for v in pod["volumes"]}
    mounts = {m["mountPath"]: m["name"] for m in pod["containers"][0]["volumeMounts"]}
    assert "emptyDir" in volumes[mounts["/tmp"]]
    assert "emptyDir" in volumes[mounts["/logs"]]
    sts = find(docs, "StatefulSet", "object-storage")["spec"]
    [claim] = sts["volumeClaimTemplates"]
    assert claim["metadata"]["name"] == mounts["/data"]
    assert claim["spec"]["resources"]["requests"]["storage"] == "2Gi"
    assert "storageClassName" not in claim["spec"]
    assert sts["replicas"] == 1


def test_bundled_rustfs_uses_the_named_storage_class():
    docs = render({"objectStorage": {"bundled": {"storage": {"storageClass": "fast"}}}})
    [claim] = find(docs, "StatefulSet", "object-storage")["spec"][
        "volumeClaimTemplates"
    ]
    assert claim["spec"]["storageClassName"] == "fast"


@pytest.mark.parametrize(
    "base,secret",
    [
        (LOCAL, "llmoxie-object-storage"),  # generated
        (PRODUCTION, "site-object-storage"),
    ],
    ids=["generated", "existing"],
)
def test_the_store_keys_come_from_the_secret(base, secret):
    env = env_of(store(render(base=base))["containers"][0])
    assert env["RUSTFS_ACCESS_KEY"] == secret_ref(secret, "access-key")
    assert env["RUSTFS_SECRET_KEY"] == secret_ref(secret, "secret-key")


def test_generated_store_keys():
    s = find(render(), "Secret", "object-storage")
    assert set(s["data"]) == {"access-key", "secret-key"}
    assert s["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"


def test_the_service_reaches_the_store():
    docs = render()
    svc = find(docs, "Service", "object-storage")
    [port] = svc["spec"]["ports"]
    assert port["port"] == 9000
    labels = find(docs, "StatefulSet", "object-storage")["spec"]["template"][
        "metadata"
    ]["labels"]
    assert svc["spec"]["selector"].items() <= labels.items()
    container = store(docs)["containers"][0]
    assert port["targetPort"] in {p["name"] for p in container["ports"]}


def test_bundled_store_resources_come_from_values():
    pod = store(
        render(
            {"objectStorage": {"bundled": {"resources": {"limits": {"memory": "3Gi"}}}}}
        )
    )
    assert pod["containers"][0]["resources"]["limits"]["memory"] == "3Gi"


# --- The site's own store ----------------------------------------------------------


@pytest.mark.parametrize("values", [S3_STORAGE, AZURE_STORAGE], ids=["s3", "azure"])
def test_s3_mode_renders_no_store(values):
    docs = render(values)
    names = {(d["kind"], d["metadata"]["name"]) for d in docs}
    for kind in ("StatefulSet", "Service", "Secret"):
        assert (kind, "llmoxie-object-storage") not in names


def test_aws_s3_leaves_the_endpoint_unset(probe):
    protocol, env, init = probe(S3_STORAGE)
    assert protocol == "s3"
    assert "AWS_ENDPOINT_URL" not in env
    assert "AWS_ENDPOINT_URL" not in env_of(init)
    for name, spec in pod_specs(render(S3_STORAGE)):
        for c in [*spec.get("initContainers", []), *spec["containers"]]:
            assert "AWS_ENDPOINT_URL" not in env_of(c), (name, c["name"])


def test_site_s3_store(probe):
    protocol, env, _ = probe(
        merge(
            S3_STORAGE,
            {
                "objectStorage": {
                    "s3": {"endpoint": "https://s3.site.example", "region": "site-1"}
                }
            },
        )
    )
    assert protocol == "s3"
    assert env == {
        "AWS_ACCESS_KEY_ID": secret_ref("site-object-storage", "access-key"),
        "AWS_SECRET_ACCESS_KEY": secret_ref("site-object-storage", "secret-key"),
        "AWS_DEFAULT_REGION": "site-1",
        "AWS_ENDPOINT_URL": "https://s3.site.example",
    }


def test_bundled_store_is_s3_against_its_own_service(probe):
    protocol, env, _ = probe()
    assert protocol == "s3"
    assert env["AWS_ENDPOINT_URL"] == STORE_URL
    assert env["AWS_ACCESS_KEY_ID"] == secret_ref(
        "llmoxie-object-storage", "access-key"
    )
    assert env["AWS_SECRET_ACCESS_KEY"] == secret_ref(
        "llmoxie-object-storage", "secret-key"
    )
    assert env["AWS_DEFAULT_REGION"]


def test_azure_blob_store(probe):
    protocol, env, _ = probe(AZURE_STORAGE)
    assert protocol == "azureBlob"
    assert env == {
        "AZURE_STORAGE_CONNECTION_STRING": secret_ref(
            "site-object-storage", "connection-string"
        )
    }


def test_azure_blob_needs_the_account_name():
    values = merge(AZURE_STORAGE, {"objectStorage": {"azureBlob": {"accountName": ""}}})
    assert "objectStorage.azureBlob.accountName" in render_error(values)


def test_object_storage_mode_must_be_named():
    # Helm drops a key set to null before the schema runs.
    assert "objectStorage.mode" in render_error({"objectStorage": {"mode": None}})


# --- The init container that makes a consumer's bucket -----------------------------


@pytest.mark.parametrize(
    "values,protocol",
    [({}, "s3"), (S3_STORAGE, "s3"), (AZURE_STORAGE, "azureBlob")],
    ids=["bundled", "s3", "azure"],
)
def test_ensure_init_creates_the_bucket_in_the_consumers_image(probe, values, protocol):
    _, env, init = probe(values)
    assert init["image"] == "ghcr.io/uw-ssec/llmoxie-mlflow:main"
    assert init["command"] == ["python", "/opt/llmoxie/ensure_bucket.py"]
    init_env = env_of(init)
    assert init_env["STORAGE_PROTOCOL"] == protocol
    assert init_env["BUCKET"] == "mlflow"
    assert env.items() <= init_env.items()
    assert {"name": "scripts", "mountPath": "/opt/llmoxie", "readOnly": True} in init[
        "volumeMounts"
    ]


def test_ensure_init_meets_the_workload_rules_on_its_own(probe):
    _, _, init = probe()
    assert init["resources"]["requests"] and init["resources"]["limits"]
    sc = init["securityContext"]
    assert sc["allowPrivilegeEscalation"] is False
    assert sc["capabilities"]["drop"] == ["ALL"]
    assert sc["runAsNonRoot"] is True
    assert sc["readOnlyRootFilesystem"] is True


def test_the_scripts_configmap_holds_ensure_bucket():
    cm = find(render(), "ConfigMap", "scripts")
    assert "ensure_bucket.py" in cm["data"]
