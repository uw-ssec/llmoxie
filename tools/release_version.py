#!/usr/bin/env python3
"""CalVer versions for the publish workflow (.github/workflows/publish.yml).

Releases are ``YYYY.M.MICRO`` with an unpadded month (see the Releases section
of CONTRIBUTING.md), and the package version comes from the ``vYYYY.M.MICRO``
git tag through hatch-vcs (pyproject.toml). Builds of ``main`` go to TestPyPI
as a pre-release of the next release, ``YYYY.M.MICRO.devN``, where N counts
commits since the last tag.

    pixi run -e build python tools/release_version.py dev
    pixi run -e build python tools/release_version.py check-tag v2026.12.0
    pixi run -e build python tools/release_version.py check-dist v2026.12.0 dist

``dev`` prints the dev version; the publish workflow passes it to hatch-vcs as
``SETUPTOOLS_SCM_PRETEND_VERSION`` so dev builds roll over to the new month.
``check-tag`` fails unless the tag is ``vYYYY.M.MICRO`` with no zero padding.
``check-dist`` fails unless every sdist and wheel in the directory carries the
tag's version.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import subprocess
import sys
from pathlib import Path

from packaging.version import InvalidVersion, Version

# No zero padding anywhere: docker/metadata-action's type=semver skips a tag
# like v2027.01.0, so build-services.yml would publish no versioned images.
CALVER_TAG = re.compile(r"^v(\d{4})\.([1-9]|1[0-2])\.(0|[1-9]\d*)$")
DIST_NAME = re.compile(r"^llmoxie-(?P<version>[^-]+?)(?:-py3-none-any\.whl|\.tar\.gz)$")


def next_release(today: dt.date, tags: list[str]) -> str:
    """The next CalVer release: this month's MICRO after any released this month."""
    micros = [
        int(m.group(3))
        for m in map(CALVER_TAG.match, tags)
        if m and (int(m.group(1)), int(m.group(2))) == (today.year, today.month)
    ]
    return f"{today.year}.{today.month}.{max(micros) + 1 if micros else 0}"


def dev_version(today: dt.date, tags: list[str], commits_since_tag: int) -> str:
    return f"{next_release(today, tags)}.dev{commits_since_tag}"


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _commits_since_last_tag() -> int:
    """Commits since the nearest CalVer release tag (any other v* tag is ignored)."""
    releases = [
        tag
        for tag in _git("tag", "--merged", "HEAD", "--list", "v*").split()
        if CALVER_TAG.match(tag)
    ]
    if not releases:
        return int(_git("rev-list", "--count", "HEAD"))
    return min(int(_git("rev-list", "--count", f"{tag}..HEAD")) for tag in releases)


def check_tag(tag: str) -> None:
    if not CALVER_TAG.match(tag):
        raise SystemExit(
            f"tag {tag!r} is not a CalVer release tag "
            "(expected 'vYYYY.M.MICRO' with no zero padding, e.g. 'v2027.1.0')"
        )


def check_dist(tag: str, dist: Path) -> list[str]:
    """Fail unless dist/ holds exactly one sdist and one wheel, versioned as the tag."""
    expected = Version(tag.removeprefix("v"))
    names = sorted(p.name for p in dist.iterdir() if p.suffix in {".whl", ".gz"})
    wheels = sum(name.endswith(".whl") for name in names)
    if (wheels, len(names) - wheels) != (1, 1):
        raise SystemExit(f"expected one sdist and one wheel in {dist}, found {names}")
    for name in names:
        m = DIST_NAME.match(name)
        try:
            matches = bool(m) and Version(m.group("version")) == expected
        except InvalidVersion:
            matches = False
        if not matches:
            raise SystemExit(f"{name} is not version {expected} (tag {tag!r})")
    return names


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("dev", help="print the dev version for this commit")
    tag = sub.add_parser("check-tag", help="fail unless TAG is vYYYY.M.MICRO")
    tag.add_argument("tag")
    dist = sub.add_parser(
        "check-dist", help="fail unless DIST holds TAG's sdist and wheel"
    )
    dist.add_argument("tag")
    dist.add_argument("dist", type=Path)
    args = parser.parse_args(argv)

    if args.command == "dev":
        version = dev_version(
            dt.datetime.now(dt.timezone.utc).date(),
            _git("tag", "--list", "v*").split(),
            _commits_since_last_tag(),
        )
        print(version)
    elif args.command == "check-tag":
        check_tag(args.tag)
        print(f"{args.tag} is a CalVer release tag")
    else:
        for name in check_dist(args.tag, args.dist):
            print(f"{name} matches {args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
