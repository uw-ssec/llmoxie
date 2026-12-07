"""LiteLLM: its rendered config, the Deployment that serves it, and the one
migration Job per upgrade that the replicas wait for."""

from __future__ import annotations

from base64 import b64decode

import pytest
import yaml

from .helm import (
    AZURE_STORAGE,
    BACKUP_S3,
    EXTERNAL_PG,
    EXTERNAL_REDIS,
    LOCAL,
    NO_REDIS,
    PRODUCTION,
    RECOVERY,
    S3_STORAGE,
    env_of,
    find,
    merge,
    render,
    render_error,
)


def config(docs):
    return yaml.safe_load(
        find(docs, "ConfigMap", "litellm-config")["data"]["config.yaml"]
    )


def pod(docs) -> dict:
    return find(docs, "Deployment", "litellm")["spec"]["template"]["spec"]


def litellm(docs) -> dict:
    return pod(docs)["containers"][0]


def migrations_job(docs) -> dict:
    return find(docs, "Job", "litellm-migrations")


def test_models_are_a_map():
    cfg = config(
        render(
            {
                "litellm": {
                    "models": {
                        "a": {"params": {"model": "openai/x"}},
                        "b": {"modelName": "shared", "params": {"model": "openai/y"}},
                    }
                }
            }
        )
    )
    assert cfg["model_list"] == [
        {"model_name": "a", "litellm_params": {"model": "openai/x"}},
        {"model_name": "shared", "litellm_params": {"model": "openai/y"}},
    ]


def test_model_info_is_passed_through():
    cfg = config(
        render(
            {
                "litellm": {
                    "models": {
                        "a": {
                            "params": {"model": "openai/x"},
                            "modelInfo": {"mode": "embedding"},
                        }
                    }
                }
            }
        )
    )
    assert cfg["model_list"][0]["model_info"] == {"mode": "embedding"}


def test_no_models_is_an_empty_list():
    assert config(render())["model_list"] == []


def test_callbacks():
    ls = config(render())["litellm_settings"]
    assert ls["callbacks"] == [
        "adl_logger.proxy_handler_instance",
        "spend_logger.proxy_handler_instance",
    ]
    assert ls["success_callback"] == ["mlflow"] and ls["failure_callback"] == ["mlflow"]
    off = config(render({"mlflow": {"enabled": False}}))["litellm_settings"]
    assert "success_callback" not in off and "failure_callback" not in off


def test_general_settings():
    gs = config(render({"litellm": {"replicas": 4}}))["general_settings"]
    assert gs["master_key"] == "os.environ/LITELLM_MASTER_KEY"
    assert gs["database_url"] == "os.environ/DATABASE_URL"
    assert gs["store_model_in_db"] is True and gs["store_prompts_in_spend_logs"] is True
    assert gs["database_connection_pool_limit"] == 10  # 40 // 4
    assert "disable_prisma_schema_update" not in gs  # it would override the env switch
    assert config(render())["litellm_settings"]["request_timeout"] == 600


def test_the_pool_never_drops_below_one_connection():
    gs = config(
        render({"litellm": {"replicas": 3, "database": {"maxConnections": 2}}})
    )["general_settings"]
    assert gs["database_connection_pool_limit"] == 1


def test_redis_router_settings():
    router = config(render())["router_settings"]
    assert router == {
        "redis_host": "os.environ/REDIS_HOST",
        "redis_port": "os.environ/REDIS_PORT",
        "redis_password": "os.environ/REDIS_PASSWORD",
    }
    assert "router_settings" not in config(render(NO_REDIS))
    for values in ({}, EXTERNAL_REDIS):
        assert (
            "force_redis_hash_tag_grouping"
            not in (config(render(values))["litellm_settings"])
        )
    grouped = merge(EXTERNAL_REDIS, {"redis": {"external": {"hashTagGrouping": True}}})
    cfg = config(render(grouped))
    assert cfg["litellm_settings"]["force_redis_hash_tag_grouping"] is True
    assert cfg["router_settings"]["redis_host"] == "os.environ/REDIS_HOST"


def test_redis_coordinates_replicas_even_when_down_at_start():
    # Without the block, a replica that cannot ping Redis as it starts keeps
    # budgets and rate limits in its own memory until it restarts.
    for values in ({}, EXTERNAL_REDIS):
        assert config(render(values))["general_settings"]["coordination_redis"] == {
            "host": "os.environ/REDIS_HOST",
            "port": "os.environ/REDIS_PORT",
            "password": "os.environ/REDIS_PASSWORD",
        }
    assert "coordination_redis" not in config(render(NO_REDIS))["general_settings"]


def test_no_key_or_password_in_the_config():
    docs = render()
    text = find(docs, "ConfigMap", "litellm-config")["data"]["config.yaml"]
    for secret in (d for d in docs if d["kind"] == "Secret"):
        for key, value in secret["data"].items():
            if key != "username":  # a login's name, such as `litellm`, is no secret
                assert b64decode(value).decode() not in text, (secret, key)


def test_deployment():
    spec = find(render(), "Deployment", "litellm")["spec"]
    c = spec["template"]["spec"]["containers"][0]
    env = env_of(c)
    assert c["args"] == ["--config", "/app/llmoxie/config.yaml", "--port", "4000"]
    assert any(
        m["mountPath"] == "/app/llmoxie/config.yaml" and m["subPath"] == "config.yaml"
        for m in c["volumeMounts"]
    )
    assert (
        env["LITELLM_MODE"] == "PRODUCTION"
        and env["JSON_LOGS"] == "true"
        and env["LITELLM_LOG"] == "INFO"
    )
    assert c["env"][-1] == {"name": "DISABLE_SCHEMA_UPDATE", "value": "true"}
    assert c["readinessProbe"]["httpGet"]["path"] == "/health/readiness"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health/liveliness"
    assert (
        c["startupProbe"]["failureThreshold"] * c["startupProbe"]["periodSeconds"]
        >= 300
    )
    assert [i["name"] for i in spec["template"]["spec"]["initContainers"]] == [
        "wait-for-db",
        "wait-for-migrations",
    ]


def test_replicas_and_resources_come_from_values():
    resources = {
        "requests": {"cpu": "1", "memory": "2Gi"},
        "limits": {"cpu": "3", "memory": "4Gi"},
    }
    docs = render({"litellm": {"replicas": 3, "resources": resources}})
    assert find(docs, "Deployment", "litellm")["spec"]["replicas"] == 3
    assert litellm(docs)["resources"] == resources


def test_the_database_url_follows_the_variables_it_expands():
    names = [v["name"] for v in litellm(render())["env"]]
    # Kubernetes expands $(VAR) only from entries before it.
    for var in ("PGUSER", "PGPASSWORD", "PGHOST", "PGPORT", "PGSSLMODE"):
        assert names.index(var) < names.index("DATABASE_URL")
    url = env_of(litellm(render()))["DATABASE_URL"]
    assert url.startswith("postgresql://$(PGUSER):$(PGPASSWORD)@$(PGHOST):$(PGPORT)/")
    assert "/litellm_db?" in url


def test_keys_come_from_the_keys_secret():
    env = env_of(litellm(render(base=PRODUCTION)))
    assert env["LITELLM_MASTER_KEY"] == {
        "secretKeyRef": {"name": "site-litellm-keys", "key": "master-key"}
    }
    assert env["LITELLM_SALT_KEY"] == {
        "secretKeyRef": {"name": "site-litellm-keys", "key": "salt-key"}
    }


def test_wait_for_migrations_reads_the_ledger_as_litellm():
    init = {i["name"]: i for i in pod(render())["initContainers"]}
    waiting = init["wait-for-migrations"]
    assert waiting["command"] == ["python", "/opt/llmoxie/wait_for_migrations.py"]
    assert waiting["image"] == litellm(render())["image"]
    assert env_of(waiting)["PGUSER"] == env_of(litellm(render()))["PGUSER"]
    assert waiting["securityContext"]["readOnlyRootFilesystem"] is True


def test_runs_as_the_images_nonroot_user():
    spec = pod(render())
    assert spec["securityContext"]["runAsUser"] == 65532
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert litellm(render())["securityContext"]["readOnlyRootFilesystem"] is True
    job = migrations_job(render())["spec"]["template"]["spec"]
    assert job["securityContext"]["runAsUser"] == 65532


def test_a_failed_migration_leaves_serving_replicas_alone():  # Review Focus
    s = find(render(), "Deployment", "litellm")["spec"]["strategy"]["rollingUpdate"]
    assert s["maxUnavailable"] == 0


def test_request_log_destination():
    assert env_of(litellm(render()))["LLMOXIE_LOG_BUCKET"] == "litellm-logs"
    az = env_of(litellm(render(AZURE_STORAGE)))
    assert az["ADLS_CONTAINER"] == "litellm-logs" and "LLMOXIE_LOG_BUCKET" not in az
    assert "AZURE_STORAGE_CONNECTION_STRING" in az
    named = env_of(
        litellm(render({"objectStorage": {"buckets": {"requestLogs": "site-logs"}}}))
    )
    assert named["LLMOXIE_LOG_BUCKET"] == "site-logs"
    assert named["LLMOXIE_LOG_ENDPOINT_URL"] == "http://llmoxie-object-storage:9000"


# --- Object storage credentials: the logger's own, never the providers' -----------

# The variables every AWS SDK, and LiteLLM's Bedrock code, read for a model
# provider's credentials; the chart leaves them to litellm.envFromSecrets.
STANDARD_AWS = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_DEFAULT_REGION",
    "AWS_ENDPOINT_URL",
)
LOGGER_S3 = (
    "LLMOXIE_LOG_ENDPOINT_URL",
    "LLMOXIE_LOG_REGION",
    "LLMOXIE_LOG_ACCESS_KEY_ID",
    "LLMOXIE_LOG_SECRET_ACCESS_KEY",
)
SITE_S3 = merge(
    S3_STORAGE,
    {
        "objectStorage": {
            "s3": {"endpoint": "https://s3.site.example", "region": "site-1"}
        }
    },
)
NO_MLFLOW = {"mlflow": {"enabled": False}}


def secret_ref(name: str, key: str) -> dict:
    return {"secretKeyRef": {"name": name, "key": key}}


@pytest.mark.parametrize("values", [None, NO_MLFLOW], ids=["mlflow", "no-mlflow"])
def test_bundled_storage_reaches_the_logger_through_its_own_variables(values):
    env = env_of(litellm(render(values)))
    assert {name: env.get(name) for name in LOGGER_S3} == {
        "LLMOXIE_LOG_ENDPOINT_URL": "http://llmoxie-object-storage:9000",
        "LLMOXIE_LOG_REGION": "us-east-1",
        "LLMOXIE_LOG_ACCESS_KEY_ID": secret_ref("llmoxie-object-storage", "access-key"),
        "LLMOXIE_LOG_SECRET_ACCESS_KEY": secret_ref(
            "llmoxie-object-storage", "secret-key"
        ),
    }
    # MLflow serves the bundled store's artifacts itself: no client needs it.
    assert not [name for name in STANDARD_AWS if name in env]


def test_a_providers_aws_credentials_reach_litellm_from_its_secret():
    # A Bedrock model authenticating from the environment: the chart sets none
    # of the standard variables, so the site's Secret (envFrom) is what LiteLLM sees.
    c = litellm(
        render({"litellm": {"envFromSecrets": {"bedrock": {"secretName": "site-aws"}}}})
    )
    assert c["envFrom"] == [{"secretRef": {"name": "site-aws"}}]
    names = [var["name"] for var in c["env"]]
    assert "AWS_ACCESS_KEY_ID" not in names
    assert not [name for name in STANDARD_AWS if name in names]


def test_site_s3_with_mlflow_gives_mlflows_client_the_standard_credentials():
    env = env_of(litellm(render(SITE_S3)))
    assert {name: env.get(name) for name in LOGGER_S3} == {
        "LLMOXIE_LOG_ENDPOINT_URL": "https://s3.site.example",
        "LLMOXIE_LOG_REGION": "site-1",
        "LLMOXIE_LOG_ACCESS_KEY_ID": secret_ref("site-object-storage", "access-key"),
        "LLMOXIE_LOG_SECRET_ACCESS_KEY": secret_ref(
            "site-object-storage", "secret-key"
        ),
    }
    # MLflow writes artifacts to the store directly and reads only these.
    assert env["AWS_ACCESS_KEY_ID"] == secret_ref("site-object-storage", "access-key")
    assert env["AWS_SECRET_ACCESS_KEY"] == secret_ref(
        "site-object-storage", "secret-key"
    )
    assert env["AWS_DEFAULT_REGION"] == "site-1"
    # Its endpoint has a variable of MLflow's own.
    assert "AWS_ENDPOINT_URL" not in env
    assert env["MLFLOW_S3_ENDPOINT_URL"] == "https://s3.site.example"


def test_aws_s3_names_no_endpoint_for_the_logger():
    env = env_of(litellm(render(S3_STORAGE)))
    assert "LLMOXIE_LOG_ENDPOINT_URL" not in env
    assert env["LLMOXIE_LOG_REGION"] == "us-east-1"


def test_site_s3_without_mlflow_sets_no_standard_variable():
    env = env_of(litellm(render(merge(SITE_S3, NO_MLFLOW))))
    assert not [name for name in STANDARD_AWS if name in env]
    assert env["LLMOXIE_LOG_ENDPOINT_URL"] == "https://s3.site.example"
    assert env["LLMOXIE_LOG_ACCESS_KEY_ID"] == secret_ref(
        "site-object-storage", "access-key"
    )


def test_azure_blob_gives_litellm_only_the_connection_string():
    env = env_of(litellm(render(AZURE_STORAGE)))
    assert env["AZURE_STORAGE_CONNECTION_STRING"] == secret_ref(
        "site-object-storage", "connection-string"
    )
    assert not [name for name in (*STANDARD_AWS, *LOGGER_S3) if name in env]


STORAGE_MODES = pytest.mark.parametrize(
    "values",
    [None, NO_MLFLOW, SITE_S3, merge(SITE_S3, NO_MLFLOW), S3_STORAGE, AZURE_STORAGE],
    ids=[
        "bundled",
        "bundled-no-mlflow",
        "site-s3",
        "site-s3-no-mlflow",
        "aws",
        "azure",
    ],
)


@STORAGE_MODES
def test_storage_credentials_reach_litellm_only_by_secret_reference(values):
    for var in litellm(render(values))["env"]:
        name = var["name"]
        if name.endswith(("ACCESS_KEY_ID", "SECRET_ACCESS_KEY", "CONNECTION_STRING")):
            assert "value" not in var and "secretKeyRef" in var["valueFrom"], var


@STORAGE_MODES
def test_storage_variables_keep_the_pinned_env_layout(values):
    names = [var["name"] for var in litellm(render(values))["env"]]
    assert names[-1] == "DISABLE_SCHEMA_UPDATE"
    assert names.index("DATABASE_URL") > names.index("PGPASSWORD")
    mlflow = [i for i, name in enumerate(names) if name.startswith("MLFLOW_")]
    # One block, just before the last entry.
    assert not mlflow or mlflow == list(range(mlflow[0], len(names) - 1))
    assert len(names) == len(set(names))


def test_redis_reaches_litellm_only_when_on():
    assert env_of(litellm(render()))["REDIS_HOST"] == "llmoxie-redis"
    assert "REDIS_HOST" not in env_of(litellm(render(NO_REDIS)))


def test_no_salt_key_env_when_the_operator_says_so():
    assert "LITELLM_SALT_KEY" in env_of(litellm(render()))
    env = env_of(litellm(render({"litellm": {"keys": {"noSaltKey": True}}})))
    assert "LITELLM_SALT_KEY" not in env and "LITELLM_MASTER_KEY" in env


def test_more_than_one_replica_needs_redis():
    assert (
        "redis"
        in render_error(
            {"litellm": {"replicas": 2}, "redis": {"mode": "disabled"}}
        ).lower()
    )


def test_one_replica_without_redis_renders():
    assert find(render(NO_REDIS), "Deployment", "litellm")["spec"]["replicas"] == 1


def test_pdb_only_with_more_than_one_replica():
    pdb = find(render(), "PodDisruptionBudget", "litellm")
    assert pdb["spec"]["maxUnavailable"] == 1
    assert (
        pdb["spec"]["selector"]["matchLabels"]
        == find(render(), "Deployment", "litellm")["spec"]["selector"]["matchLabels"]
    )
    assert not [d for d in render(NO_REDIS) if d["kind"] == "PodDisruptionBudget"]


def test_pods_roll_when_the_config_changes():  # checksum/config differs between two model maps
    def checksum(models: dict) -> str:
        deployment = find(
            render({"litellm": {"models": models}}), "Deployment", "litellm"
        )
        return deployment["spec"]["template"]["metadata"]["annotations"][
            "checksum/config"
        ]

    one = {"a": {"params": {"model": "openai/x"}}}
    two = {"a": {"params": {"model": "openai/y"}}}
    assert checksum(one) != checksum(two)
    assert checksum(one) == checksum(one)


def test_env_from_secrets_is_a_map():
    docs = render(
        {
            "litellm": {
                "envFromSecrets": {
                    "openai": {"secretName": "site-openai"},
                    "azure": {"secretName": "site-azure"},
                }
            }
        }
    )
    refs = [e["secretRef"]["name"] for e in litellm(docs)["envFrom"]]
    assert sorted(refs) == ["site-azure", "site-openai"]
    assert "envFrom" not in litellm(render())


def test_service():
    docs = render()
    svc = find(docs, "Service", "litellm")
    assert svc["spec"]["ports"] == [
        {"name": "http", "port": 4000, "targetPort": "http"}
    ]
    assert (
        svc["spec"]["selector"]
        == find(docs, "Deployment", "litellm")["spec"]["selector"]["matchLabels"]
    )
    assert litellm(docs)["ports"] == [{"name": "http", "containerPort": 4000}]


def test_migration_job():
    job = migrations_job(render())
    c = job["spec"]["template"]["spec"]["containers"][0]
    assert (
        c["command"] == ["python", "litellm/proxy/prisma_migration.py"]
        and c["workingDir"] == "/app"
    )
    assert c["env"][-1] == {"name": "DISABLE_SCHEMA_UPDATE", "value": "false"}
    assert c["image"] == litellm(render())["image"]
    other = migrations_job(render({"litellm": {"image": {"tag": "other"}}}))
    assert other["metadata"]["name"] != job["metadata"]["name"]


def test_migration_job_name_ignores_what_migrations_do_not_read():
    name = migrations_job(render())["metadata"]["name"]
    for values in (
        {"litellm": {"replicas": 5}},
        {"litellm": {"models": {"a": {"params": {"model": "openai/x"}}}}},
        {"litellm": {"resources": {"requests": {"cpu": "1"}, "limits": {"cpu": "2"}}}},
        {"litellm": {"logLevel": "DEBUG"}},
    ):
        assert migrations_job(render(values))["metadata"]["name"] == name, values
    assert migrations_job(render())["metadata"]["name"] == name  # nothing random


def test_migration_job_name_follows_the_database_and_the_digest():
    name = migrations_job(render())["metadata"]["name"]
    digest = "sha256:" + "a" * 64
    for values in (
        {"litellm": {"image": {"digest": digest}}},
        {"postgres": {"databases": {"litellm": "other_db"}}},
    ):
        assert migrations_job(render(values))["metadata"]["name"] != name, values


def test_migration_job_waits_for_the_database_and_holds_no_key():
    spec = migrations_job(render())["spec"]["template"]["spec"]
    assert [i["name"] for i in spec["initContainers"]] == ["wait-for-db"]
    env = env_of(spec["containers"][0])
    assert "LITELLM_MASTER_KEY" not in env and "LITELLM_SALT_KEY" not in env
    assert env["DATABASE_URL"] == env_of(litellm(render()))["DATABASE_URL"]
    assert spec["restartPolicy"] == "Never"
    assert spec["containers"][0]["securityContext"]["readOnlyRootFilesystem"] is True


# --- A restored database gets a migration run -----------------------------------------

# The names the migration Job had before restores and recovery reached it
# (942d497). An existing release whose name moves gets a new Job on its next
# upgrade: change these only with a change that means to run the migrations.
NAME_AT_942D497 = {
    "local": "llmoxie-litellm-migrations-9ee04c98",
    "production": "llmoxie-litellm-migrations-e81ddd94",
    "external-postgres": "llmoxie-litellm-migrations-f9fd305f",
}


def litellm_restore(database: str = "litellm", replicas: int = 0) -> dict:
    """A restore requested as the runbook's first upgrade does it, with MLflow
    stopped for a restore of its database."""
    return merge(
        BACKUP_S3,
        {
            "litellm": {"replicas": replicas},
            "mlflow": {"replicas": 0 if database == "mlflow" else 1},
            "backup": {
                "pgDump": {
                    "restore": {
                        "enabled": True,
                        "database": database,
                        "dumpKey": f"{database}_db/2026-12-01T02-00-00Z.dump",
                    }
                }
            },
        },
    )


def migration_jobs(docs) -> list[dict]:
    return [
        d
        for d in docs
        if d["kind"] == "Job"
        and d["metadata"]["name"].startswith("llmoxie-litellm-migrations-")
    ]


def test_without_restore_or_recovery_the_migration_job_name_has_not_moved():
    for label, values, base in (
        ("local", None, LOCAL),
        ("production", None, PRODUCTION),
        ("external-postgres", EXTERNAL_PG, LOCAL),
    ):
        name = migrations_job(render(values, base=base))["metadata"]["name"]
        assert name == NAME_AT_942D497[label], label
    # Recovery values that are set but off move nothing either.
    off = merge(RECOVERY, {"postgres": {"bundled": {"recovery": {"enabled": False}}}})
    assert migrations_job(render(off))["metadata"]["name"] == NAME_AT_942D497["local"]
    # Nor does a restore that is configured but not requested.
    idle = merge(
        litellm_restore(replicas=2),
        {"backup": {"pgDump": {"restore": {"enabled": False}}}},
    )
    assert migrations_job(render(idle))["metadata"]["name"] == NAME_AT_942D497["local"]


def test_no_migration_job_while_litellms_database_is_restored():
    # The upgrade that requests the restore removes the completed Job, so the
    # upgrade that turns the restore off creates it again and it migrates the
    # restored database before any replica leaves its ledger wait.
    docs = render(litellm_restore())
    assert not migration_jobs(docs)
    assert any(
        d["kind"] == "Job"
        and d["metadata"]["name"].startswith("llmoxie-pgdump-restore-")
        for d in docs
    )


def test_a_restore_of_another_database_leaves_the_migration_job_alone():
    name = migrations_job(render(BACKUP_S3))["metadata"]["name"]
    assert name == NAME_AT_942D497["local"]
    docs = render(litellm_restore("mlflow", replicas=2))
    assert [j["metadata"]["name"] for j in migration_jobs(docs)] == [name]


def test_restoring_litellms_database_under_running_replicas_is_refused():
    err = render_error(litellm_restore(replicas=2))
    assert "backup.pgDump.restore.database" in err and "litellm.replicas" in err
    # Neither another database's restore nor an ordinary install is refused.
    render(litellm_restore("mlflow", replicas=2))
    render(BACKUP_S3)


def test_recovery_gives_the_migration_job_a_new_name():
    def name(values):
        return migrations_job(render(values))["metadata"]["name"]

    recovered = name(RECOVERY)
    assert recovered != NAME_AT_942D497["local"]
    assert recovered == name(RECOVERY)  # nothing random
    for change in (
        {"targetTime": "2026-12-01T11:00:00Z"},
        {"targetTime": ""},
        {"sourceServerName": "llmoxie-postgres-r1"},
    ):
        other = merge(RECOVERY, {"postgres": {"bundled": {"recovery": change}}})
        if "sourceServerName" in change:
            other = merge(
                other, {"backup": {"continuous": {"serverName": "llmoxie-postgres-r2"}}}
            )
        assert name(other) != recovered, change
    # The identity rides on the pod template, where a person can read it.
    pod = migrations_job(render(RECOVERY))["spec"]["template"]["metadata"]
    assert pod["annotations"] == {
        "llmoxie/recovery": "llmoxie-postgres@2026-12-01T10:30:00Z"
    }
    # Recovery is the bundled Cluster's; a site's own server ignores it.
    external = merge(
        merge(RECOVERY, EXTERNAL_PG), {"backup": {"continuous": {"serverName": ""}}}
    )
    assert name(external) == NAME_AT_942D497["external-postgres"]
