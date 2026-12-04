"""LiteLLM serves the config's models from every replica, after one migration
Job per image."""

from __future__ import annotations

import json
import subprocess
import time

import httpx
import pytest

from chart.helm import CHART

from .conftest import NAMESPACE, RELEASE, Kube

MIGRATIONS = (
    f"app.kubernetes.io/instance={RELEASE},"
    "app.kubernetes.io/component=litellm-migrations"
)


def migration_jobs(kube: Kube) -> dict[str, str]:
    """Each migration Job's name and uid."""
    items = kube.json("get", "jobs", "-l", MIGRATIONS)["items"]
    return {j["metadata"]["name"]: j["metadata"]["uid"] for j in items}


def test_readiness(litellm_url: str) -> None:
    r = httpx.get(f"{litellm_url}/health/readiness", timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["db"] == "connected", r.text


def test_chat_on_the_config_model(chat, master_key: str) -> None:
    r = chat(master_key, "mock-gpt")
    assert r.status_code == 200, r.text
    assert r.json()["choices"][0]["message"]["content"] == "Hello from llmoxie on k3s"


def test_two_replicas_are_ready(kube: Kube, values: dict, litellm: str) -> None:
    status = kube.json("get", litellm)["status"]
    assert status.get("readyReplicas", 0) == values["litellm"]["replicas"], status


def test_migrations_ran_in_one_job(kube: Kube, fullname: str, litellm: str) -> None:
    jobs = migration_jobs(kube)
    assert len(jobs) == 1, jobs
    (name,) = jobs
    assert name.startswith(f"{fullname}-litellm-migrations-")
    kube.wait_job(name)
    assert kube.json("get", "job", name)["status"]["succeeded"] == 1
    # The replicas never migrated themselves.
    selector = (
        f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=litellm"
    )
    for pod in kube.json("get", "pods", "-l", selector)["items"]:
        log = kube.run("logs", pod["metadata"]["name"], "-c", "litellm", "--tail=-1")
        assert "migrate deploy" not in log, pod["metadata"]["name"]


def test_an_unchanged_upgrade_adds_no_job(kube: Kube, fullname: str) -> None:
    before = migration_jobs(kube)
    assert before, "no migration Job to compare against"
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
    # The same Job, not a new one under the same name.
    assert migration_jobs(kube) == before


REDIS_CLIENTS = """
import json, os, redis
r = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]),
                password=os.environ["REDIS_PASSWORD"],
                ssl=os.environ.get("REDIS_SSL", "").lower() == "true")
me = str(r.client_id())
print(json.dumps([c["addr"] for c in r.client_list() if str(c["id"]) != me]))
"""


def test_litellm_holds_a_redis_connection(
    kube: Kube, values: dict, litellm: str
) -> None:
    if values["redis"]["mode"] == "disabled":
        pytest.skip("redis.mode is disabled")
    selector = (
        f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=litellm"
    )
    # A Redis outside the cluster may see a pod's connection come from its
    # node, when the pod network is translated on the way out.
    ips = {
        p["status"][field]
        for p in kube.json("get", "pods", "-l", selector)["items"]
        for field in ("podIP", "hostIP")
    }
    # Every other client Redis sees; the probe's own connection is left out.
    clients = json.loads(kube.exec_python(litellm, REDIS_CLIENTS))
    holding = {addr.rsplit(":", 1)[0] for addr in clients} & ips
    assert holding, f"no LiteLLM pod ({sorted(ips)}) among Redis clients {clients}"


def _upgrade(*sets: str) -> None:
    """`helm upgrade --reuse-values` with each `--set`."""
    args = [a for s in sets for a in ("--set", s)]
    result = subprocess.run(
        ["helm", "upgrade", RELEASE, str(CHART), "-n", NAMESPACE, "--reuse-values"]
        + args
        + ["--wait", "--timeout", "15m"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def _settle(kube: Kube, litellm: str, before: dict[str, str]) -> str:
    """Wait until the only migration Job is a new one that completed and the
    Deployment's rollout is done; that Job's name."""
    deadline = time.monotonic() + 600
    while True:
        jobs = migration_jobs(kube)
        new = [name for name, uid in jobs.items() if uid not in before.values()]
        if new and len(jobs) == 1:
            break
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"expected one new migration Job in place of {sorted(before)} "
                f"within 600s; have {sorted(jobs)}"
            )
        time.sleep(2)
    (name,) = new
    kube.wait_job(name, timeout=900)
    # The replicas start only once the Job has recorded every migration.
    kube.run("rollout", "status", litellm, "--timeout=900s")
    return name


@pytest.mark.replaces_litellm_pods
def test_an_image_change_runs_a_new_job_and_rolls_out(
    kube: Kube, values: dict, fullname: str, litellm: str, master_key: str, chat
) -> None:
    # The same bytes under a new image string: the running image's digest.
    image = values["litellm"]["image"]
    before = migration_jobs(kube)
    assert len(before) == 1, before
    pod = kube.json(
        "get",
        "pods",
        "-l",
        f"app.kubernetes.io/instance={RELEASE},app.kubernetes.io/component=litellm",
    )["items"][0]
    (status,) = [
        c for c in pod["status"]["containerStatuses"] if c["name"] == "litellm"
    ]
    digest = status["imageID"].rpartition("@")[2]
    assert digest.startswith("sha256:"), status["imageID"]
    if digest == image["digest"]:
        pytest.skip("the release already names the LiteLLM image by its digest")

    _upgrade(f"litellm.image.digest={digest}")
    try:
        job = _settle(kube, litellm, before)
        assert job not in before, f"the migration Job kept its name {job}"
        deployment = kube.json("get", litellm)
        (container,) = [
            c
            for c in deployment["spec"]["template"]["spec"]["containers"]
            if c["name"] == "litellm"
        ]
        assert container["image"].endswith(f"@{digest}"), container["image"]
        status = deployment["status"]
        assert status.get("updatedReplicas") == values["litellm"]["replicas"], status
        # The session's port-forward reached a replica that is gone.
        with kube.port_forward(f"{fullname}-litellm", 4000) as url:
            r = chat(master_key, "mock-gpt", url=url)
        assert r.status_code == 200, r.text
    finally:
        # Back to the suite's values, settled, for whatever runs next.
        after = migration_jobs(kube)
        _upgrade(f"litellm.image.digest={image['digest']}")
        _settle(kube, litellm, after)
