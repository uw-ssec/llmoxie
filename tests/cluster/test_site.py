"""The site's own PostgreSQL: every service reaches the server over TLS, and
the pg_dump client matches the server's major version. Skipped unless
postgres.mode is external."""

from __future__ import annotations

import json
import re
import time
import uuid

import httpx
import pytest

from .conftest import Kube, Store
from .backups import bucket as _bucket
from .backups import pg_dump_on as _pg_dump_on
from .test_postgres import setup_job

# The site's server is PostgreSQL 16; Debian's layout in the backup image.
DUMP_CLIENT = "/usr/lib/postgresql/16/bin/pg_dump"
# Each service's connections, other than this query's own.
SSL_BY_LOGIN = """
SELECT a.usename, s.ssl
FROM pg_stat_activity a JOIN pg_stat_ssl s USING (pid)
WHERE a.pid <> pg_backend_pid() AND a.usename IN ({logins})
"""


@pytest.fixture(scope="module", autouse=True)
def external(values: dict) -> None:
    mode = values["postgres"]["mode"]
    if mode != "external":
        pytest.skip(f"postgres.mode is {mode}; these tests need the site's own server")


def as_admin(kube: Kube, job: dict, sql: str) -> str:
    """Run `sql` with psql as the setup Job's admin login, in a pod made from
    that Job's, so it carries the same server, TLS settings and CA."""
    pod = json.loads(json.dumps(job["spec"]["template"]))
    pod["metadata"] = {"labels": {"app.kubernetes.io/name": "admin-query"}}
    container = pod["spec"]["containers"][0]
    env = {var["name"]: var for var in container["env"]}
    names = ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGSSLMODE", "PGSSLROOTCERT")
    container["env"] = [
        *(env[name] for name in names if name in env),
        {"name": "HOME", "value": "/tmp"},
        {"name": "PGDATABASE", "value": "postgres"},
        {"name": "SQL", "value": sql},
    ]
    container["command"] = [
        "bash",
        "-c",
        'psql -X -At -F " " -v ON_ERROR_STOP=1 -c "$SQL"',
    ]
    name = f"admin-query-{uuid.uuid4().hex[:6]}"
    query = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 600, "template": pod},
    }
    kube.run("apply", "-f", "-", input=json.dumps(query))
    try:
        kube.wait_job(name, timeout=300)
        return kube.run("logs", f"job/{name}")
    finally:
        kube.run("delete", "job", name, "--wait=false", check=False)


def login_names(kube: Kube, job: dict, services: list[str]) -> dict[str, str]:
    """Each service's login name, as the setup Job reads it."""
    env = {
        v["name"]: v for v in job["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    names = {}
    for service in services:
        var = env.get(f"LOGIN_{service.upper()}_USERNAME", env["PGUSER"])
        ref = var["valueFrom"]["secretKeyRef"]
        names[service] = kube.secret(ref["name"], ref["key"])
    return names


def test_every_service_talks_tls_to_postgres(
    request: pytest.FixtureRequest, kube: Kube, values: dict, litellm_url: str
) -> None:
    # Each service holds a pooled connection once it has used its database.
    services = ["litellm"]
    r = httpx.get(f"{litellm_url}/health/readiness", timeout=30)
    assert r.status_code == 200, r.text
    if values["mlflow"]["enabled"]:
        services.append("mlflow")
        mlflow_url = request.getfixturevalue("mlflow_url")
        r = httpx.post(
            f"{mlflow_url}/api/2.0/mlflow/experiments/search",
            json={"max_results": 1},
            timeout=30,
        )
        assert r.status_code == 200, r.text

    job = setup_job(kube)
    kube.wait_job(job["metadata"]["name"])
    logins = login_names(kube, job, services)
    quoted = ", ".join("'" + name.replace("'", "''") + "'" for name in logins.values())
    sql = SSL_BY_LOGIN.format(logins=quoted)

    deadline = time.monotonic() + 180
    while True:
        rows = [line.split() for line in as_admin(kube, job, sql).splitlines() if line]
        seen = {user for user, _ in rows}
        if set(logins.values()) <= seen or time.monotonic() >= deadline:
            break
        time.sleep(5)
    for service, name in logins.items():
        assert name in seen, (
            f"no connection of {service} ({name}) on the server: {rows}"
        )
    plain = [row for row in rows if row[1] != "t"]
    assert not plain, f"connections without TLS: {plain}"


def test_the_dump_client_is_16(
    kube: Kube, backup_store: Store, values: dict, fullname: str
) -> None:
    if not _pg_dump_on(values):
        pytest.skip("backup.pgDump is off in this release")
    # The dump reads the database the setup Job creates.
    kube.wait_job(setup_job(kube)["metadata"]["name"])
    job = f"{fullname}-pgdump-litellm-client-{uuid.uuid4().hex[:6]}"
    kube.run("create", "job", job, f"--from=cronjob/{fullname}-pgdump-litellm")
    try:
        kube.wait_job(job)
        log = kube.run("logs", f"job/{job}")
    finally:
        kube.run("delete", "job", job, "--wait=false", check=False)
    assert DUMP_CLIENT in log, log
    # The dump that client wrote is at the destination.
    bucket = _bucket(values)
    match = re.search(rf"→ \w+://{re.escape(bucket)}/(\S+\.dump)", log)
    assert match, log
    key = match[1]
    assert key in backup_store.list(bucket, key.rsplit("/", 1)[0] + "/"), log
