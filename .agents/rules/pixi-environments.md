# Pixi Environments & Dependencies

**Load when:** setting up the repo, running any command, adding or changing a
dependency, or editing `pixi.toml`.

## Pixi Overview

This project uses **Pixi** exclusively for dependency and environment
management. Pixi handles both Conda and PyPI dependencies; the `llmoxie` package
itself is installed editable from `pyproject.toml` through the `llmoxie`
feature. See https://pixi.sh/latest/llms-full.txt for more details.

**ALWAYS use Pixi commands — never use conda, pip, or venv directly.**

## Prerequisites

`pixi.toml` sets `requires-pixi = ">=0.85.0"`, and CI pins
`PIXI_VERSION: v0.85.0`:

```bash
pixi --version  # Must be 0.85.0 or higher
```

If not installed, direct users to: https://pixi.sh/latest/#installation. A newer
Pixi may rewrite `pixi.lock` in a newer lock-file format that CI's Pixi cannot
read; check `git diff pixi.lock` (its first line is `version: <n>`) before
committing a re-solved lock.

## Environment Setup (ALWAYS RUN FIRST)

```bash
# Install the development environment (required before any other commands)
pixi install -e llmoxie
```

The `llmoxie` environment sets `no-default-feature = true`, so the top-level
`[dependencies]` are **not** in it, and a bare `pixi run <task>` resolves
against a different environment. Always pass `-e llmoxie` for development work,
testing, and verification.

## Available Environments

| Environment | Features                                                            | Use for                                       |
| ----------- | ------------------------------------------------------------------- | --------------------------------------------- |
| `llmoxie`   | `docker`, `llmoxie`, `pulumi`, `pre-commit`, `gh-cli`, `okf`, `k8s` | Development, tests, pre-commit, `verify`, CI  |
| `llmaven`   | same as `llmoxie`, same solve-group                                 | Deprecated alias, kept for one release        |
| `infra`     | `infra`                                                             | Unused; Python 3.11, no `llmoxie` package     |
| `backup`    | `backup`                                                            | `pixi run -e backup backup` (Postgres backup) |
| `links`     | `links`                                                             | `pixi run -e links links-check` (lychee)      |
| `docs`      | `docs`                                                              | `pixi run -e docs docs-build` / `docs-serve`  |
| `build`     | `build`                                                             | `pixi run -e build build-dist` (sdist, wheel) |
| `default`   | top-level `[dependencies]` only (Python 3.12, nothing else)         | Not for development work                      |

## Adding Dependencies

```bash
# Add a conda package to a feature
pixi add --feature <feature-name> <package-name>

# Add a PyPI package to a feature
pixi add --feature <feature-name> --pypi <package-name>

# Always run after manual pixi.toml edits
pixi install -e llmoxie
```

Runtime dependencies of the `llmoxie` package belong in `pyproject.toml`
(`dependencies` or an extra), not in `pixi.toml`. Adding a dependency needs
justification — see [contribution-discipline.md](contribution-discipline.md).

## pixi.toml Structure

- **`[workspace]`**: Project metadata (name, version, platforms, channels)
- **`[environments]`**: Named environments with feature sets
- **`[dependencies]`**: The `default` environment only, because every named
  environment disables the default feature; there is no top-level
  `[pypi-dependencies]`
- **`[feature.<name>.dependencies]`**: Feature-specific conda packages
- **`[feature.<name>.pypi-dependencies]`**: Feature-specific PyPI packages
- **`[feature.<name>.tasks]`**: Feature-specific Pixi tasks

## Available Pixi Tasks (`-e llmoxie`)

Run `pixi task list -e llmoxie` to see them all:

- `verify`: `pre-commit-all` + `okf-validate` + `test` — the gate before any
  commit or PR
- `test`: `pytest tests/`, the full suite
- `pre-commit-install` / `pre-commit` / `pre-commit-all`: install hooks, check
  staged files, check all files
- `okf-validate`: `okf validate --strict --drift` on `knowledge/`
- `up` / `down` / `status` / `logs` / `restart`: manage the local Docker stack
- `console-test`: run the console's end-to-end suite against the stack started
  by `up`
- `clean`: `docker-compose down -v` — **deletes the stack's volumes**; ask first
- `install-k3d`, `chart-lint`, `k3s-up` / `k3s-up-site` / `k3s-stop`,
  `k3s-test`, `k3s-drill-pitr` / `k3s-drill-pgdump`, `k3s-delete`: the Helm
  chart and its k3d local stack (the `k8s` feature, whose `KUBECONFIG` points
  helm and kubectl at `.kube/llmoxie-k3s.yaml`). The drills delete and rebuild
  the `llmoxie` cluster, and `k3s-delete` **deletes both clusters and their
  data**; ask first
- `install-pulumi`: install the Pulumi CLI into the environment. The CLI's own
  `pixi run -e llmoxie llmoxie infra install-pulumi` installs it under
  `~/.pulumi/versions/<version>` instead

Tasks in other environments: `docs-build` and `docs-serve` (`-e docs`),
`build-dist` (`-e build`), `links-check` (`-e links`), and `backup`
(`-e backup`).

`services/console/` is a separate Pixi workspace with its own `pixi.toml`,
`pixi.lock` and tasks (`image`, `test-image`, `test`, `ui-install`, `ui-build`,
`ui-watch`, `ui-check`); run them from that directory. See
`services/console/README.md`.

## GitHub CLI Usage

```bash
pixi run -e llmoxie gh --version
pixi run -e llmoxie gh <command>   # e.g. gh issue list, gh pr create
```

## OKF Agent Memory Usage

`okf-agent-memory` comes from the `okf` feature, which only the `llmoxie`
environment (and its deprecated `llmaven` alias) includes. The package installs
a binary named **`okf`**:

```bash
pixi run -e llmoxie okf version   # 0.7.1 (OKF v0.2 specification) or higher
pixi run -e llmoxie okf --help
```

It backs the project memory in `knowledge/`; see the `okf-memory` skill.
