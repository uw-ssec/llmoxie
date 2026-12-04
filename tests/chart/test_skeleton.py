"""The chart lints, renders its local base, and its schema refuses what it cannot honor."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator

import pytest
import yaml

from .helm import CHART, render, render_error


def walk_keys(node: object) -> Iterator[str]:
    """Every mapping key at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield key
            yield from walk_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk_keys(item)


def _nested(path: str, value: object) -> dict:
    """`a.b.c`, v -> {"a": {"b": {"c": v}}}."""
    node: object = value
    for key in reversed(path.split(".")):
        node = {key: node}
    return node  # type: ignore[return-value]


def test_chart_lints() -> None:
    subprocess.run(["helm", "lint", str(CHART), "--strict"], check=True)


def test_local_base_renders() -> None:
    render()  # LOCAL


def test_schema_rejects_an_unknown_key() -> None:
    assert "nonsense" in render_error({"nonsense": 1})


@pytest.mark.parametrize("path", ["postgres.mode", "redis.mode", "objectStorage.mode"])
def test_schema_rejects_an_unknown_mode(path: str) -> None:
    error = render_error(_nested(path, "azure"))
    assert "/" + path.replace(".", "/") in error


def test_no_value_names_a_cloud() -> None:
    keys = set(walk_keys(yaml.safe_load((CHART / "values.yaml").read_text())))
    assert not keys & {"provider", "cloud"}
