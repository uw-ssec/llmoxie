"""Shared fixtures for the infrastructure tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from semver import VersionInfo

from llmoxie.deployment import pulumi_cli


@pytest.fixture(autouse=True)
def fake_pulumi_cli(monkeypatch):
    """Stand in for the Pulumi CLI lookup, which runs `pulumi version`.

    CI has no Pulumi CLI, so validate and get_stack would otherwise fail.
    test_pulumi_cli.py overrides this fixture to exercise the real lookup.
    """
    command = SimpleNamespace(command="pulumi", version=VersionInfo.parse("3.273.0"))
    monkeypatch.setattr(pulumi_cli, "resolve_pulumi_command", lambda: command)
    return command
