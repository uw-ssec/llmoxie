# Contributing to LLMoxie

Thank you for your interest in contributing to LLMoxie! This project is
developed by
[UW SSEC](https://escience.washington.edu/software-engineering/ssec/) and
welcomes contributions from the community.

## Table of Contents

- [Getting Started](#getting-started)
- [Development Setup](#development-setup)
- [Running Tests](#running-tests)
- [Building the Docs](#building-the-docs)
- [Submitting a Pull Request](#submitting-a-pull-request)
- [Code Style](#code-style)
- [Releases](#releases)
- [Reporting Issues](#reporting-issues)

## Getting Started

1. **Fork** the repository on GitHub.
2. **Clone** your fork locally:
   ```bash
   git clone https://github.com/<your-username>/llmoxie.git
   cd llmoxie
   ```
3. **Add the upstream remote** so you can pull in future changes:
   ```bash
   git remote add upstream https://github.com/uw-ssec/llmoxie.git
   ```

## Development Setup

LLMoxie uses [pixi](https://pixi.sh) to manage dependencies and environments.

1. **Install pixi** if you haven't already:

   ```bash
   curl -fsSL https://pixi.sh/install.sh | bash
   ```

2. **Install project dependencies** into the `llmoxie` development environment:

   ```bash
   pixi install -e llmoxie
   ```

3. **Activate the development environment:**

   ```bash
   pixi shell -e llmoxie
   ```

4. **Install pre-commit hooks:**

   ```bash
   pre-commit install
   ```

5. **Verify your setup** by running the test suite (see below).

If you use an AI assistant, read the
[AI policy](https://github.com/uw-ssec/llmoxie/blob/main/AI_POLICY.md) first: it
covers disclosure on pull requests and the `Assisted-by:` commit trailer.

## Running Tests

```bash
pixi run -e llmoxie pytest tests/
```

## Building the Docs

The documentation site is built with [Zensical](https://zensical.org/) in its
own pixi environment. Its pages pull in the READMEs where they live, through
snippets, and the API reference is generated from the docstrings in
`src/llmoxie`.

- **Preview** at <http://localhost:8000>, rebuilding as you edit:

  ```bash
  pixi run -e docs docs-serve
  ```

- **Build** into `site/`, failing on warnings, as CI does on every PR:

  ```bash
  pixi run -e docs docs-build
  ```

The site config is `zensical.toml`, and the pages are in `docs/`. Links in a
README to repository files that aren't site pages, such as `LICENSE`, need full
GitHub URLs, or they break on the site.

## Submitting a Pull Request

1. **Create a feature branch** from `main`:

   ```bash
   git checkout -b fix/short-description
   # or
   git checkout -b feat/short-description
   ```

2. **Make your changes.** Keep commits focused — one logical change per commit.

3. **Write or update tests** for any code you change.

4. **Run `verify`** and make sure it passes. It runs every pre-commit hook on
   all files, `okf validate` and the full test suite, and the PR template asks
   for it:

   ```bash
   pixi run -e llmoxie verify
   ```

5. **Push your branch** and open a pull request against `main`:

   ```bash
   git push origin your-branch-name
   ```

6. **Fill in the PR template** — link the issue your PR closes with
   `Closes #<issue-number>` in the description.

7. **Respond to review feedback** promptly. A maintainer will review your PR and
   may request changes before merging.

### Commit message format

Commits follow [Conventional Commits](https://www.conventionalcommits.org/),
with the subject in the imperative mood:

```
<type>(<scope>): short summary

Optional longer explanation.
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `perf`, `chore`,
`ci`, `build`. The scope is optional and names the area, such as `infra`, `cli`,
`docker` or `docs`. Don't add the PR number yourself: the squash merge appends
it. If an AI assistant helped, end the message with an
`Assisted-by: <harness>:<model>` trailer, as the
[AI policy](https://github.com/uw-ssec/llmoxie/blob/main/AI_POLICY.md)
describes.

## Code Style

- **Formatter:** [ruff](https://docs.astral.sh/ruff/) (enforced via pre-commit)
- **Linter:** ruff (enforced via pre-commit)
- **Markdown, YAML, JSON, HTML, CSS and JavaScript:** formatted by prettier with
  `--prose-wrap=always`, so Markdown prose is rewrapped to the line width.
- **Spelling:** codespell checks it, and a hook rejects "GitHub" written with a
  lowercase "h".
- **Type hints:** encouraged throughout; required for public API surfaces
- **Dependencies:** runtime deps go in `pyproject.toml`; dev-only tools go in
  `pixi.toml`. Do not add a package to both unless there is a specific reason,
  such as `pixi.toml` pinning a runtime dependency more tightly for the
  development environment.
- **Comments:** only when the _why_ is non-obvious. Avoid restating what the
  code already says.

## Releases

### Version format

Releases use calendar versioning with a 4-digit year and an unpadded month:
`vYYYY.M.MICRO`.

- The first release of a month is `vYYYY.M.0`, for example `v2026.12.0`.
- Each further release in the same month bumps MICRO: `v2026.12.1`,
  `v2026.12.2`, … MICRO counts releases, not days.
- Always three parts, and never zero-padded: `v2027.1.0`, not `v2027.01.0` or
  `v2027.1`. `build-services.yml` tags images with `docker/metadata-action`
  `type=semver`, which skips tags that aren't valid semver, so a padded or
  two-part tag would publish no versioned images.
- Existing tags stay as they are. `v2026.11.7` is read as "November 2026,
  release 7", so the next November release would be `v2026.11.8`.

The package version comes from the tag through hatch-vcs, so a release needs no
version-bump commit. A checkout of a tag reports that version (`llmoxie version`
prints `2026.12.0`). A commit after a tag reports a pre-release of the next
MICRO, `YYYY.M.MICRO.devN`, where N counts commits since the tag, and never
carries a `+g<sha>` local part. A build without git metadata falls back to
`0.0.0`; set `SETUPTOOLS_SCM_PRETEND_VERSION` to override it.

The version is written into the package metadata when the package is installed,
so the editable install in the `llmoxie` environment reports the version from
when Pixi last installed it, not the current commit. It also counts from the
last tag (`2026.11.8.devN` after `v2026.11.7`), while TestPyPI dev builds use
the month-rolled version described below (`2026.12.0.devN`).

### Cutting a release

1. Make sure `main` is green, and pick the next version from the rules above.
2. Move the **Unreleased** entries in
   [CHANGELOG.md](https://github.com/uw-ssec/llmoxie/blob/main/CHANGELOG.md)
   under a new `vYYYY.M.MICRO` heading, with **Upgrade notes** for anything that
   breaks configs, commands or deployments. Merge that through a normal PR.
3. Create the GitHub release on that commit of `main`, which also creates the
   tag:

   ```bash
   gh release create v2026.12.0 --target main --generate-notes
   ```

   Publishing the release runs two workflows:
   - `build-services.yml` pushes the service images tagged `2026.12.0` and
     `2026.12`.
   - `publish.yml` checks the tag is `vYYYY.M.MICRO`, builds the sdist and wheel
     with `pixi run -e build build-dist`, checks both carry the tag's version,
     and uploads them to [PyPI](https://pypi.org/p/llmoxie) through the `pypi`
     environment. A bad tag fails the workflow before anything is uploaded, and
     a release marked as a pre-release is built but not uploaded.

Merges to `main` also run `publish.yml`, which uploads a dev build to
[TestPyPI](https://test.pypi.org/p/llmoxie). Runs don't overlap: when several
merges queue behind a running publish, only the newest of them runs, so not
every merge gets its own dev build. Its version is the next release of the
current month, `YYYY.M.MICRO.devN` (from `tools/release_version.py dev`), so the
first merge in December after `v2026.11.7` publishes `2026.12.0.devN`. Both
uploads use PyPI trusted publishing, so the repository stores no tokens.

To check a build locally:

```bash
pixi run -e build build-dist          # dist/llmoxie-<version>.tar.gz and .whl
pixi run -e build python tools/release_version.py dev
```

## Reporting Issues

- Search [existing issues](https://github.com/uw-ssec/llmoxie/issues) before
  opening a new one.
- Use the appropriate issue template (bug report or feature request).
- Provide enough detail to reproduce the problem or understand the request.

## Code of Conduct

This project follows the
[Contributor Covenant Code of Conduct](https://github.com/uw-ssec/llmoxie/blob/main/CODE_OF_CONDUCT.md).
By participating, you agree to uphold its standards. To report unacceptable
behaviour, follow its
[Enforcement](https://github.com/uw-ssec/llmoxie/blob/main/CODE_OF_CONDUCT.md#enforcement)
section.
