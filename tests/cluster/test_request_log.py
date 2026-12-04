"""A request through LiteLLM leaves one redacted record in application storage,
at the key both storage protocols share."""

from __future__ import annotations

import json
import re
import time

from .conftest import Store


def poll_new(
    storage: Store, bucket: str, before: set[str], request_id: str, timeout: int = 60
) -> list[str]:
    """The keys of `request_id` that were not in `before`, once there are any."""
    deadline = time.monotonic() + timeout
    while True:
        new = [
            key
            for key in set(storage.list(bucket, "logs/")) - before
            if key.endswith(f"/{request_id}.json")
        ]
        if new or time.monotonic() >= deadline:
            return new
        time.sleep(2)


def test_a_request_writes_one_redacted_log(chat, master_key, storage, values) -> None:
    bucket = values["objectStorage"]["buckets"]["requestLogs"]
    before = set(storage.list(bucket, "logs/"))
    r = chat(master_key, "mock-gpt")
    assert r.status_code == 200, r.text
    (key,) = poll_new(storage, bucket, before, r.json()["id"])  # within 60 s
    assert re.fullmatch(r"logs/\d{4}/\d{2}/\d{2}/[^/]+\.json", key)
    body = storage.read(bucket, key)
    assert b"not-a-real-key" not in body
    assert master_key.encode() not in body
    assert json.loads(body)["response"]["model"] == "mock-gpt"
