"""The bundled Valkey runs and answers only to its password."""

from __future__ import annotations

import pytest

from .conftest import Kube


def test_valkey_wants_the_password(kube: Kube, values: dict, fullname: str) -> None:
    redis = values["redis"]
    if redis["mode"] != "bundled":
        pytest.skip(f"redis.mode is {redis['mode']}, not bundled")
    service = f"{fullname}-redis"
    # Helm's --wait can return before the Deployment is ready.
    kube.run("rollout", "status", f"deployment/{service}", "--timeout=300s")
    image = redis["bundled"]["image"]
    image_ref = f"{image['repository']}:{image['tag']}"
    if image["digest"]:
        image_ref += f"@{image['digest']}"
    password = kube.secret(
        redis["bundled"]["existingSecret"] or service, "redis-password"
    )
    # valkey-cli exits 0 on an error reply too, so the reply itself is checked.
    ping = ["valkey-cli", "-h", service, "ping"]

    answer = kube.run_once(image_ref, ping, {"VALKEYCLI_AUTH": password})
    assert answer.strip() == "PONG", answer

    refused = kube.run_once(image_ref, ping, {})
    assert "NOAUTH" in refused and "PONG" not in refused, refused
