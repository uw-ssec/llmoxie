"""Backup helpers shared by test_backup.py and the restore drills."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable

from .conftest import Kube, Store

# Adding the plugin to a running Cluster restarts its instances, and the first
# base backup of an empty database takes a minute or two.
TIMEOUT = 900


def poll(check: Callable[[], str | None], timeout: int, waiting_for: str) -> None:
    """Call `check` until it returns None; fail with its last answer at the deadline.

    `check` raises to fail at once, and otherwise returns why it is still waiting.
    """
    deadline = time.monotonic() + timeout
    while True:
        why = check()
        if why is None:
            return
        if time.monotonic() >= deadline:
            raise AssertionError(f"no {waiting_for} after {timeout}s: {why}")
        time.sleep(5)


def wait_for_healthy_cluster(kube: Kube, name: str, instances: int) -> None:
    """Return once Cluster `name` is healthy with `instances` ready."""

    def healthy() -> str | None:
        status = kube.json("get", "cluster", name).get("status", {})
        phase = status.get("phase", "")
        ready = status.get("readyInstances", 0)
        if phase == "Cluster in healthy state" and ready == instances:
            return None
        return f"phase {phase!r}, {ready} of {instances} instances ready"

    poll(healthy, TIMEOUT, f"healthy Cluster {name}")


def _backups(kube: Kube, cluster: str) -> list[dict]:
    return [
        b
        for b in kube.json("get", "backups")["items"]
        if b["spec"]["cluster"]["name"] == cluster
    ]


def _phase(backup: dict) -> str:
    return backup.get("status", {}).get("phase", "")


def wait_for_completed_backup(kube: Kube, cluster: str) -> None:
    """Return once Cluster `cluster` has a completed base backup.

    The ScheduledBackup's immediate Backup, on a new Cluster. When backups are
    turned on for a running Cluster, that one races the restart that adds the
    plugin and fails; the next is not due until the schedule, so take one.
    """

    def settled() -> str | None:
        phases = [_phase(b) for b in _backups(kube, cluster)]
        if not phases or any(p not in ("completed", "failed") for p in phases):
            return f"Backups of {cluster}: {phases or 'none yet'}"
        return None

    poll(settled, TIMEOUT, f"finished Backup of {cluster}")
    if any(_phase(b) == "completed" for b in _backups(kube, cluster)):
        return
    name = f"{cluster}-test-{uuid.uuid4().hex[:6]}"
    backup = {
        "apiVersion": "postgresql.cnpg.io/v1",
        "kind": "Backup",
        "metadata": {"name": name},
        "spec": {
            "cluster": {"name": cluster},
            "method": "plugin",
            "pluginConfiguration": {"name": "barman-cloud.cloudnative-pg.io"},
        },
    }
    kube.run("apply", "-f", "-", input=json.dumps(backup))

    def completed() -> str | None:
        status = kube.json("get", "backup", name).get("status", {})
        if status.get("phase") == "failed":
            raise AssertionError(f"Backup {name} failed: {status.get('error', '')}")
        if status.get("phase") == "completed":
            return None
        return f"Backup {name} is {status.get('phase') or 'new'}"

    poll(completed, TIMEOUT, f"completed Backup {name}")


def wait_for_wal_archiving(kube: Kube, cluster: str) -> None:
    """Return once Cluster `cluster` reports ContinuousArchiving True."""

    def archiving() -> str | None:
        conditions = kube.json("get", "cluster", cluster).get("status", {})
        [condition] = [
            c
            for c in conditions.get("conditions", [])
            if c["type"] == "ContinuousArchiving"
        ] or [{"status": "absent", "message": ""}]
        if condition["status"] == "True":
            return None
        return (
            f"ContinuousArchiving {condition['status']}: {condition.get('message', '')}"
        )

    poll(archiving, TIMEOUT, f"ContinuousArchiving on {cluster}")


def pg_dump_on(values: dict) -> bool:
    backup = values["backup"]
    # Helm leaves a null value out of the computed values.
    enabled = backup["pgDump"].get("enabled")
    if enabled is None:
        enabled = values["postgres"]["mode"] == "external"
    return bool(backup["enabled"] and enabled)


def bucket(values: dict) -> str:
    """The backup destination's bucket or container."""
    destination = values["backup"]["destination"]
    if destination["protocol"] == "azureBlob":
        return destination["azureBlob"]["container"]
    return destination["s3"]["bucket"]


def wait_for_setup_job(kube: Kube) -> None:
    """Wait for the newest setup Job, which creates the databases."""
    setups = kube.json(
        "get", "jobs", "-l", "app.kubernetes.io/component=postgres-setup"
    )["items"]
    assert setups, "no setup Job in the release"
    newest = max(setups, key=lambda j: j["metadata"]["creationTimestamp"])
    kube.wait_job(newest["metadata"]["name"])


def run_backup_job_and_find_the_new_key(
    kube: Kube, backup_store: Store, values: dict, fullname: str
) -> str:
    """Run a Job from the litellm pg_dump CronJob; the one dump key it added.

    The key is relative to the destination, as backup.pgDump.restore.dumpKey
    takes it, and the dump is checked to start as a custom-format dump does.
    """
    wait_for_setup_job(kube)
    database = values["postgres"]["databases"]["litellm"]
    store = bucket(values)
    before = set(backup_store.list(store, f"{database}/"))
    job = f"{fullname}-pgdump-litellm-test-{uuid.uuid4().hex[:6]}"
    kube.run("create", "job", job, f"--from=cronjob/{fullname}-pgdump-litellm")
    try:
        kube.wait_job(job)
        new = sorted(set(backup_store.list(store, f"{database}/")) - before)
        assert len(new) == 1, f"expected one new dump under {database}/, got {new}"
        [key] = new
        assert re.fullmatch(
            rf"{re.escape(database)}/\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\dZ\.dump", key
        ), key
        assert backup_store.read(store, key)[:5] == b"PGDMP"
        return key
    finally:
        kube.run("delete", "job", job, "--wait=false", check=False)
