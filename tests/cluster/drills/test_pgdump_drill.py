"""pg_dump drill: lose the cluster, restore litellm_db from its dump into a
rebuilt one, and LiteLLM serves the old key and the model stored in the
database.

WARNING: deletes and rebuilds the k3d cluster `llmoxie` (see conftest.py).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from ..backups import (
    bucket,
    pg_dump_on,
    run_backup_job_and_find_the_new_key,
    wait_for_completed_backup,
    wait_for_wal_archiving,
)
from ..conftest import Kube, Store
from .conftest import (
    DB_MODEL,
    chat_until_ok,
    describe,
    fresh_server_name,
    rebuild,
    reconnect,
    save_keys,
    seed,
    wait_for_no_litellm_pods,
)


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

    # Stop LiteLLM before restoring the database under it.
    helm_upgrade(litellm_replicas=0)
    wait_for_no_litellm_pods(kube)
    restore = {"enabled": True, "database": "litellm", "dumpKey": dump_key}
    helm_upgrade(litellm_replicas=0, restore=restore)
    selector = "app.kubernetes.io/component=pgdump-restore"
    jobs = kube.json("get", "jobs", "-l", selector)["items"]
    assert len(jobs) == 1, f"expected one restore Job, got {len(jobs)}"
    job = jobs[0]["metadata"]["name"]
    kube.wait_job(job, timeout=900)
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
    helm_upgrade()  # the values it was built with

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
