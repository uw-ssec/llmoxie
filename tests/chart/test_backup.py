"""Backups: continuous backup of bundled PostgreSQL, pg_dump, restore, recovery."""

from __future__ import annotations

import re

import pytest

from .helm import (
    BACKUP_ALL,
    BACKUP_AZURE,
    BACKUP_S3,
    EXTERNAL_PG,
    PRODUCTION,
    RECOVERY,
    backup_to,
    env_of,
    find,
    merge,
    pod_specs,
    render,
    render_error,
)

BACKUP_KINDS = ("ObjectStore", "ScheduledBackup", "CronJob")
DUMP_KEY = "litellm_db/2026-12-01T02-00-00Z.dump"


def kinds(docs: list[dict], *wanted: str) -> list[dict]:
    return [d for d in docs if d["kind"] in wanted]


def cronjobs(docs: list[dict]) -> list[str]:
    return sorted(d["metadata"]["name"] for d in kinds(docs, "CronJob"))


def restore_jobs(docs: list[dict]) -> list[dict]:
    return [
        d
        for d in kinds(docs, "Job")
        if re.fullmatch(r"llmoxie-pgdump-restore-[0-9a-f]{8}", d["metadata"]["name"])
    ]


def restore(**restore_values) -> dict:
    """A restore request, with LiteLLM stopped as a restore of its database
    needs, and MLflow too for a restore of MLflow's."""
    return merge(
        BACKUP_S3,
        {
            "litellm": {"replicas": 0},
            "mlflow": {
                "replicas": 0 if restore_values.get("database") == "mlflow" else 1
            },
            "backup": {"pgDump": {"restore": {"enabled": True, **restore_values}}},
        },
    )


def container(doc: dict) -> dict:
    if doc["kind"] == "CronJob":
        spec = doc["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    else:
        spec = doc["spec"]["template"]["spec"]
    [c] = spec["containers"]
    return c


# --- The destination -------------------------------------------------------------


def test_backups_on_without_a_destination_is_refused():
    assert "backup.destination" in render_error({"backup": {"enabled": True}})


@pytest.mark.parametrize(
    "destination,named",
    [
        ({"protocol": ""}, "backup.destination.protocol"),
        ({"protocol": "s3", "s3": {"bucket": ""}}, "backup.destination.s3.bucket"),
        (
            {"protocol": "azureBlob", "azureBlob": {"accountName": "siteaccount"}},
            "backup.destination.azureBlob.container",
        ),
        (
            {"protocol": "azureBlob", "azureBlob": {"container": "pg-backups"}},
            "backup.destination.azureBlob.accountName",
        ),
    ],
)
def test_an_incomplete_destination_is_refused_by_name(destination, named):
    values = {
        "backup": {
            "enabled": True,
            "destination": {"existingSecret": "site-backup", **destination},
        }
    }
    assert named in render_error(values)


def test_the_bundled_store_is_refused_as_a_destination():
    err = render_error(backup_to(endpoint="http://llmoxie-object-storage:9000"))
    assert "bundled" in err and "backup.destination" in err


@pytest.mark.parametrize(
    "endpoint",
    [
        "llmoxie-object-storage:9000",
        "https://llmoxie-object-storage",
        "http://LLMOXIE-Object-Storage:9000/",
        "http://llmoxie-object-storage.llmoxie:9000",
        "http://llmoxie-object-storage.llmoxie.svc:9000",
        "http://llmoxie-object-storage.llmoxie.svc.cluster.local:9000",
        "http://llmoxie-object-storage.llmoxie.svc.cluster.local.:9000",
        "http://llmoxie-object-storage-0.llmoxie-object-storage.llmoxie.svc:9000",
    ],
)
def test_every_name_of_the_bundled_store_is_refused(endpoint):
    err = render_error(backup_to(endpoint=endpoint))
    assert "bundled" in err and "backup.destination.s3.endpoint" in err


def test_the_object_store_outlives_the_release_with_the_cluster():
    # The kept Cluster's WAL archiver names this ObjectStore: an uninstall, or
    # a switch to external PostgreSQL, must not leave it pointing at nothing.
    docs = render(BACKUP_S3)
    for kind, name in (("Cluster", "postgres"), ("ObjectStore", "backup")):
        annotations = find(docs, kind, name)["metadata"]["annotations"]
        assert annotations["helm.sh/resource-policy"] == "keep", kind
    plugin = find(docs, "Cluster", "postgres")["spec"]["plugins"][0]
    assert plugin["parameters"]["barmanObjectName"] == "llmoxie-backup"


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://offsite.llmoxie.internal:30900",
        # Another namespace's store is not this release's.
        "http://llmoxie-object-storage.other-namespace:9000",
        "https://llmoxie-object-storage-archive.site.example",
    ],
)
def test_a_store_elsewhere_is_accepted(endpoint):
    assert find(render(backup_to(endpoint=endpoint)), "ObjectStore", "backup")


def test_the_bundled_store_follows_the_release_name():
    err = render_error(
        backup_to(endpoint="http://other-object-storage:9000"), release="other"
    )
    assert "bundled" in err


def test_off_is_an_explicit_choice():
    docs = render({"backup": {"enabled": False}})
    assert not [d for d in docs if d["kind"] in BACKUP_KINDS]
    assert not restore_jobs(docs)
    assert "plugins" not in find(docs, "Cluster", "postgres")["spec"]


def test_off_ignores_the_rest_of_the_backup_block():
    values = merge(
        BACKUP_ALL,
        {
            "backup": {
                "enabled": False,
                "destination": {"protocol": ""},
                "pgDump": {"restore": {"enabled": False}},
            }
        },
    )
    assert not kinds(render(values), *BACKUP_KINDS)


def test_the_destination_secret_is_never_generated():
    # LOCAL generates Secrets, but never the keys of a store outside the release.
    err = render_error(
        merge(BACKUP_S3, {"backup": {"destination": {"existingSecret": ""}}})
    )
    assert "backup.destination.existingSecret" in err and "cannot generate" in err


# --- Continuous backup of bundled PostgreSQL ---------------------------------------


def test_continuous_backup_to_s3():
    docs = render(BACKUP_S3)
    cfg = find(docs, "ObjectStore", "backup")["spec"]["configuration"]
    assert (
        cfg["destinationPath"] == "s3://pg-backups/"
        and cfg["s3AddressingStyle"] == "path"
    )
    assert cfg["s3Credentials"]["accessKeyId"] == {
        "name": "site-backup",
        "key": "access-key",
    }
    plugin = find(docs, "Cluster", "postgres")["spec"]["plugins"][0]
    assert (
        plugin["name"] == "barman-cloud.cloudnative-pg.io"
        and plugin["isWALArchiver"] is True
    )
    sb = find(docs, "ScheduledBackup", "backup")["spec"]
    assert sb["method"] == "plugin" and sb["immediate"] is True


def test_the_object_store_in_full():
    store = find(render(BACKUP_S3), "ObjectStore", "backup")["spec"]
    cfg = store["configuration"]
    assert store["retentionPolicy"] == "30d"
    assert cfg["endpointURL"] == "https://s3.backup.example"
    assert cfg["s3Credentials"]["secretAccessKey"] == {
        "name": "site-backup",
        "key": "secret-key",
    }
    assert "azureCredentials" not in cfg


def test_the_cluster_archives_to_the_object_store():
    docs = render(BACKUP_S3)
    [plugin] = find(docs, "Cluster", "postgres")["spec"]["plugins"]
    assert plugin["parameters"] == {
        "barmanObjectName": "llmoxie-backup",
        "serverName": "llmoxie-postgres",
    }
    sb = find(docs, "ScheduledBackup", "backup")["spec"]
    assert sb["cluster"] == {"name": "llmoxie-postgres"}
    assert sb["schedule"] == "0 0 2 * * *"
    assert sb["pluginConfiguration"] == {"name": "barman-cloud.cloudnative-pg.io"}
    assert sb["backupOwnerReference"] == "self"


def test_a_custom_endpoint_gets_the_checksum_settings_and_the_sidecar_resources():
    sidecar = find(render(BACKUP_S3), "ObjectStore", "backup")["spec"][
        "instanceSidecarConfiguration"
    ]
    env = {e["name"]: e["value"] for e in sidecar["env"]}
    assert env["AWS_REQUEST_CHECKSUM_CALCULATION"] == "when_required"
    assert env["AWS_RESPONSE_CHECKSUM_VALIDATION"] == "when_required"
    assert sidecar["resources"]["requests"] and sidecar["resources"]["limits"]


def test_aws_itself_gets_no_endpoint_and_no_checksum_settings():
    store = find(render(base=PRODUCTION), "ObjectStore", "backup")["spec"]
    cfg = store["configuration"]
    assert "endpointURL" not in cfg and "s3AddressingStyle" not in cfg
    names = {e["name"] for e in store["instanceSidecarConfiguration"].get("env", [])}
    assert not names & {
        "AWS_REQUEST_CHECKSUM_CALCULATION",
        "AWS_RESPONSE_CHECKSUM_VALIDATION",
    }
    assert store["instanceSidecarConfiguration"]["resources"]["limits"]


def test_the_sidecar_resources_are_a_value():
    resources = {"requests": {"cpu": "1", "memory": "1Gi"}, "limits": {"memory": "2Gi"}}
    values = merge(
        BACKUP_S3, {"backup": {"continuous": {"sidecarResources": resources}}}
    )
    sidecar = find(render(values), "ObjectStore", "backup")["spec"][
        "instanceSidecarConfiguration"
    ]
    assert sidecar["resources"]["requests"] == resources["requests"]
    assert sidecar["resources"]["limits"]["memory"] == "2Gi"


def test_continuous_backup_to_azure_blob():
    cfg = find(render(BACKUP_AZURE), "ObjectStore", "backup")["spec"]["configuration"]
    assert (
        cfg["destinationPath"]
        == "https://siteaccount.blob.core.windows.net/pg-backups/"
    )
    assert cfg["azureCredentials"]["connectionString"] == {
        "name": "site-backup",
        "key": "connection-string",
    }
    assert "s3Credentials" not in cfg and "endpointURL" not in cfg


def test_without_the_plugin_the_prerequisite_is_named():
    err = render_error(BACKUP_S3, api_versions=("postgresql.cnpg.io/v1/Cluster",))
    assert "Barman Cloud" in err and "barmancloud.cnpg.io/v1" in err


def test_the_server_name_is_a_value():
    values = merge(BACKUP_S3, {"backup": {"continuous": {"serverName": "pg-2027"}}})
    plugin = find(render(values), "Cluster", "postgres")["spec"]["plugins"][0]
    assert plugin["parameters"]["serverName"] == "pg-2027"


# --- pg_dump -------------------------------------------------------------------------


def test_pg_dump_defaults():
    # External PostgreSQL: one CronJob per enabled database.
    assert cronjobs(render({**EXTERNAL_PG, **BACKUP_S3})) == [
        "llmoxie-pgdump-litellm",
        "llmoxie-pgdump-mlflow",
    ]
    no_mlflow = {**EXTERNAL_PG, **BACKUP_S3, "mlflow": {"enabled": False}}
    assert cronjobs(render(no_mlflow)) == ["llmoxie-pgdump-litellm"]
    # Bundled: none unless enabled.
    assert cronjobs(render(BACKUP_S3)) == []
    assert cronjobs(render(BACKUP_ALL)) == [
        "llmoxie-pgdump-litellm",
        "llmoxie-pgdump-mlflow",
    ]
    # External, turned off explicitly.
    off = merge(
        {**EXTERNAL_PG, **BACKUP_S3}, {"backup": {"pgDump": {"enabled": False}}}
    )
    assert cronjobs(render(off)) == []


def test_pg_dump_job():
    docs = render(BACKUP_ALL)
    cron = find(docs, "CronJob", "pgdump-litellm")
    assert cron["spec"]["concurrencyPolicy"] == "Forbid"
    assert cron["spec"]["schedule"] == "0 2 * * *"
    c = container(cron)
    assert c["command"] == ["python", "/app/backup_postgres.py"]
    env = env_of(c)
    assert env["BACKUP_DESTINATION"] == "s3://pg-backups/"
    assert env["BACKUP_KEEP_LAST_N"] == "7"
    assert env["DATABASE_URL"].startswith("postgresql://$(PGUSER):$(PGPASSWORD)@")
    assert "/litellm_db?" in env["DATABASE_URL"]
    assert env["AWS_ENDPOINT_URL"] == "https://s3.backup.example"
    assert env["AWS_ACCESS_KEY_ID"] == {
        "secretKeyRef": {"name": "site-backup", "key": "access-key"}
    }
    assert env["PGPASSWORD"] == {
        "secretKeyRef": {"name": "llmoxie-db-litellm", "key": "password"}
    }
    assert (
        "/mlflow_db?"
        in env_of(container(find(docs, "CronJob", "pgdump-mlflow")))["DATABASE_URL"]
    )

    azure = render({**EXTERNAL_PG, **BACKUP_AZURE})
    env = env_of(container(find(azure, "CronJob", "pgdump-litellm")))
    assert env["BACKUP_DESTINATION"] == "az://pg-backups/"
    assert env["AZURE_STORAGE_CONNECTION_STRING"] == {
        "secretKeyRef": {"name": "site-backup", "key": "connection-string"}
    }
    assert not [name for name in env if name.startswith("AWS_")]


def test_pg_dump_schedule_and_retention_are_values():
    values = merge(
        BACKUP_ALL, {"backup": {"pgDump": {"schedule": "30 3 * * 0", "keepLastN": 30}}}
    )
    cron = find(render(values), "CronJob", "pgdump-litellm")
    assert cron["spec"]["schedule"] == "30 3 * * 0"
    assert env_of(container(cron))["BACKUP_KEEP_LAST_N"] == "30"


def test_pg_dump_without_an_endpoint_sets_none():
    env = env_of(
        container(
            find(render({**EXTERNAL_PG, **backup_to()}), "CronJob", "pgdump-litellm")
        )
    )
    assert "AWS_ENDPOINT_URL" not in env
    assert env["AWS_DEFAULT_REGION"] == "us-east-1"


CHECKSUM_SETTINGS = {
    "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required",
    "AWS_RESPONSE_CHECKSUM_VALIDATION": "when_required",
}


def test_dump_and_restore_pods_get_the_sidecars_checksum_settings():
    # pg_dump and restore must behave against an S3-compatible store as the
    # continuous-backup sidecar does.
    docs = render(merge(EXTERNAL_PG, BACKUP_ALL))
    assert restore_jobs(docs)
    for doc in (find(docs, "CronJob", "pgdump-litellm"), *restore_jobs(docs)):
        env = env_of(container(doc))
        assert {k: env.get(k) for k in CHECKSUM_SETTINGS} == CHECKSUM_SETTINGS
    # AWS itself gets none.
    env = env_of(
        container(
            find(render({**EXTERNAL_PG, **backup_to()}), "CronJob", "pgdump-litellm")
        )
    )
    assert not set(env) & set(CHECKSUM_SETTINGS)


def test_the_rule_test_sees_the_backup_pods():
    names = [name for name, _ in pod_specs(render(BACKUP_ALL))]
    assert "pgdump-litellm" in names and "pgdump-mlflow" in names
    assert any(re.fullmatch(r"pgdump-restore-[0-9a-f]{8}", n) for n in names)


def test_external_postgres_renders_no_object_store():
    # Nor does it need the operator or the plugin.
    docs = render({**EXTERNAL_PG, **BACKUP_S3}, api_versions=())
    assert not kinds(docs, "ObjectStore", "ScheduledBackup", "Cluster")
    assert cronjobs(docs)


# --- No credential where it can be read -----------------------------------------------

CREDENTIAL = re.compile(r"PASSWORD|SECRET|ACCESS_KEY|CONNECTION_STRING")


@pytest.mark.parametrize(
    "values", [BACKUP_ALL, {**EXTERNAL_PG, **BACKUP_AZURE}], ids=["s3", "azure"]
)
def test_credentials_arrive_only_as_secret_refs(values):
    docs = render(values)
    backup_pods = [
        (name, spec) for name, spec in pod_specs(docs) if name.startswith("pgdump-")
    ]
    assert backup_pods
    for name, spec in backup_pods:
        [c] = spec["containers"]
        for var in c["env"]:
            if CREDENTIAL.search(var["name"]):
                assert set(var) == {"name", "valueFrom"}, (name, var["name"])
                assert "secretKeyRef" in var["valueFrom"], (name, var["name"])
        assert not [a for a in [*c["command"], *c.get("args", [])] if "$(" in a]
    for store in kinds(docs, "ObjectStore"):
        for var in store["spec"]["instanceSidecarConfiguration"].get("env", []):
            assert not CREDENTIAL.search(var["name"])


# --- Restore ---------------------------------------------------------------------------


def test_restore_job_only_on_request():
    assert not restore_jobs(render(BACKUP_S3))
    assert not restore_jobs(render(restore(enabled=False, dumpKey=DUMP_KEY)))
    [job] = restore_jobs(render(restore(dumpKey=DUMP_KEY)))
    c = container(job)
    assert c["command"] == ["python", "/app/restore_postgres.py"]
    env = env_of(c)
    assert env["RESTORE_DUMP_KEY"] == DUMP_KEY
    assert env["BACKUP_DESTINATION"] == "s3://pg-backups/"
    assert "/litellm_db?" in env["DATABASE_URL"]
    assert env["PGUSER"] == {
        "secretKeyRef": {"name": "llmoxie-db-litellm", "key": "username"}
    }
    assert job["spec"]["template"]["spec"]["restartPolicy"] == "Never"

    err = render_error(restore(dumpKey=""))
    assert "backup.pgDump.restore.dumpKey" in err


def test_the_restore_job_has_a_sized_workspace_and_a_read_only_root():
    values = merge(
        restore(dumpKey=DUMP_KEY),
        {"backup": {"pgDump": {"restore": {"workspaceSize": "50Gi"}}}},
    )
    [job] = restore_jobs(render(values))
    spec = job["spec"]["template"]["spec"]
    c = container(job)
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    [mount] = [m for m in c["volumeMounts"] if m["mountPath"] == "/tmp"]
    [volume] = [v for v in spec["volumes"] if v["name"] == mount["name"]]
    assert volume["emptyDir"] == {"sizeLimit": "50Gi"}
    assert env_of(c)["TMPDIR"] == "/tmp"


def test_the_restore_job_is_named_by_its_dump():
    def name(values: dict) -> str:
        [job] = restore_jobs(render(values))
        return job["metadata"]["name"]

    first = name(restore(dumpKey=DUMP_KEY))
    assert first == name(restore(dumpKey=DUMP_KEY))
    assert first != name(restore(dumpKey="litellm_db/2026-12-02T02-00-00Z.dump"))
    assert first != name(
        restore(dumpKey="mlflow_db/2026-12-01T02-00-00Z.dump", database="mlflow")
    )
    # An unrelated upgrade does not start another restore.
    assert first == name(
        merge(restore(dumpKey=DUMP_KEY), {"litellm": {"logLevel": "DEBUG"}})
    )


def test_a_forced_restore_is_off_by_default_and_reaches_the_job():
    def job(values: dict) -> dict:
        [job] = restore_jobs(render(values))
        return job

    plain = job(restore(dumpKey=DUMP_KEY))
    assert env_of(container(plain))["RESTORE_FORCE"] == "false"
    forced = job(restore(dumpKey=DUMP_KEY, force=True))
    assert env_of(container(forced))["RESTORE_FORCE"] == "true"
    # Turning force on is a new Job; turning it off again names the plain one,
    # which then finds the dump already restored and does nothing.
    assert forced["metadata"]["name"] != plain["metadata"]["name"]
    assert "force" in render_error(restore(dumpKey=DUMP_KEY, force="yes"))


def test_the_restore_job_restores_the_database_it_names():
    [job] = restore_jobs(
        render(
            restore(dumpKey="mlflow_db/2026-12-01T02-00-00Z.dump", database="mlflow")
        )
    )
    env = env_of(container(job))
    assert "/mlflow_db?" in env["DATABASE_URL"]
    assert env["PGPASSWORD"] == {
        "secretKeyRef": {"name": "llmoxie-db-mlflow", "key": "password"}
    }


@pytest.mark.parametrize("database", ["keycloak", "nope"])
def test_restoring_a_database_this_release_lacks_is_refused(database):
    err = render_error(restore(dumpKey=DUMP_KEY, database=database))
    assert "backup.pgDump.restore.database" in err


@pytest.mark.parametrize(
    "database, dump_key, named",
    [
        ("litellm", "mlflow_db/2026-12-01T02-00-00Z.dump", "litellm_db"),
        ("mlflow", DUMP_KEY, "mlflow_db"),
        ("litellm", "litellm_db_old/2026-12-01T02-00-00Z.dump", "litellm_db"),
        ("litellm", "2026-12-01T02-00-00Z.dump", "litellm_db"),
    ],
)
def test_a_dump_of_another_database_is_refused(database, dump_key, named):
    err = render_error(restore(dumpKey=dump_key, database=database))
    assert "backup.pgDump.restore.dumpKey" in err
    assert dump_key in err and named in err


def test_a_dump_key_follows_the_database_name_values_set():
    # The name is a value: a dump of the renamed database passes, one under
    # the default name does not.
    renamed = {"postgres": {"databases": {"litellm": "gateway"}}}
    key = "gateway/2026-12-01T02-00-00Z.dump"
    [job] = restore_jobs(render(merge(restore(dumpKey=key), renamed)))
    assert env_of(container(job))["RESTORE_DUMP_KEY"] == key
    assert "gateway" in render_error(merge(restore(dumpKey=DUMP_KEY), renamed))
    # A leading slash is read as the script reads it.
    assert restore_jobs(render(restore(dumpKey=f"/{DUMP_KEY}")))


def test_a_restore_needs_backups_on():
    values = merge(restore(dumpKey=DUMP_KEY), {"backup": {"enabled": False}})
    assert "backup.enabled" in render_error(values)


MLFLOW_DUMP_KEY = "mlflow_db/2026-12-01T02-00-00Z.dump"


def dumps_by_name(values: dict) -> dict[str, dict]:
    return {d["metadata"]["name"]: d for d in kinds(render(values), "CronJob")}


@pytest.mark.parametrize(
    "database, dump_key", [("litellm", DUMP_KEY), ("mlflow", MLFLOW_DUMP_KEY)]
)
def test_only_the_restored_databases_dump_pauses_while_its_restore_is_requested(
    database, dump_key
):
    plain = dumps_by_name(merge(EXTERNAL_PG, BACKUP_S3))
    requested = dumps_by_name(
        merge(EXTERNAL_PG, restore(dumpKey=dump_key, database=database))
    )
    assert (
        set(requested)
        == set(plain)
        == {
            "llmoxie-pgdump-litellm",
            "llmoxie-pgdump-mlflow",
        }
    )
    paused = f"llmoxie-pgdump-{database}"
    assert requested[paused]["spec"]["suspend"] is True
    # Apart from the pause, it is the CronJob it was; the other is unchanged.
    del requested[paused]["spec"]["suspend"]
    assert requested == plain


def test_with_no_restore_requested_no_dump_is_paused():
    for values in (
        merge(EXTERNAL_PG, BACKUP_S3),
        merge(EXTERNAL_PG, restore(enabled=False, dumpKey=DUMP_KEY)),
        merge(BACKUP_S3, {"backup": {"pgDump": {"enabled": True}}}),
    ):
        crons = kinds(render(values), "CronJob")
        assert crons
        for cron in crons:
            assert "suspend" not in cron["spec"], cron["metadata"]["name"]


# --- Point-in-time recovery -------------------------------------------------------------


def test_recovery():
    spec = find(render(RECOVERY), "Cluster", "postgres")["spec"]
    assert (
        spec["bootstrap"]["recovery"]["recoveryTarget"]["targetTime"]
        == "2026-12-01T10:30:00Z"
    )
    assert (
        spec["externalClusters"][0]["plugin"]["parameters"]["serverName"]
        == "llmoxie-postgres"
    )
    assert spec["plugins"][0]["parameters"]["serverName"] == "llmoxie-postgres-r1"


def test_recovery_reads_the_destination_through_the_object_store():
    spec = find(render(RECOVERY), "Cluster", "postgres")["spec"]
    [origin] = spec["externalClusters"]
    assert spec["bootstrap"]["recovery"]["source"] == origin["name"]
    assert origin["plugin"]["name"] == "barman-cloud.cloudnative-pg.io"
    assert origin["plugin"]["parameters"]["barmanObjectName"] == "llmoxie-backup"
    assert "initdb" not in spec["bootstrap"]


def test_recovery_without_a_target_time_replays_all_wal():
    values = merge(
        RECOVERY, {"postgres": {"bundled": {"recovery": {"targetTime": ""}}}}
    )
    recovery = find(render(values), "Cluster", "postgres")["spec"]["bootstrap"][
        "recovery"
    ]
    assert "recoveryTarget" not in recovery


def test_the_source_defaults_to_the_cluster_name():
    values = merge(
        RECOVERY, {"postgres": {"bundled": {"recovery": {"sourceServerName": ""}}}}
    )
    spec = find(render(values), "Cluster", "postgres")["spec"]
    assert spec["externalClusters"][0]["plugin"]["parameters"]["serverName"] == (
        "llmoxie-postgres"
    )


def test_off_renders_no_recovery():
    spec = find(render(BACKUP_S3), "Cluster", "postgres")["spec"]
    assert "bootstrap" not in spec and "externalClusters" not in spec


@pytest.mark.parametrize("new", ["", "llmoxie-postgres"])
def test_recovery_into_the_sources_archive_is_refused(new):  # Review Focus
    err = render_error(merge(RECOVERY, {"backup": {"continuous": {"serverName": new}}}))
    assert "backup.continuous.serverName" in err and "sourceServerName" in err


def test_recovery_into_the_sources_archive_is_refused_when_both_default():
    values = merge(
        RECOVERY,
        {
            "backup": {"continuous": {"serverName": ""}},
            "postgres": {"bundled": {"recovery": {"sourceServerName": ""}}},
        },
    )
    err = render_error(values)
    assert "backup.continuous.serverName" in err and "sourceServerName" in err


def test_recovery_needs_backups_on():
    values = merge(RECOVERY, {"backup": {"enabled": False}})
    err = render_error(values)
    assert "postgres.bundled.recovery" in err and "backup.enabled" in err


# --- LiteLLM at zero replicas, as the restore runbook stops it --------------------------


@pytest.mark.parametrize("redis", ["bundled", "disabled"])
def test_litellm_can_be_stopped(redis):
    docs = render({"litellm": {"replicas": 0}, "redis": {"mode": redis}})
    assert find(docs, "Deployment", "litellm")["spec"]["replicas"] == 0
    assert not kinds(docs, "PodDisruptionBudget")
