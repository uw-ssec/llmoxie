"""pg_dump drill: lose the cluster, restore litellm_db from its dump into a
rebuilt one, and LiteLLM serves the old key and the model stored in the
database, after a migration Job that the restore's second upgrade created. A
table the rebuilt database holds and the dump does not, with a foreign key to
one of LiteLLM's, is gone after the restore.

WARNING: deletes and rebuilds the k3d cluster `llmoxie` (see conftest.py).
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

import pytest

from ..backups import (
    bucket,
    pg_dump_on,
    run_backup_job_and_find_the_new_key,
    wait_for_completed_backup,
    wait_for_wal_archiving,
)
from ..conftest import RELEASE, Kube, Store
from .conftest import (
    DB_MODEL,
    chat_until_ok,
    describe,
    fresh_server_name,
    psql_as_litellm,
    rebuild,
    reconnect,
    save_keys,
    seed,
    wait_for_no_litellm_pods,
)

# A table the dump does not hold, with a foreign key to one of LiteLLM's: what
# a newer schema, or anything written after the dump, leaves in the database.
NEWER = "LiteLLM_DrillNewer"
NEWER_SQL = (
    f'CREATE TABLE "{NEWER}" (id int PRIMARY KEY, token text'
    ' REFERENCES "LiteLLM_VerificationToken" (token))'
)

MIGRATIONS = (
    f"app.kubernetes.io/instance={RELEASE},"
    "app.kubernetes.io/component=litellm-migrations"
)


def migration_jobs(kube: Kube) -> list[dict]:
    return kube.json("get", "jobs", "-l", MIGRATIONS)["items"]


def wait_for_no_migration_job(kube: Kube, timeout: int = 120) -> None:
    """The upgrade that requests LiteLLM's restore removes its migration Job."""
    deadline = time.monotonic() + timeout
    while names := [j["metadata"]["name"] for j in migration_jobs(kube)]:
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"a migration Job is still there while the restore is requested: {names}"
            )
        time.sleep(3)


def timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_pg_dump_restore_brings_litellm_back(
    kube: Kube,
    values: dict,
    fullname: str,
    litellm_url: str,
    master_key: str,
    chat,
    backup_store: Store,
    helm_upgrade,
    tmp_path: Path,
) -> None:
    if not pg_dump_on(values):
        pytest.skip("backup.pgDump is off in this release")
    key = seed(litellm_url, master_key)
    dump_key = run_backup_job_and_find_the_new_key(kube, backup_store, values, fullname)
    saved = save_keys(kube, fullname, tmp_path)
    # The new Cluster archives WAL too, and refuses a name already used.
    server = fresh_server_name(backup_store, values, fullname)

    rebuild(
        {
            "litellm": {"keys": {"existingSecret": "llmoxie-restored-keys"}},
            "backup": {"continuous": {"serverName": server}},
        },
        saved,
    )
    url = reconnect(kube, fullname)
    response = chat(key, "mock-gpt", url=url)
    assert response.status_code == 401, (
        f"the fresh database should not know the key yet: {describe(response, key)}"
    )

    # The rebuilt database is migrated and serving; give it a table the dump
    # does not hold, which the restore must remove with everything else.
    psql_as_litellm(kube, NEWER_SQL)
    assert psql_as_litellm(kube, f"SELECT to_regclass('public.\"{NEWER}\"')") == (
        f'"{NEWER}"'
    )

    # Stop LiteLLM before restoring the database under it.
    helm_upgrade(litellm_replicas=0)
    wait_for_no_litellm_pods(kube)
    jobs = migration_jobs(kube)
    assert len(jobs) == 1, f"expected one migration Job, got {len(jobs)}"
    before = jobs[0]
    restore = {"enabled": True, "database": "litellm", "dumpKey": dump_key}
    helm_upgrade(litellm_replicas=0, restore=restore)
    # Nothing migrates under pg_restore, and the completed Job is gone, so the
    # upgrade that turns the restore off runs the migrations again.
    wait_for_no_migration_job(kube)
    selector = "app.kubernetes.io/component=pgdump-restore"
    jobs = kube.json("get", "jobs", "-l", selector)["items"]
    assert len(jobs) == 1, f"expected one restore Job, got {len(jobs)}"
    job = jobs[0]["metadata"]["name"]
    kube.wait_job(job, timeout=900)
    # The database now holds what the dump holds and nothing else.
    gone = psql_as_litellm(kube, f"SELECT to_regclass('public.\"{NEWER}\"') IS NULL")
    assert gone == "t", f"{NEWER}, which the dump does not hold, survived the restore"
    # A person, a cleanup policy or a GitOps self-heal deletes the finished Job
    # while the restore is still requested: the Job that comes back must find
    # the dump already restored and leave the database alone.
    kube.run("delete", "job", job, "--cascade=foreground", "--wait=true")
    helm_upgrade(litellm_replicas=0, restore=restore)
    kube.wait_job(job, timeout=600)
    log = kube.run("logs", f"job/{job}")
    assert f"{dump_key} was already restored" in log, (
        f"the re-run restore Job should have skipped {dump_key}:\n{log}"
    )
    wait_for_no_migration_job(kube)
    restored_at = timestamp(kube.json("get", "job", job)["status"]["completionTime"])
    helm_upgrade()  # the values it was built with

    # A migration Job created after the restore, which migrates the restored
    # database before the replicas leave their ledger wait. Same inputs, so the
    # same name; a new object.
    jobs = migration_jobs(kube)
    assert len(jobs) == 1, f"expected one migration Job, got {len(jobs)}"
    after = jobs[0]
    name = after["metadata"]["name"]
    assert name == before["metadata"]["name"], (name, before["metadata"]["name"])
    assert after["metadata"]["uid"] != before["metadata"]["uid"], (
        f"{name} is the Job from before the restore, so it never migrated "
        "the restored database"
    )
    created = timestamp(after["metadata"]["creationTimestamp"])
    assert created >= restored_at, (
        f"{name} was created at {created}, before the restore finished at {restored_at}"
    )
    kube.wait_job(name)
    assert kube.json("get", "job", name)["status"]["succeeded"] == 1

    url = reconnect(kube, fullname)
    for model in ("mock-gpt", DB_MODEL):
        response = chat_until_ok(chat, key, model, url)
        assert response.status_code == 200, (
            f"the key from before the disaster on {model}, after restoring "
            f"{dump_key}: {describe(response, key)}"
        )

    # The rebuilt Cluster backs itself up under its own name.
    cluster = f"{fullname}-postgres"
    wait_for_wal_archiving(kube, cluster)
    wait_for_completed_backup(kube, cluster)
    base = backup_store.list(bucket(values), f"{server}/base/")
    assert base, f"no base backup under {server}/base/ in the destination"
