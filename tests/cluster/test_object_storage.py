"""The bundled object store runs and answers."""

from __future__ import annotations

import pytest
import requests

from .conftest import Kube


def test_the_store_answers_its_health_check(
    kube: Kube, values: dict, fullname: str
) -> None:
    mode = values["objectStorage"]["mode"]
    if mode != "bundled":
        pytest.skip(
            f"objectStorage.mode is {mode}; the release runs no store of its own"
        )
    store = f"{fullname}-object-storage"
    # Helm's --wait can return before the StatefulSet is ready.
    kube.run("rollout", "status", f"statefulset/{store}", "--timeout=300s")
    with kube.port_forward(store, 9000) as url:
        response = requests.get(f"{url}/health/ready", timeout=10)
    assert response.status_code == 200, (response.status_code, response.text)
