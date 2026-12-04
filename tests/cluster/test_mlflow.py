"""MLflow: the tracking server answers, a chat through LiteLLM leaves a trace in
it, and an artifact it logs lands in application storage."""

from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx

from .conftest import Kube, Store

DEFAULT_EXPERIMENT = "0"
# The test runner's clock and the LiteLLM pod's may differ a little.
CLOCK_SKEW = timedelta(seconds=5)


def traces(mlflow_url: str, experiment_id: str) -> list[dict]:
    """The newest traces of an experiment, newest first."""
    r = httpx.post(
        f"{mlflow_url}/api/3.0/mlflow/traces/search",
        json={
            "locations": [
                {
                    "type": "MLFLOW_EXPERIMENT",
                    "mlflow_experiment": {"experiment_id": experiment_id},
                }
            ],
            "max_results": 100,
            "order_by": ["timestamp_ms DESC"],
        },
        timeout=30,
    )
    assert r.status_code == 200, r.text
    return r.json().get("traces", [])


def request_time(trace: dict) -> datetime:
    return datetime.fromisoformat(trace["request_time"].replace("Z", "+00:00"))


def test_health(mlflow_url: str) -> None:
    r = httpx.get(f"{mlflow_url}/health", timeout=30)
    assert r.status_code == 200, r.text


def test_a_chat_leaves_a_trace(chat, master_key: str, mlflow_url: str) -> None:
    seen = {t["trace_id"] for t in traces(mlflow_url, DEFAULT_EXPERIMENT)}
    sent = datetime.now(timezone.utc)
    r = chat(master_key, "mock-gpt")
    assert r.status_code == 200, r.text
    # The callback writes the trace after the response, in the background.
    deadline = time.monotonic() + 120
    new: list[dict] = []
    while not new and time.monotonic() < deadline:
        new = [
            t
            for t in traces(mlflow_url, DEFAULT_EXPERIMENT)
            if t["trace_id"] not in seen and request_time(t) >= sent - CLOCK_SKEW
        ]
        if not new:
            time.sleep(2)
    assert new, f"no trace in experiment {DEFAULT_EXPERIMENT} after the chat at {sent}"


# Runs inside the MLflow pod, against the server on its own port.
LOG_TEXT = """
import json, os, mlflow
with mlflow.start_run() as run:
    mlflow.log_text(os.environ["PROBE_TEXT"], "probe/hello.txt")
print(json.dumps({"run_id": run.info.run_id, "artifact_uri": run.info.artifact_uri}))
"""


def test_an_artifact_lands_in_the_store(
    kube: Kube, mlflow: str, storage: Store, values: dict
) -> None:
    text = f"llmoxie artifact probe {uuid.uuid4()}"
    out = kube.exec_python(
        mlflow,
        LOG_TEXT,
        {"MLFLOW_TRACKING_URI": "http://127.0.0.1:8080", "PROBE_TEXT": text},
    )
    run = json.loads(
        next(line for line in out.splitlines()[::-1] if line.startswith("{"))
    )
    # mlflow-artifacts:/<path> (served from the bucket's root), s3://<bucket>/<path>
    # or wasbs://<container>@<account>.blob.<suffix>/<path>: the key is <path>.
    location = urlparse(run["artifact_uri"])
    bucket = values["objectStorage"]["buckets"]["mlflow"]
    if location.scheme != "mlflow-artifacts":
        assert location.netloc.split("@")[0] == bucket, run["artifact_uri"]
    prefix = location.path.lstrip("/")
    key = f"{prefix}/probe/hello.txt"
    assert run["run_id"] in key
    assert key in storage.list(bucket, key), (run, storage.list(bucket, prefix))
    assert storage.read(bucket, key).decode() == text
