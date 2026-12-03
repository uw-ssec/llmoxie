"""CalVer dev/release versioning used by the publish workflow."""

import datetime as dt
import importlib.util
from pathlib import Path

import pytest
import yaml
from packaging.version import Version

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "release_version", REPO_ROOT / "tools" / "release_version.py"
)
rv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rv)

DEC = dt.date(2026, 12, 3)
EXISTING_TAGS = ["v2026.10.23", "v2026.10.27", "v2026.10.30"] + [
    f"v2026.11.{n}" for n in range(2, 8)
]


def test_next_release_first_of_month_after_existing_tags() -> None:
    assert rv.next_release(DEC, EXISTING_TAGS) == "2026.12.0"


def test_next_release_after_same_month_release() -> None:
    tags = EXISTING_TAGS + ["v2026.12.0", "v2026.12.1"]
    assert rv.next_release(DEC, tags) == "2026.12.2"


def test_next_release_continues_existing_month() -> None:
    assert rv.next_release(dt.date(2026, 11, 20), EXISTING_TAGS) == "2026.11.8"


def test_next_release_ignores_other_months_padded_and_junk() -> None:
    tags = ["v2026.11.7", "v2025.12.3", "v2026.12.x", "2026.12.5", "v2026.012.4"]
    assert rv.next_release(DEC, tags) == "2026.12.0"


def test_next_release_does_not_pad_month() -> None:
    assert rv.next_release(dt.date(2027, 2, 1), []) == "2027.2.0"
    padded = ["v2027.02.0", "v2027.02.1"]
    assert rv.next_release(dt.date(2027, 2, 1), padded) == "2027.2.0"


def test_dev_version_is_pep440_prerelease_of_next_release() -> None:
    dev = rv.dev_version(DEC, EXISTING_TAGS + ["v2026.12.0"], 3)
    assert dev == "2026.12.1.dev3"
    assert Version(dev).is_devrelease
    assert Version("2026.12.0") < Version(dev) < Version("2026.12.1")


def test_dev_versions_increase_across_a_release() -> None:
    before = rv.dev_version(DEC, EXISTING_TAGS, 40)
    after = rv.dev_version(DEC, EXISTING_TAGS + ["v2026.12.0"], 1)
    assert Version("2026.11.7") < Version(before) < Version("2026.12.0")
    assert Version("2026.12.0") < Version(after)


def test_check_tag_accepts_unpadded_calver() -> None:
    for good in ("v2026.12.0", "v2027.1.0", "v2026.11.7", "v2026.10.30"):
        rv.check_tag(good)


def test_check_tag_rejects_padded_and_malformed_tags() -> None:
    bad_tags = (
        "v2027.01.0",  # zero-padded month: invalid semver
        "v2026.09.12",
        "v2026.12.01",  # zero-padded MICRO
        "2026.12.0",
        "v2026.13.0",
        "v2026.0.0",
        "v2026.12",
        "v26.12.0",
        "v2026.12.0rc1",
    )
    for bad in bad_tags:
        with pytest.raises(SystemExit):
            rv.check_tag(bad)


def _dist(tmp_path: Path, *names: str) -> Path:
    tmp_path.mkdir(exist_ok=True)
    for name in names:
        (tmp_path / name).touch()
    return tmp_path


def test_check_dist_accepts_tag_version(tmp_path: Path) -> None:
    dist = _dist(
        tmp_path, "llmoxie-2027.1.0.tar.gz", "llmoxie-2027.1.0-py3-none-any.whl"
    )
    assert len(rv.check_dist("v2027.1.0", dist)) == 2


def test_check_dist_rejects_wrong_or_missing_version(tmp_path: Path) -> None:
    dev = _dist(
        tmp_path / "dev",
        "llmoxie-2026.12.1.dev3.tar.gz",
        "llmoxie-2026.12.1.dev3-py3-none-any.whl",
    )
    with pytest.raises(SystemExit, match="is not version"):
        rv.check_dist("v2026.12.0", dev)
    other = _dist(
        tmp_path / "other",
        "roap-2026.12.0.tar.gz",
        "roap-2026.12.0-py3-none-any.whl",
    )
    with pytest.raises(SystemExit, match="is not version"):
        rv.check_dist("v2026.12.0", other)
    wheel_only = _dist(tmp_path / "wheel", "llmoxie-2026.12.0-py3-none-any.whl")
    with pytest.raises(SystemExit, match="one sdist and one wheel"):
        rv.check_dist("v2026.12.0", wheel_only)


def test_check_dist_rejects_extra_distributions(tmp_path: Path) -> None:
    dist = _dist(
        tmp_path,
        "llmoxie-2026.12.0.tar.gz",
        "llmoxie-2026.12.0-py3-none-any.whl",
        "llmoxie-2026.12.0-py312-none-any.whl",
    )
    with pytest.raises(SystemExit, match="one sdist and one wheel"):
        rv.check_dist("v2026.12.0", dist)


def test_check_dist_reports_non_pep440_names_cleanly(tmp_path: Path) -> None:
    dist = _dist(
        tmp_path, "llmoxie-0.0.0_local.tar.gz", "llmoxie-2026.12.0-py3-none-any.whl"
    )
    with pytest.raises(SystemExit, match="is not version"):
        rv.check_dist("v2026.12.0", dist)


def test_dev_count_ignores_non_calver_tags(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "test@example.com")
    git("config", "user.name", "test")
    git("config", "commit.gpgsign", "false")
    git("config", "tag.gpgSign", "false")
    for n in range(5):
        git("commit", "-q", "--allow-empty", "-m", f"c{n}")
        if n == 0:
            git("tag", "v2026.11.7")
        if n == 3:
            git("tag", "v2026.12.0-test")  # not a CalVer release
    monkeypatch.chdir(tmp_path)
    assert rv._commits_since_last_tag() == 4


def test_publish_workflow_routes_main_to_testpypi_and_release_to_pypi() -> None:
    wf = yaml.safe_load(
        (REPO_ROOT / ".github/workflows/publish.yml").read_text(encoding="utf-8")
    )
    # PyYAML reads the bare `on:` key as True.
    triggers = wf[True]
    assert triggers["push"]["branches"] == ["main"]
    assert triggers["release"]["types"] == ["published"]
    assert wf["permissions"] == {}

    jobs = wf["jobs"]
    test_job, prod_job = jobs["publish-testpypi"], jobs["publish-pypi"]
    assert "push" in test_job["if"] and test_job["environment"]["name"] == "testpypi"
    assert "release" in prod_job["if"] and prod_job["environment"]["name"] == "pypi"
    assert "!github.event.release.prerelease" in prod_job["if"]
    assert test_job["environment"]["url"] == "https://test.pypi.org/p/llmoxie"
    assert prod_job["environment"]["url"] == "https://pypi.org/p/llmoxie"
    for job in (test_job, prod_job):
        assert job["permissions"] == {"id-token": "write"}  # trusted publishing
    test_publish = next(
        s for s in test_job["steps"] if "gh-action-pypi-publish" in s.get("uses", "")
    )
    assert test_publish["with"]["repository-url"] == "https://test.pypi.org/legacy/"
    prod_publish = next(
        s for s in prod_job["steps"] if "gh-action-pypi-publish" in s.get("uses", "")
    )
    assert "repository-url" not in prod_publish.get("with", {})

    build_steps = jobs["build"]["steps"]
    checkout = next(s for s in build_steps if "checkout" in s.get("uses", ""))
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    pixi = next(s for s in build_steps if "setup-pixi" in s.get("uses", ""))
    assert pixi["with"]["cache"] is False  # no cache feeds a PyPI upload
    build_runs = "\n".join(s.get("run", "") for s in build_steps)
    assert "release_version.py dev" in build_runs
    assert "SETUPTOOLS_SCM_PRETEND_VERSION" in build_runs
    assert "release_version.py check-tag" in build_runs
    assert "release_version.py check-dist" in build_runs
