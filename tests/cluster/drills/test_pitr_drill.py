"""Point-in-time recovery drill: lose the cluster, recover PostgreSQL from the
continuous backup into a rebuilt one, and LiteLLM serves the old key and the
model stored in the database.

WARNING: deletes and rebuilds the k3d cluster `llmoxie` (see conftest.py).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

from ..backups import (
    TIMEOUT,
    bucket,
    poll,
    wait_for_completed_backup,
    wait_for_healthy_cluster,
    wait_for_wal_archiving,
)
from ..conftest import Kube, Store
from .conftest import (
    DB_MODEL,
    chat_until_ok,
    current_server_name,
    describe,
    fresh_server_name,
    rebuild,
    reconnect,
    save_keys,
    seed,
)


# Written after the recovery target, in the postgres database: a recovery that
# stopped at the target has the table and not the row.
MARKER = "pitr_drill_marker"


def primary_psql(kube: Kube, cluster: str, sql: str) -> str:
    """Run `sql` as the superuser on the Cluster's current primary."""
    primary = kube.json("get", "cluster", cluster)["status"]["currentPrimary"]
    return kube.run(
        "exec", primary, "-c", "postgres", "--",
        "psql", "-X", "-q", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql,
    ).strip()  # fmt: skip


def switch_wal_and_wait_until_archived(kube: Kube, cluster: str) -> str:
    """The server's now() in UTC, as a recovery target that falls after every
    commit so far; returns once the WAL holding it is archived.

    Recovery to a time stops at the first commit after it, and fails when the
    archive ends before one, so a commit follows the target before the switch:
    a row in MARKER, which the recovered database must not hold.
    """

    def psql(sql: str) -> str:
        return primary_psql(kube, cluster, sql)

    psql(f"CREATE TABLE IF NOT EXISTS {MARKER} (written_at timestamptz)")
    target = psql(
        "SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US\"Z\"')"
    )
    time.sleep(1)
    psql("SELECT pg_current_xact_id()")  # a transaction id commits a record
    psql(f"INSERT INTO {MARKER} VALUES (now())")
    segment = psql("SELECT pg_walfile_name(pg_switch_wal())")

    def archived() -> str | None:
        row = psql(
            "SELECT coalesce(last_archived_wal, '') || ' ' || "
            "coalesce(last_failed_wal, '') FROM pg_stat_archiver"
        )
        last, _, failed = row.partition(" ")
        if re.fullmatch(r"[0-9A-F]{24}", last) and last >= segment:
            return None
        return f"last archived {last or 'none'}, last failed {failed or 'none'}"

    poll(archived, TIMEOUT, f"archived WAL segment {segment} on {cluster}")
    return target


def test_point_in_time_restore(
    kube: Kube,
    values: dict,
    fullname: str,
    litellm_url: str,
    master_key: str,
    chat,
    backup_store: Store,
    tmp_path: Path,
) -> None:
    cluster = f"{fullname}-postgres"
    instances = values["postgres"]["bundled"]["instances"]
    key = seed(litellm_url, master_key)
    for model in ("mock-gpt", DB_MODEL):
        response = chat(key, model)
        assert response.status_code == 200, (
            f"the new key on {model} before the disaster: {describe(response, key)}"
        )
    wait_for_healthy_cluster(kube, cluster, instances)
    wait_for_completed_backup(kube, cluster)
    target = switch_wal_and_wait_until_archived(kube, cluster)
    saved = save_keys(kube, fullname, tmp_path)
    source = current_server_name(values, fullname)
    server = fresh_server_name(backup_store, values, fullname)

    rebuild(
        {
            "litellm": {"keys": {"existingSecret": "llmoxie-restored-keys"}},
            "postgres": {
                "bundled": {
                    "recovery": {
                        "enabled": True,
                        "sourceServerName": source,
                        "targetTime": target,
                    }
                }
            },
            "backup": {"continuous": {"serverName": server}},
        },
        saved,
    )
    url = reconnect(kube, fullname)
    for model in ("mock-gpt", DB_MODEL):
        response = chat_until_ok(chat, key, model, url)
        assert response.status_code == 200, (
            f"the key from before the disaster on {model}, after recovering to "
            f"{target}: {describe(response, key)}"
        )

    # Recovery stopped at the target: the row written after it is not there.
    wait_for_healthy_cluster(kube, cluster, instances)
    rows = primary_psql(kube, cluster, f"SELECT count(*) FROM {MARKER}")
    assert rows == "0", (
        f"recovery to {target} kept {rows} row(s) written after it in {MARKER}"
    )

    # The recovered Cluster backs itself up again, under its own name.
    wait_for_healthy_cluster(kube, cluster, instances)
    wait_for_wal_archiving(kube, cluster)
    wait_for_completed_backup(kube, cluster)
    base = backup_store.list(bucket(values), f"{server}/base/")
    assert base, f"no base backup under {server}/base/ in the destination"
