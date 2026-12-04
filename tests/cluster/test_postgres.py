"""PostgreSQL as the release runs it: the setup Job made each service a login
that reaches its own database and no other's, and it can run again."""

from __future__ import annotations

import json
import subprocess
import uuid

import pytest

from chart.helm import CHART

from .conftest import NAMESPACE, RELEASE, Kube

SETUP_SELECTOR = (
    f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=postgres-setup"
)

# Try each database in DATABASES with the login in PGUSER, one line per database.
CHECK = """
for db in $DATABASES; do
    if out="$(PGDATABASE="$db" psql -X -At -c 'SELECT current_user' 2>&1)"; then
        echo "OK $db $out"
    else
        echo "DENIED $db $(printf '%s' "$out" | head -n 1)"
    fi
done
"""


def setup_job(kube: Kube) -> dict:
    jobs = kube.json("get", "jobs", "-l", SETUP_SELECTOR)["items"]
    assert len(jobs) == 1, [j["metadata"]["name"] for j in jobs]
    return jobs[0]


def services(values: dict) -> list[str]:
    return ["litellm", "mlflow"] if values["mlflow"]["enabled"] else ["litellm"]


def run_as_login(kube: Kube, job: dict, service: str, databases: list[str]) -> str:
    """Run CHECK in a pod made from the setup Job's, logged in as `service`."""
    pod = json.loads(json.dumps(job["spec"]["template"]))
    pod["metadata"] = {"labels": {"app.kubernetes.io/name": "login-check"}}
    container = pod["spec"]["containers"][0]
    env = {var["name"]: var for var in container["env"]}
    s = service.upper()
    kept = [
        env[name]
        for name in ("PGHOST", "PGPORT", "PGSSLMODE", "PGSSLROOTCERT", "HOME")
        if name in env
    ]
    container["env"] = [
        *kept,
        {"name": "PGUSER", "valueFrom": env[f"LOGIN_{s}_USERNAME"]["valueFrom"]},
        {"name": "PGPASSWORD", "valueFrom": env[f"LOGIN_{s}_PASSWORD"]["valueFrom"]},
        {"name": "DATABASES", "value": " ".join(databases)},
    ]
    container["command"] = ["bash", "-c", CHECK]
    name = f"login-check-{service}-{uuid.uuid4().hex[:6]}"
    check = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {"name": name},
        "spec": {"backoffLimit": 0, "ttlSecondsAfterFinished": 600, "template": pod},
    }
    kube.run("apply", "-f", "-", input=json.dumps(check))
    try:
        kube.wait_job(name, timeout=300)
        return kube.run("logs", f"job/{name}")
    finally:
        kube.run("delete", "job", name, "--wait=false", check=False)


def test_each_login_reaches_only_its_own_database(kube: Kube, values: dict) -> None:
    pg = values["postgres"]
    if pg["mode"] == "external" and pg["external"]["sharedLogin"]:
        pytest.skip("every service uses the admin login")
    job = setup_job(kube)
    # `helm --wait` returns before the Job has made the logins.
    kube.wait_job(job["metadata"]["name"])
    databases = {s: pg["databases"][s] for s in services(values)}
    env = {
        v["name"]: v for v in job["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    for service, own in databases.items():
        log = run_as_login(kube, job, service, list(databases.values()))
        lines = {line.split()[1]: line for line in log.splitlines() if line.strip()}
        ref = env[f"LOGIN_{service.upper()}_USERNAME"]["valueFrom"]["secretKeyRef"]
        username = kube.secret(ref["name"], ref["key"])
        assert lines[own] == f"OK {own} {username}", log
        for other in set(databases.values()) - {own}:
            assert lines[other].startswith(f"DENIED {other}"), log
            assert "permission denied for database" in lines[other], log


def test_the_setup_job_can_run_again(kube: Kube) -> None:
    kube.run("delete", "job", setup_job(kube)["metadata"]["name"], "--wait=true")
    result = subprocess.run(
        [
            "helm",
            "upgrade",
            RELEASE,
            str(CHART),
            "-n",
            NAMESPACE,
            "--reuse-values",
            "--wait",
            "--timeout",
            "10m",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    name = setup_job(kube)["metadata"]["name"]
    kube.wait_job(name)
    assert "databases ready" in kube.run("logs", f"job/{name}")
