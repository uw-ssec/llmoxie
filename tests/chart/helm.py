"""Render harness for the llmoxie Helm chart: `helm template` driven from pytest.

Every render uses release `llmoxie` in namespace `llmoxie`, so the chart's
fullname is `llmoxie` and object names are `llmoxie-<name>`, unless a test
passes `release=`.
"""

from __future__ import annotations

import copy
import re
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml

CHART: Path = Path(__file__).resolve().parents[2] / "charts" / "llmoxie"
RELEASE = "llmoxie"
NAMESPACE = "llmoxie"
KUBE_VERSION = "1.35.0"

# The CRD kinds the chart renders, which a cluster with the CloudNativePG
# operator and the Barman Cloud plugin serves.
API_VERSIONS: tuple[str, ...] = (
    "postgresql.cnpg.io/v1/Cluster",
    "postgresql.cnpg.io/v1/ScheduledBackup",
    "barmancloud.cnpg.io/v1/ObjectStore",
)

# The local and CI stacks: the chart generates its secrets and backs up nothing.
LOCAL: dict = {
    "secrets": {"generate": True},
    "backup": {"enabled": False},
}

# A site: every Secret already exists, and backups go to an S3 bucket.
PRODUCTION: dict = {
    "secrets": {"generate": False},
    "litellm": {"keys": {"existingSecret": "site-litellm-keys"}},
    "postgres": {
        "logins": {
            "litellm": {"existingSecret": "site-db-litellm"},
            "mlflow": {"existingSecret": "site-db-mlflow"},
        },
        "external": {"existingSecret": "site-postgres"},
    },
    "redis": {
        "bundled": {"existingSecret": "site-redis"},
        "external": {"existingSecret": "site-redis"},
    },
    "objectStorage": {
        "bundled": {"existingSecret": "site-object-storage"},
        "s3": {"existingSecret": "site-object-storage"},
        "azureBlob": {"existingSecret": "site-object-storage"},
    },
    "backup": {
        "enabled": True,
        "destination": {
            "protocol": "s3",
            "existingSecret": "site-backup",
            "s3": {"bucket": "pg-backups"},
        },
    },
}

# The site's own PostgreSQL server, over the local base.
EXTERNAL_PG: dict = {
    "postgres": {"mode": "external", "external": {"existingSecret": "site-postgres"}},
}

# The site's own S3 store (AWS itself: no endpoint), over the local base.
S3_STORAGE: dict = {
    "objectStorage": {"mode": "s3", "s3": {"existingSecret": "site-object-storage"}},
}

# The site's own Azure storage account, over the local base.
AZURE_STORAGE: dict = {
    "objectStorage": {
        "mode": "azureBlob",
        "azureBlob": {
            "existingSecret": "site-object-storage",
            "accountName": "siteaccount",
        },
    },
}

# The site's own Redis, over the local base.
EXTERNAL_REDIS: dict = {
    "redis": {
        "mode": "external",
        "external": {
            "host": "redis.site.example",
            "port": 6380,
            "existingSecret": "site-redis",
        },
    },
}

# No Redis at all, which leaves LiteLLM one replica, over the local base.
NO_REDIS: dict = {
    "redis": {"mode": "disabled"},
    "litellm": {"replicas": 1},
}

# Backups to a site's S3-compatible store (one with an endpoint), over the
# local base.
BACKUP_S3: dict = {
    "backup": {
        "enabled": True,
        "destination": {
            "protocol": "s3",
            "existingSecret": "site-backup",
            "s3": {"endpoint": "https://s3.backup.example", "bucket": "pg-backups"},
        },
    },
}

# Backups to a site's Azure storage account, over the local base.
BACKUP_AZURE: dict = {
    "backup": {
        "enabled": True,
        "destination": {
            "protocol": "azureBlob",
            "existingSecret": "site-backup",
            "azureBlob": {"container": "pg-backups", "accountName": "siteaccount"},
        },
    },
}

# Bundled PostgreSQL rebuilt from the archive of the Cluster it replaces, as it
# was at a moment, and archiving under a new server name; over the local base.
RECOVERY: dict = {
    "backup": {
        **BACKUP_S3["backup"],
        "continuous": {"serverName": "llmoxie-postgres-r1"},
    },
    "postgres": {
        "bundled": {
            "recovery": {
                "enabled": True,
                "sourceServerName": "llmoxie-postgres",
                "targetTime": "2026-12-01T10:30:00Z",
            }
        }
    },
}

# Every backup object at once: continuous backup, a dump of each database, and
# a restore Job, with LiteLLM stopped as a restore of its database needs; over
# the local base.
BACKUP_ALL: dict = {
    "litellm": {"replicas": 0},
    "backup": {
        **BACKUP_S3["backup"],
        "pgDump": {
            "enabled": True,
            "restore": {
                "enabled": True,
                "dumpKey": "litellm_db/2026-12-01T02-00-00Z.dump",
            },
        },
    },
}

MODE_MATRIX: list = [
    pytest.param(LOCAL, id="local"),
    pytest.param(PRODUCTION, id="production"),
    pytest.param(EXTERNAL_PG, id="external-postgres"),
    pytest.param(S3_STORAGE, id="s3-storage"),
    pytest.param(AZURE_STORAGE, id="azure-storage"),
    pytest.param(EXTERNAL_REDIS, id="external-redis"),
    pytest.param(NO_REDIS, id="no-redis"),
    pytest.param(BACKUP_ALL, id="backup-s3"),
    pytest.param({**EXTERNAL_PG, **BACKUP_AZURE}, id="backup-azure-external-postgres"),
]

POD_TEMPLATE_KINDS = ("Deployment", "StatefulSet", "Job")


# Every Secret the chart reads: (values path, values that make it required).
# With generation off and `<path>` removed, the render must fail naming it.
REQUIRED_SECRETS: list[tuple[str, dict]] = [
    ("litellm.keys", {}),
    ("postgres.logins.litellm", {}),
    ("postgres.logins.mlflow", {}),
    ("postgres.external", {"postgres": {"mode": "external"}}),
    ("redis.bundled", {}),
    (
        "redis.external",
        {"redis": {"mode": "external", "external": {"host": "redis.site.example"}}},
    ),
    ("objectStorage.bundled", {}),
    ("objectStorage.s3", {"objectStorage": {"mode": "s3"}}),
    ("objectStorage.azureBlob", {"objectStorage": {"mode": "azureBlob"}}),
    ("backup.destination", {}),
]


def merge(base: dict, override: dict) -> dict:
    """Deep-merge `override` onto a copy of `base`; maps merge, the rest replaces."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def backup_to(*, endpoint: str = "", bucket: str = "pg-backups") -> dict:
    """BACKUP_S3 with its S3 endpoint and bucket replaced."""
    return merge(
        BACKUP_S3,
        {"backup": {"destination": {"s3": {"endpoint": endpoint, "bucket": bucket}}}},
    )


def without(values: dict, path: str) -> dict:
    """A copy of `values` with the dotted key `path` removed, if present."""
    result = copy.deepcopy(values)
    *parents, last = path.split(".")
    node = result
    for key in parents:
        node = node.get(key)
        if not isinstance(node, dict):
            return result
    node.pop(last, None)
    return result


def _template(
    values: dict | None,
    *,
    base: dict = LOCAL,
    api_versions=API_VERSIONS,
    release: str = RELEASE,
    chart: Path = CHART,
) -> subprocess.CompletedProcess[str]:
    merged = merge(base, values or {})
    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as values_file:
        yaml.safe_dump(merged, values_file)
        values_file.flush()
        cmd = [
            "helm",
            "template",
            release,
            str(chart),
            "-n",
            NAMESPACE,
            "--kube-version",
            KUBE_VERSION,
            "-f",
            values_file.name,
        ]
        for api_version in api_versions:
            cmd += ["-a", api_version]
        return subprocess.run(cmd, capture_output=True, text=True, check=False)


def render(
    values: dict | None = None,
    *,
    base: dict = LOCAL,
    api_versions=API_VERSIONS,
    release: str = RELEASE,
    chart: Path = CHART,
) -> list[dict]:
    """Render the chart with `values` over `base` and return its documents.

    `chart` renders a copy of the chart instead, such as one a test adds a
    template to.
    """
    result = _template(
        values, base=base, api_versions=api_versions, release=release, chart=chart
    )
    assert result.returncode == 0, result.stderr
    return [doc for doc in yaml.safe_load_all(result.stdout) if doc]


def render_error(values: dict | None = None, **kw) -> str:
    """Render the chart expecting it to refuse, and return Helm's stderr."""
    result = _template(values, **kw)
    assert result.returncode != 0, "the chart rendered, but should have refused"
    return result.stderr


def _short(name: str) -> str:
    prefix = f"{RELEASE}-"
    return name.removeprefix(prefix)


def find(docs: list[dict], kind: str, name: str) -> dict:
    """The one `kind` named `llmoxie-<name>`, or `llmoxie-<name>-<8 hex>` for a hashed Job."""
    of_kind = [doc for doc in docs if doc["kind"] == kind]
    exact = [doc for doc in of_kind if _short(doc["metadata"]["name"]) == name]
    if exact:
        assert len(exact) == 1, f"{len(exact)} {kind}s named {name}"
        return exact[0]
    hashed = re.compile(rf"{re.escape(name)}-[0-9a-f]{{8}}")
    matches = [
        doc for doc in of_kind if hashed.fullmatch(_short(doc["metadata"]["name"]))
    ]
    assert len(matches) == 1, (
        f"{len(matches)} {kind}s named {name}; rendered: "
        f"{[doc['metadata']['name'] for doc in of_kind]}"
    )
    return matches[0]


def pod_specs(docs: list[dict]) -> Iterator[tuple[str, dict]]:
    """(name without the release prefix, pod spec) of every workload."""
    for doc in docs:
        if doc["kind"] in POD_TEMPLATE_KINDS:
            spec = doc["spec"]["template"]["spec"]
        elif doc["kind"] == "CronJob":
            spec = doc["spec"]["jobTemplate"]["spec"]["template"]["spec"]
        else:
            continue
        yield _short(doc["metadata"]["name"]), spec


def env_of(container: dict) -> dict[str, dict | str]:
    """A container's env by name: the literal `value`, otherwise the `valueFrom` dict."""
    return {
        var["name"]: var["value"] if "value" in var else var.get("valueFrom", "")
        for var in container.get("env", [])
    }
