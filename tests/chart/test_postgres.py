"""PostgreSQL: a CloudNativePG Cluster or the site's own server, one setup Job
for both, and the helpers every service uses to reach its database."""

from __future__ import annotations

import re
from base64 import b64decode

from .helm import (
    EXTERNAL_PG,
    PRODUCTION,
    env_of,
    find,
    merge,
    render,
    render_error,
)

OPERAND_DIGEST = (
    "sha256:1c5cf41945f978ab5d0147b48f73f5b39baa06c6c7e369726a25645c69db834f"
)
URL_SAFE = re.compile(r"[A-Za-z0-9._~-]+")


def setup_job(docs: list[dict]) -> dict:
    """The setup Job's pod spec."""
    return find(docs, "Job", "postgres-setup")["spec"]["template"]["spec"]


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


# --- The setup Job -----------------------------------------------------------------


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


def test_a_database_name_that_breaks_a_url_is_refused():
    err = render_error({"postgres": {"databases": {"litellm": "llm/db"}}})
    assert "postgres.databases.litellm" in err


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
