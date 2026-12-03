---
type: Decision
title: "Releases use CalVer vYYYY.M.MICRO, with the version from hatch-vcs"
description: "Project owner's decision in #213: three unpadded parts because metadata-action skips invalid semver; hatch-vcs derives the version from the tag, and CHANGELOG.md carries upgrade notes."
tags: [release, versioning, calver]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-03T00:18:42Z" }
status: stable
code_refs: [.github/workflows/build-services.yml, pyproject.toml, src/llmoxie/__init__.py]
sources:
  - resource: "issue #213"
  - resource: .github/workflows/build-services.yml
  - resource: src/llmoxie/__init__.py
  - resource: pyproject.toml
---

**Status since #213:** implemented. `pyproject.toml` uses hatch-vcs (`source = "vcs"`, `local_scheme = "no-local-version"`, `fallback_version = "0.0.0"`), `__version__` comes from `importlib.metadata`, `pixi.toml` has no workspace version, `CHANGELOG.md` exists, and CONTRIBUTING.md has a Releases section.

The project owner's decision in #213: tags are `vYYYY.M.MICRO`, three parts, never zero-padded, and MICRO counts releases, not days. `build-services.yml` uses `docker/metadata-action` `type=semver`, which skips invalid semver, so `v2026.12` or `v2026.01.0` would publish no versioned images.

A 2-digit year was rejected because `26.11.0` sorts before the existing `2026.11.2`. Existing tags stay. Untagged builds must be `YYYY.M.MICRO.devN` with no local segment; `tests/test_version.py` checks it. CalVer doesn't signal breaking changes, so `CHANGELOG.md` carries upgrade notes per release.

- hatch-vcs's default `guess-next-dev` bumps MICRO of the last tag, so a December commit after `v2026.11.7` reports `2026.11.8.devN`, not `2026.12.0.devN`.
- The CI jobs that `pixi install` the editable package check out with `fetch-depth: 0`. In a shallow clone with no tags, hatch-vcs resolved `0.0.1.dev1` (checked 2026-12-02), which fails the dev-version test; with no `.git` at all it uses the `0.0.0` fallback.
- No Docker image installs the package from source, so `build-services.yml` needs no tags.

**Sources:** issue #213; .github/workflows/build-services.yml; src/llmoxie/__init__.py; pyproject.toml

# Related Concepts
- [Image builds never run on PRs, and workflow actions are pinned by SHA](../facts/image-builds-and-workflow-pinning.md): Tags drive the same image workflow
