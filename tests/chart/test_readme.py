"""The chart's README states its contract: every pinned prerequisite and every
Secret the chart reads."""

from __future__ import annotations

import shlex
from pathlib import Path

from .helm import CHART, REQUIRED_SECRETS

REPO_ROOT = CHART.parents[1]
README = CHART / "README.md"


def parse_env(path: Path) -> dict[str, str]:
    """The NAME="value" assignments of a file bash sources, comments dropped."""
    pins = {}
    for line in path.read_text().splitlines():
        words = shlex.split(line, comments=True)
        if words:
            name, _, value = words[0].partition("=")
            pins[name] = value
    return pins


def test_the_readme_states_every_pinned_prerequisite():
    readme = README.read_text()
    for name, version in parse_env(REPO_ROOT / "scripts/k3s/versions.env").items():
        assert version in readme, name


def test_the_readme_lists_every_secret_the_chart_reads():
    readme = README.read_text()
    for path, _ in REQUIRED_SECRETS:
        assert f"`{path}.existingSecret`" in readme
