"""PostgreSQL: a CloudNativePG Cluster or the site's own server, one setup Job
for both, and the helpers every service uses to reach its database."""

from __future__ import annotations

import re
import shutil
from base64 import b64decode
from pathlib import Path

import pytest
import yaml

from .helm import (
    CHART,
    EXTERNAL_PG,
    LOCAL,
    PRODUCTION,
    RECOVERY,
    env_of,
    find,
    merge,
    render,
    render_error,
)

OPERAND_DIGEST = (
    "sha256:1c5cf41945f978ab5d0147b48f73f5b39baa06c6c7e369726a25645c69db834f"
)
CA_PATH = "/etc/llmoxie/postgres-ca/ca.crt"
URL_SAFE = re.compile(r"[A-Za-z0-9._~-]+")

# A template that renders the PostgreSQL helpers for one service into a
# ConfigMap, so a test can read what a later service's container would get.
PROBE = """\
apiVersion: v1
kind: ConfigMap
metadata:
  name: probe
data:
  env: {{ include "llmoxie.postgres.env" (list $ "litellm") | quote }}
  url: {{ include "llmoxie.postgres.url" (list $ "litellm") | quote }}
  waitInit: {{ include "llmoxie.postgres.waitInit" (list $ "litellm" .Values.litellm.image) | quote }}
"""


def setup_job(docs: list[dict]) -> dict:
    """The setup Job's pod spec."""
    return find(docs, "Job", "postgres-setup")["spec"]["template"]["spec"]


@pytest.fixture
def probe(tmp_path: Path):
    """Render the helpers for the litellm service: (env by name, url, waitInit)."""
    chart = tmp_path / "llmoxie"
    shutil.copytree(CHART, chart)
    (chart / "templates" / "zz-probe.yaml").write_text(PROBE)

    def run(values: dict | None = None, **kw) -> tuple[dict, str, dict]:
        data = find(render(values, chart=chart, **kw), "ConfigMap", "probe")["data"]
        env = env_of({"env": yaml.safe_load(data["env"])})
        [init] = yaml.safe_load(data["waitInit"])
        return env, data["url"], init

    return run


# --- The bundled Cluster ---------------------------------------------------------


def test_bundled_cluster():
    c = find(render(), "Cluster", "postgres")
    assert c["spec"]["imageName"].endswith("@" + OPERAND_DIGEST)
    assert c["spec"]["enableSuperuserAccess"] is True
    assert (
        find(render(base=PRODUCTION), "Cluster", "postgres")["spec"]["instances"] == 3
    )


def test_the_bundled_cluster_outlives_the_release():
    # Uninstalling, or switching postgres.mode, must not take the database
    # and its volumes with it, as it does not take the object store's.
    c = find(render(), "Cluster", "postgres")
    assert c["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"


def test_bundled_cluster_sets_its_own_resources():
    # The workload-rule test cannot see the pods the operator makes, so the
    # Cluster carries requests and limits itself.
    resources = find(render(), "Cluster", "postgres")["spec"]["resources"]
    assert resources["requests"] and resources["limits"]
    custom = {
        "requests": {"cpu": "1", "memory": "2Gi"},
        "limits": {"cpu": "4", "memory": "4Gi"},
    }
    c = find(
        render({"postgres": {"bundled": {"resources": custom}}}), "Cluster", "postgres"
    )
    assert c["spec"]["resources"] == custom


def test_bundled_without_the_operator_names_the_prerequisite():
    err = render_error(api_versions=())
    assert "CloudNativePG" in err and "postgresql.cnpg.io/v1" in err


def test_bundled_setup_job_reaches_the_cluster_as_its_superuser():
    env = env_of(setup_job(render())["containers"][0])
    assert env["PGHOST"] == "llmoxie-postgres-rw"
    assert env["PGPORT"] == "5432"
    assert env["PGSSLMODE"] == "require"
    assert env["PGDATABASE"] == "postgres"
    for var, key in {"PGUSER": "username", "PGPASSWORD": "password"}.items():
        assert env[var]["secretKeyRef"] == {
            "name": "llmoxie-postgres-superuser",
            "key": key,
        }


# --- The site's own server ---------------------------------------------------------


def test_external_renders_no_cluster_and_reads_the_secret():
    docs = render(EXTERNAL_PG)
    assert not [d for d in docs if d["kind"] == "Cluster"]
    env = env_of(setup_job(docs)["containers"][0])
    for var, key in {
        "PGHOST": "host",
        "PGPORT": "port",
        "PGUSER": "username",
        "PGPASSWORD": "password",
        "PGSSLMODE": "sslmode",
    }.items():
        assert env[var]["secretKeyRef"] == {"name": "site-postgres", "key": key}
    assert "PGSSLROOTCERT" not in env


def test_external_needs_no_operator():
    render(EXTERNAL_PG, api_versions=())


def test_external_server_secret_is_never_generated():
    err = render_error({"postgres": {"mode": "external"}})  # generation on
    assert "postgres.external.existingSecret" in err


def test_ca_bundle_is_mounted_and_named_in_the_url(probe):
    with_ca = merge(EXTERNAL_PG, {"postgres": {"external": {"caBundle": True}}})
    pod = setup_job(render(with_ca))
    container = pod["containers"][0]
    assert env_of(container)["PGSSLROOTCERT"] == CA_PATH
    [mount] = [m for m in container["volumeMounts"] if m["name"] == "postgres-ca"]
    assert mount["mountPath"] == str(Path(CA_PATH).parent)
    [volume] = [v for v in pod["volumes"] if v["name"] == "postgres-ca"]
    assert volume["secret"]["secretName"] == "site-postgres"
    assert volume["secret"]["items"] == [{"key": "ca.crt", "path": "ca.crt"}]

    env, url, init = probe(with_ca)
    assert env["PGSSLROOTCERT"] == CA_PATH
    assert url.endswith("?sslmode=$(PGSSLMODE)&sslrootcert=$(PGSSLROOTCERT)")
    assert "postgres-ca" in [m["name"] for m in init["volumeMounts"]]

    _, url, _ = probe(EXTERNAL_PG)
    assert url.endswith("?sslmode=$(PGSSLMODE)")


# --- The helpers -------------------------------------------------------------------


def test_service_env_and_url_use_the_services_own_login(probe):
    env, url, init = probe()
    assert env["PGHOST"] == "llmoxie-postgres-rw"
    assert env["PGDATABASE"] == "litellm_db"
    for var, key in {"PGUSER": "username", "PGPASSWORD": "password"}.items():
        assert env[var]["secretKeyRef"] == {"name": "llmoxie-db-litellm", "key": key}
    assert url == (
        "postgresql://$(PGUSER):$(PGPASSWORD)@$(PGHOST):$(PGPORT)/litellm_db"
        "?sslmode=$(PGSSLMODE)"
    )
    assert init["command"][-1] == "/opt/llmoxie/wait_for_db.py"
    assert env_of(init) == env


# --- The setup Job -----------------------------------------------------------------


def test_setup_job_covers_only_enabled_services():
    assert env_of(setup_job(render())["containers"][0])["SERVICES"] == "litellm mlflow"
    env = env_of(setup_job(render({"mlflow": {"enabled": False}}))["containers"][0])
    assert env["SERVICES"] == "litellm"
    assert not [var for var in env if "MLFLOW" in var]


def test_setup_job_creates_each_services_login():
    env = env_of(setup_job(render())["containers"][0])
    assert env["CREATE_LOGINS"] == "true"
    for service in ("litellm", "mlflow"):
        s = service.upper()
        secret = f"llmoxie-db-{service}"
        assert env[f"LOGIN_{s}_SECRET"] == secret
        for key in ("username", "password"):
            assert env[f"LOGIN_{s}_{key.upper()}"]["secretKeyRef"] == {
                "name": secret,
                "key": key,
            }


def test_shared_login(probe):
    shared = merge(EXTERNAL_PG, {"postgres": {"external": {"sharedLogin": True}}})
    docs = render(shared)
    env = env_of(setup_job(docs)["containers"][0])
    assert env["CREATE_LOGINS"] == "false"
    assert env["ADMIN_SECRET"] == "site-postgres"
    assert not [var for var in env if var.startswith("LOGIN_")]
    assert not [
        d for d in docs if d["kind"] == "Secret" and "-db-" in d["metadata"]["name"]
    ]
    service_env, _, _ = probe(shared)
    assert service_env["PGUSER"]["secretKeyRef"] == {
        "name": "site-postgres",
        "key": "username",
    }
    assert service_env["PGDATABASE"] == "litellm_db"


def test_generated_logins_are_url_safe():
    s = find(render(), "Secret", "db-litellm")
    assert b64decode(s["data"]["username"]) == b"litellm"
    password = b64decode(s["data"]["password"]).decode()
    assert URL_SAFE.fullmatch(password) and len(password) >= 32
    assert s["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"


def test_setup_job_off_requires_every_login_secret():
    off = {"postgres": {"setupJob": {"enabled": False}}}
    err = render_error(off)  # generation on cannot make a login that exists
    assert "postgres.logins.litellm" in err
    docs = render(base=merge(PRODUCTION, off))
    assert not [
        d
        for d in docs
        if d["kind"] == "Job" and "postgres-setup" in d["metadata"]["name"]
    ]


def test_database_names_are_values(probe):
    named = {"postgres": {"databases": {"litellm": "llm"}}}
    env = env_of(setup_job(render(named))["containers"][0])
    assert env["DB_LITELLM_NAME"] == "llm"
    assert env["DB_MLFLOW_NAME"] == "mlflow_db"
    service_env, url, _ = probe(named)
    assert service_env["PGDATABASE"] == "llm"
    assert "/llm?" in url


def test_a_database_name_that_breaks_a_url_is_refused():
    err = render_error({"postgres": {"databases": {"litellm": "llm/db"}}})
    assert "postgres.databases.litellm" in err


def test_setup_job_name_changes_with_its_spec():
    name = find(render(), "Job", "postgres-setup")["metadata"]["name"]
    other = {"postgres": {"databases": {"mlflow": "tracking"}}}
    assert find(render(other), "Job", "postgres-setup")["metadata"]["name"] != name
    assert find(render(), "Job", "postgres-setup")["metadata"]["name"] == name


# The setup Job's names before a point-in-time recovery reached it (05ad320),
# with the script that changes CONNECT grants as the owner (69b4283).
# An existing release whose name moves gets a new Job on its next upgrade.
SETUP_NAME_AT_05AD320 = {
    "local": "llmoxie-postgres-setup-b959778e",
    "production": "llmoxie-postgres-setup-db7d7d09",
    "external-postgres": "llmoxie-postgres-setup-922d0398",
}

# The migration Job's names under recovery at 05ad320, which this must not move.
MIGRATIONS_UNDER_RECOVERY_AT_05AD320 = {
    "recovery": "llmoxie-litellm-migrations-affddab1",
    "other-time": "llmoxie-litellm-migrations-e5ff9f2c",
    "end": "llmoxie-litellm-migrations-c18f6d80",
    "other-source": "llmoxie-litellm-migrations-72ee90cd",
}


def recovery_variants() -> dict[str, dict]:
    variants = {"recovery": RECOVERY}
    for label, change in (
        ("other-time", {"targetTime": "2026-12-01T11:00:00Z"}),
        ("end", {"targetTime": ""}),
        ("other-source", {"sourceServerName": "llmoxie-postgres-r1"}),
    ):
        values = merge(RECOVERY, {"postgres": {"bundled": {"recovery": change}}})
        if label == "other-source":
            values = merge(
                values,
                {"backup": {"continuous": {"serverName": "llmoxie-postgres-r2"}}},
            )
        variants[label] = values
    return variants


def job_names(docs: list[dict]) -> tuple[str, str]:
    """The setup Job's name and the migration Job's."""
    return (
        find(docs, "Job", "postgres-setup")["metadata"]["name"],
        find(docs, "Job", "litellm-migrations")["metadata"]["name"],
    )


def test_without_recovery_the_setup_job_name_has_not_moved():
    for label, values, base in (
        ("local", None, LOCAL),
        ("production", None, PRODUCTION),
        ("external-postgres", EXTERNAL_PG, LOCAL),
    ):
        job = find(render(values, base=base), "Job", "postgres-setup")
        assert job["metadata"]["name"] == SETUP_NAME_AT_05AD320[label], label
        assert "annotations" not in job["spec"]["template"]["metadata"], label
    # Recovery values that are set but off move nothing either.
    off = merge(RECOVERY, {"postgres": {"bundled": {"recovery": {"enabled": False}}}})
    assert job_names(render(off))[0] == SETUP_NAME_AT_05AD320["local"]
    # Recovery is the bundled Cluster's; a site's own server ignores it.
    external = merge(
        merge(RECOVERY, EXTERNAL_PG), {"backup": {"continuous": {"serverName": ""}}}
    )
    assert job_names(render(external))[0] == SETUP_NAME_AT_05AD320["external-postgres"]


def test_recovery_gives_the_setup_job_a_new_name():
    # A recovered server may predate a login, its password or a database, so
    # the setup Job runs against it, as the migration Job does.
    names = {label: job_names(render(v)) for label, v in recovery_variants().items()}
    setup = {label: pair[0] for label, pair in names.items()}
    assert SETUP_NAME_AT_05AD320["local"] not in setup.values()
    assert len(set(setup.values())) == len(setup), setup  # each target its own
    assert job_names(render(RECOVERY))[0] == setup["recovery"]  # nothing random
    # The migration Job's names are what they were.
    migrations = {label: pair[1] for label, pair in names.items()}
    assert migrations == MIGRATIONS_UNDER_RECOVERY_AT_05AD320
    # Both pods carry one identity, where a person can read it.
    docs = render(RECOVERY)
    setup_pod = find(docs, "Job", "postgres-setup")["spec"]["template"]["metadata"]
    migrations_pod = find(docs, "Job", "litellm-migrations")["spec"]["template"]
    assert setup_pod["annotations"] == migrations_pod["metadata"]["annotations"]
    assert setup_pod["annotations"] == {
        "llmoxie/recovery": "llmoxie-postgres@2026-12-01T10:30:00Z"
    }


def test_setup_job_runs_as_a_fixed_non_root_user():
    # The backup image's own user is not relied on.
    pod = setup_job(render())
    assert pod["securityContext"]["runAsUser"] > 0
    assert pod["securityContext"]["runAsNonRoot"] is True


def test_scripts_are_served_from_one_configmap():
    cm = find(render(), "ConfigMap", "scripts")
    assert {"db_setup.sh", "wait_for_db.py"} <= cm["data"].keys()
    pod = setup_job(render())
    [volume] = [v for v in pod["volumes"] if v["name"] == "scripts"]
    assert volume["configMap"]["name"] == "llmoxie-scripts"


def test_postgres_mode_must_be_named():
    # Helm drops a key set to null before the schema runs.
    assert "postgres.mode" in render_error({"postgres": {"mode": None}})
