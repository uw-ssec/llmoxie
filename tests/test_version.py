"""The package version comes from the git tag via hatch-vcs (issue #213)."""

from __future__ import annotations

import re
import subprocess
import tomllib
from importlib.metadata import version as pkg_version
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DEV_VERSION = re.compile(r"^\d{4}\.\d{1,2}\.\d+\.dev\d+$")


def test_version_from_metadata() -> None:
    """__version__ is the installed metadata version, which hatch-vcs fills from the tag."""
    from llmoxie import __version__

    assert __version__ == pkg_version("llmoxie")


def test_version_is_dynamic_from_git_tag() -> None:
    """pyproject.toml takes its version from the git tag, without a local segment."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())
    assert "version" not in pyproject["project"]
    assert "version" in pyproject["project"]["dynamic"]
    assert "hatch-vcs" in pyproject["build-system"]["requires"]
    hatch_version = pyproject["tool"]["hatch"]["version"]
    assert hatch_version["source"] == "vcs"
    assert hatch_version["raw-options"]["local_scheme"] == "no-local-version"


def test_pixi_workspace_has_no_hardcoded_version() -> None:
    """The git tag is the only version source; pixi.toml must not carry a second copy."""
    assert "version" not in tomllib.loads((ROOT / "pixi.toml").read_text())["workspace"]


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_untagged_build_version_is_calver_dev_without_local_part() -> None:
    """An untagged checkout installs as YYYY.M.MICRO.devN, with no +g<sha> suffix."""
    try:
        tagged = _git("tag", "--points-at", "HEAD", "--list", "v*")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    if tagged:
        pytest.skip("HEAD is a release tag, so the version is not a dev version")
    assert DEV_VERSION.match(pkg_version("llmoxie")), pkg_version("llmoxie")
