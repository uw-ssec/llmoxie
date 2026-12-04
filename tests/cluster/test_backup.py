"""Backups on a running release: continuous backup of bundled PostgreSQL, and
pg_dump to the backup destination."""

from __future__ import annotations

import pytest

from .backups import (
    pg_dump_on,
    run_backup_job_and_find_the_new_key,
    wait_for_completed_backup,
    wait_for_healthy_cluster,
    wait_for_wal_archiving,
)
from .conftest import Kube, Store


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
    wait_for_healthy_cluster(kube, name, values["postgres"]["bundled"]["instances"])
    return name


def test_a_base_backup_completes(kube: Kube, cluster: str) -> None:
    wait_for_completed_backup(kube, cluster)


def test_wal_is_being_archived(kube: Kube, cluster: str) -> None:
    wait_for_wal_archiving(kube, cluster)


def test_a_dump_lands_at_the_destination(
    kube: Kube, backup_store: Store, values: dict, fullname: str
) -> None:
    if not pg_dump_on(values):
        pytest.skip("backup.pgDump is off in this release")
    run_backup_job_and_find_the_new_key(kube, backup_store, values, fullname)
