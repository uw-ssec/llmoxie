"""Backups on a running release: continuous backup of bundled PostgreSQL, and
pg_dump to the backup destination."""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Callable

import pytest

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


@pytest.fixture(scope="module")
def cluster(kube: Kube, values: dict, fullname: str) -> str:
    """The bundled Cluster's name, once it is healthy with the plugin in place."""
    mode = values["postgres"]["mode"]
    if mode != "bundled" or not values["backup"]["enabled"]:
        pytest.skip(
            f"postgres.mode is {mode}, backup.enabled is {values['backup']['enabled']}: "
            "continuous backup runs only for bundled PostgreSQL with backups on"
        )
    name = f"{fullname}-postgres"

    def healthy() -> str | None:
        status = kube.json("get", "cluster", name).get("status", {})
        phase = status.get("phase", "")
        wanted = values["postgres"]["bundled"]["instances"]
        ready = status.get("readyInstances", 0)
        if phase == "Cluster in healthy state" and ready == wanted:
            return None
        return f"phase {phase!r}, {ready} of {wanted} instances ready"

    poll(healthy, TIMEOUT, f"healthy Cluster {name}")
    return name


def _backups(kube: Kube, cluster: str) -> list[dict]:
    return [
        b
        for b in kube.json("get", "backups")["items"]
        if b["spec"]["cluster"]["name"] == cluster
    ]


def _phase(backup: dict) -> str:
    return backup.get("status", {}).get("phase", "")


def test_a_base_backup_completes(kube: Kube, cluster: str) -> None:
    # The ScheduledBackup's immediate Backup, on a new Cluster. When backups are
    # turned on for a running Cluster, that one races the restart that adds the
    # plugin and fails; the next is not due until the schedule, so take one.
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


def test_wal_is_being_archived(kube: Kube, cluster: str) -> None:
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


def _pg_dump_on(values: dict) -> bool:
    backup = values["backup"]
    # Helm leaves a null value out of the computed values.
    enabled = backup["pgDump"].get("enabled")
    if enabled is None:
        enabled = values["postgres"]["mode"] == "external"
    return bool(backup["enabled"] and enabled)


def _bucket(values: dict) -> str:
    destination = values["backup"]["destination"]
    if destination["protocol"] == "azureBlob":
        return destination["azureBlob"]["container"]
    return destination["s3"]["bucket"]


def test_a_dump_lands_at_the_destination(
    kube: Kube, backup_store: Store, values: dict, fullname: str
) -> None:
    if not _pg_dump_on(values):
        pytest.skip("backup.pgDump is off in this release")
    # The dump reads the database the setup Job creates.
    setups = kube.json(
        "get", "jobs", "-l", "app.kubernetes.io/component=postgres-setup"
    )["items"]
    assert setups, "no setup Job in the release"
    newest = max(setups, key=lambda j: j["metadata"]["creationTimestamp"])
    kube.wait_job(newest["metadata"]["name"])

    database = values["postgres"]["databases"]["litellm"]
    bucket = _bucket(values)
    before = set(backup_store.list(bucket, f"{database}/"))
    job = f"{fullname}-pgdump-litellm-test-{uuid.uuid4().hex[:6]}"
    kube.run("create", "job", job, f"--from=cronjob/{fullname}-pgdump-litellm")
    try:
        kube.wait_job(job)
        new = sorted(set(backup_store.list(bucket, f"{database}/")) - before)
        assert len(new) == 1, f"expected one new dump under {database}/, got {new}"
        [key] = new
        assert re.fullmatch(
            rf"{re.escape(database)}/\d{{4}}-\d\d-\d\dT\d\d-\d\d-\d\dZ\.dump", key
        ), key
        assert backup_store.read(bucket, key)[:5] == b"PGDMP"
    finally:
        kube.run("delete", "job", job, "--wait=false", check=False)
