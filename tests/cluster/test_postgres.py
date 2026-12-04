"""PostgreSQL as the release runs it: the setup Job made each service a login
that reaches its own database and no other's, and it can run again."""

from __future__ import annotations

import subprocess

from chart.helm import CHART

from .conftest import NAMESPACE, RELEASE, Kube

SETUP_SELECTOR = (
    f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=postgres-setup"
)


def setup_job(kube: Kube) -> dict:
    jobs = kube.json("get", "jobs", "-l", SETUP_SELECTOR)["items"]
    assert len(jobs) == 1, [j["metadata"]["name"] for j in jobs]
    return jobs[0]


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
