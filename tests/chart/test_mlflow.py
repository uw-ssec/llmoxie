"""MLflow: the tracking server, where its artifacts go in each storage mode, and
the variables that point LiteLLM's callback at it."""

from __future__ import annotations

from base64 import b64decode

import pytest

from .helm import (
    AZURE_STORAGE,
    BACKUP_S3,
    EXTERNAL_PG,
    PRODUCTION,
    S3_STORAGE,
    env_of,
    find,
    merge,
    render,
    render_error,
)

# The site's own S3-compatible server, not AWS itself.
S3_ENDPOINT = merge(
    S3_STORAGE, {"objectStorage": {"s3": {"endpoint": "https://s3.site.example"}}}
)


def pod(docs) -> dict:
    return find(docs, "Deployment", "mlflow")["spec"]["template"]["spec"]


def mlflow(docs) -> dict:
    return pod(docs)["containers"][0]


def litellm(docs) -> dict:
    return find(docs, "Deployment", "litellm")["spec"]["template"]["spec"][
        "containers"
    ][0]


def migrations_job_name(docs) -> str:
    return find(docs, "Job", "litellm-migrations")["metadata"]["name"]


def test_off_leaves_nothing_behind():
    docs = render({"mlflow": {"enabled": False}})
    assert not [d for d in docs if d["metadata"]["name"].endswith("-mlflow")]
    assert not [k for k in env_of(litellm(docs)) if k.startswith("MLFLOW_")]


def test_bundled_storage_serves_artifacts_through_the_server():
    c = mlflow(render())
    assert "--artifacts-destination" in c["args"] and "s3://mlflow" in c["args"]
    assert (
        "--default-artifact-root" not in c["args"]
        and "--no-serve-artifacts" not in c["args"]
    )


def test_site_storage_keeps_direct_access():
    s3 = mlflow(render(S3_STORAGE))["args"]
    assert (
        "--no-serve-artifacts" in s3
        and s3[s3.index("--default-artifact-root") + 1] == "s3://mlflow/"
    )
    az = mlflow(render(AZURE_STORAGE))["args"]
    assert (
        az[az.index("--default-artifact-root") + 1]
        == "wasbs://mlflow@siteaccount.blob.core.windows.net/"
    )


def test_artifact_locations_follow_the_bucket_value():
    renamed = {"objectStorage": {"buckets": {"mlflow": "experiments"}}}
    bundled = mlflow(render(renamed))["args"]
    assert bundled[bundled.index("--artifacts-destination") + 1] == "s3://experiments"
    s3 = mlflow(render(merge(S3_STORAGE, renamed)))["args"]
    assert s3[s3.index("--default-artifact-root") + 1] == "s3://experiments/"


def test_server_settings():
    env = env_of(mlflow(render()))
    assert env["MLFLOW_HOST"] == "0.0.0.0" and env["MLFLOW_PORT"] == "8080"
    hosts = env["MLFLOW_SERVER_ALLOWED_HOSTS"].split(",")
    assert {
        "localhost:*",
        "127.0.0.1:*",
        "llmoxie-mlflow:*",
        "llmoxie-mlflow.llmoxie.svc.cluster.local:*",
    } <= set(hosts)


def test_extra_allowed_hosts_are_a_map():
    env = env_of(
        mlflow(
            render({"mlflow": {"extraAllowedHosts": {"site": "mlflow.site.example"}}})
        )
    )
    assert "mlflow.site.example" in env["MLFLOW_SERVER_ALLOWED_HOSTS"].split(",")


def test_the_bucket_is_ensured_before_the_server_starts():
    spec = pod(render())
    inits = spec["initContainers"]
    assert [i["name"] for i in inits] == ["wait-for-db", "ensure-bucket"]
    ensure = env_of(inits[1])
    assert ensure["BUCKET"] == "mlflow" and ensure["STORAGE_PROTOCOL"] == "s3"
    assert env_of(inits[0])["PGDATABASE"] == "mlflow_db"
    image = mlflow(render())["image"]
    assert all(i["image"] == image for i in inits)  # the image that has the drivers
    assert {"name": "scripts", "configMap": {"name": "llmoxie-scripts"}} in spec[
        "volumes"
    ]


def test_the_backend_store_is_mlflows_database_by_environment():
    c = mlflow(render())
    names = [e["name"] for e in c["env"]]
    uri = env_of(c)["MLFLOW_BACKEND_STORE_URI"]
    assert uri == (
        "postgresql://$(PGUSER):$(PGPASSWORD)@$(PGHOST):$(PGPORT)/mlflow_db"
        "?sslmode=$(PGSSLMODE)"
    )
    # Kubernetes expands $(VAR) only from earlier entries.
    assert names.index("MLFLOW_BACKEND_STORE_URI") > names.index("PGPASSWORD")
    assert env_of(c)["PGUSER"] == {
        "secretKeyRef": {"name": "llmoxie-db-mlflow", "key": "username"}
    }
    assert not any("--backend-store-uri" in a for a in c["args"])


def test_no_password_in_an_argument():
    docs = render()
    c = mlflow(docs)
    for secret in (d for d in docs if d["kind"] == "Secret"):
        for key, value in secret["data"].items():
            if key != "username":
                assert not any(b64decode(value).decode() in a for a in c["args"]), (
                    secret["metadata"]["name"],
                    key,
                )
    # Every credential reaches the pod by reference, never as a literal value.
    for var in c["env"]:
        if var["name"] in ("PGPASSWORD", "AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID"):
            assert "secretKeyRef" in var["valueFrom"], var


def test_a_custom_s3_endpoint_reaches_mlflows_s3_client():
    for values in (None, S3_ENDPOINT):
        env = env_of(mlflow(render(values)))
        assert env["MLFLOW_BOTO_CLIENT_ADDRESSING_STYLE"] == "path"
    assert (
        env_of(mlflow(render()))["MLFLOW_S3_ENDPOINT_URL"]
        == "http://llmoxie-object-storage:9000"
    )
    assert (
        env_of(mlflow(render(S3_ENDPOINT)))["MLFLOW_S3_ENDPOINT_URL"]
        == "https://s3.site.example"
    )
    for values in (S3_STORAGE, AZURE_STORAGE):  # AWS itself, and no S3 at all
        env = env_of(mlflow(render(values)))
        assert "MLFLOW_S3_ENDPOINT_URL" not in env, values
        assert "MLFLOW_BOTO_CLIENT_ADDRESSING_STYLE" not in env, values


def test_storage_credentials_follow_the_protocol():
    assert "AWS_ACCESS_KEY_ID" in env_of(mlflow(render()))
    az = env_of(mlflow(render(AZURE_STORAGE)))
    assert "AZURE_STORAGE_CONNECTION_STRING" in az and "AWS_ACCESS_KEY_ID" not in az


def test_one_replica_and_the_workload_settings():
    deployment = find(render(), "Deployment", "mlflow")
    assert deployment["spec"]["replicas"] == 1
    spec = deployment["spec"]["template"]["spec"]
    assert spec["enableServiceLinks"] is False  # else MLFLOW_PORT=tcp://... breaks it
    assert spec["securityContext"]["runAsNonRoot"] is True
    assert spec["securityContext"]["runAsUser"] == 65534
    c = spec["containers"][0]
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert {"name": "tmp", "mountPath": "/tmp"} in c["volumeMounts"]
    assert c["resources"] == {
        "requests": {"cpu": "250m", "memory": "512Mi"},
        "limits": {"cpu": "1", "memory": "1Gi"},
    }
    assert c["ports"] == [{"name": "http", "containerPort": 8080}]
    for probe in ("startupProbe", "livenessProbe", "readinessProbe"):
        assert c[probe]["httpGet"] == {"path": "/health", "port": "http"}, probe


def test_service():
    svc = find(render(), "Service", "mlflow")
    assert svc["spec"]["ports"] == [
        {"name": "http", "port": 8080, "targetPort": "http"}
    ]
    assert svc["spec"]["selector"]["app.kubernetes.io/component"] == "mlflow"


def test_production_names_the_sites_login():
    env = env_of(mlflow(render(base=PRODUCTION)))
    assert env["PGPASSWORD"] == {
        "secretKeyRef": {"name": "site-db-mlflow", "key": "password"}
    }


def test_an_external_server_ca_is_mounted():
    values = merge(EXTERNAL_PG, {"postgres": {"external": {"caBundle": True}}})
    c = mlflow(render(values))
    assert env_of(c)["MLFLOW_BACKEND_STORE_URI"].endswith(
        "&sslrootcert=$(PGSSLROOTCERT)"
    )
    assert any(m["name"] == "postgres-ca" for m in c["volumeMounts"])


def test_litellm_points_at_the_service():
    assert (
        env_of(litellm(render()))["MLFLOW_TRACKING_URI"] == "http://llmoxie-mlflow:8080"
    )


def test_litellm_logs_to_the_configured_experiment():
    assert env_of(litellm(render()))["MLFLOW_EXPERIMENT_NAME"] == "Default"
    named = render({"mlflow": {"experimentName": "llm-requests"}})
    assert env_of(litellm(named))["MLFLOW_EXPERIMENT_NAME"] == "llm-requests"


def test_litellm_reaches_a_direct_s3_store_like_the_server():
    # Served artifacts go through the server; direct ones need the endpoint.
    env = env_of(litellm(render(S3_ENDPOINT)))
    assert env["MLFLOW_S3_ENDPOINT_URL"] == "https://s3.site.example"
    assert env["MLFLOW_BOTO_CLIENT_ADDRESSING_STYLE"] == "path"
    for values in (None, S3_STORAGE, AZURE_STORAGE):
        assert "MLFLOW_S3_ENDPOINT_URL" not in env_of(litellm(render(values))), values


def test_litellm_keeps_disable_schema_update_last():
    assert litellm(render(S3_ENDPOINT))["env"][-1]["name"] == "DISABLE_SCHEMA_UPDATE"


def test_mlflow_does_not_change_the_migration_job_name():
    assert migrations_job_name(render()) == migrations_job_name(
        render({"mlflow": {"enabled": False}})
    )
    assert migrations_job_name(render()) == migrations_job_name(
        render({"mlflow": {"experimentName": "other"}})
    )


# --- Stopping MLflow, as a restore of its database needs ------------------------------


def mlflow_restore(replicas: int) -> dict:
    """A restore of MLflow's database requested, with MLflow at `replicas`."""
    return merge(
        BACKUP_S3,
        {
            "mlflow": {"replicas": replicas},
            "backup": {
                "pgDump": {
                    "restore": {
                        "enabled": True,
                        "database": "mlflow",
                        "dumpKey": "mlflow_db/2026-12-01T02-00-00Z.dump",
                    }
                }
            },
        },
    )


def test_zero_replicas_stops_mlflow_and_changes_nothing_else():
    running = render(base=PRODUCTION)
    stopped = render({"mlflow": {"replicas": 0}}, base=PRODUCTION)
    assert find(stopped, "Deployment", "mlflow")["spec"]["replicas"] == 0
    # Everything else, the Service and LiteLLM's MLFLOW_* variables included,
    # is as it is with MLflow running.
    find(stopped, "Deployment", "mlflow")["spec"]["replicas"] = 1
    assert stopped == running
    assert find(stopped, "Service", "mlflow")
    assert env_of(litellm(stopped))["MLFLOW_TRACKING_URI"] == (
        "http://llmoxie-mlflow:8080"
    )


@pytest.mark.parametrize("replicas", [2, -1, "1"])
def test_mlflow_is_one_replica_or_stopped(replicas):
    # MLflow stays a single replica in this stage.
    assert "replicas" in render_error({"mlflow": {"replicas": replicas}})


def test_restoring_mlflows_database_while_it_runs_is_refused():
    err = render_error(mlflow_restore(replicas=1))
    assert "backup.pgDump.restore.database" in err and "mlflow.replicas" in err


def test_a_restore_of_mlflows_database_with_mlflow_stopped_leaves_litellm_alone():
    plain = render(BACKUP_S3)
    docs = render(mlflow_restore(replicas=0))
    assert any(
        d["kind"] == "Job"
        and d["metadata"]["name"].startswith("llmoxie-pgdump-restore-")
        for d in docs
    )
    assert migrations_job_name(docs) == migrations_job_name(plain)
    assert find(docs, "Deployment", "litellm") == find(plain, "Deployment", "litellm")
