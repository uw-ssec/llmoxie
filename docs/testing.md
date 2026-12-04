# Testing

LLMoxie's main test suite is in `tests/` and runs anywhere without services or
cloud accounts. The console has its own tests: an end-to-end suite in
`services/console/tests`, which needs the full local stack, and front-end tests
in `services/console/frontend`, which don't. Most commands below run in the
`llmoxie` Pixi environment; install it once with `pixi install -e llmoxie`.

## Before a pull request

```bash
pixi run -e llmoxie verify
```

`verify` runs three tasks and stops at the first one that fails:

| Task             | What it runs                                                                                              |
| ---------------- | --------------------------------------------------------------------------------------------------------- |
| `pre-commit-all` | `pre-commit run --all-files`: the hooks in `.pre-commit-config.yaml` (ruff, prettier, codespell and more) |
| `okf-validate`   | `okf validate --strict --drift`: checks the project memory bundle in `knowledge/`                         |
| `test`           | `pytest tests/`: the full main suite                                                                      |

`pre-commit-all` skips files git doesn't track yet, so `git add` new files
first. `pixi run -e llmoxie pre-commit` checks only staged files, and
`pixi run -e llmoxie pre-commit-install` installs the hooks so they run on every
commit. The hooks are listed in
[`.pre-commit-config.yaml`](https://github.com/uw-ssec/llmoxie/blob/main/.pre-commit-config.yaml).

`verify` doesn't run the console's tests or build the docs site. If your change
touches the console or the stack, also run [the console's tests](#the-console)
(for a front-end change, at least `ui-check`); if it touches the docs, also run
`pixi run -e docs docs-build`.

## The main suite

```text
tests/
├── chart/             # the Helm chart's renders, and the scripts its Jobs run
├── cluster/           # the chart on a running cluster; skipped unless opted in
├── data/              # llmoxie.data: the request-log reader and session grouping
├── infrastructure/    # Pulumi programs, config, deploy helpers and CLI commands
├── test_backup_postgres.py
├── test_platform_scope.py
├── test_release_version.py
└── test_version.py
```

- `tests/chart/` renders the Helm chart in `charts/llmoxie` with `helm template`
  (from the `llmoxie` environment) for each storage, database and backup mode
  and checks the objects, and runs the scripts its Jobs and init containers
  carry against stubs instead of a server. It needs no cluster.
- `tests/cluster/` runs against the release in whatever cluster `KUBECONFIG`
  names. Every test is skipped unless `LLMOXIE_CLUSTER_TESTS=1`, and the two
  restore drills under `tests/cluster/drills/`, which delete and rebuild the
  cluster, also need `LLMOXIE_CLUSTER_DRILLS=1`. `k3s-test`, `k3s-drill-pitr`
  and `k3s-drill-pgdump` set them against the local k3d stack that `k3s-up`
  starts.
- `tests/data/` tests `llmoxie.data.reader` and `llmoxie.data.group_sessions`
  against the request-log fixture in `tests/data/fixtures/`.
- `tests/infrastructure/` tests the Pulumi programs, the config schema and
  loader, the deploy and validate helpers, and the `llmoxie infra` commands. The
  Pulumi programs run against Pulumi's mocks, and `conftest.py` stands in for
  the Pulumi CLI lookup, so these tests need neither the Pulumi CLI nor an Azure
  account.
- `test_backup_postgres.py` tests the backup image's `backup_postgres.py` and
  `restore_postgres.py` with `fsspec` stubbed, so it needs neither a database
  nor a store.
- `test_platform_scope.py` fails if the REST API, Streamlit UI or RAG code that
  moved to `uw-ssec/llmoxie-rag` comes back.
- `test_release_version.py` tests the CalVer versioning in
  `tools/release_version.py` that the publish workflow uses.
- `test_version.py` checks that the package version comes from the git tag.

`tests/infrastructure/test_loadtest.py` is a unit test of the helpers behind
`llmoxie infra loadtest`; it sends no traffic. One test is skipped by default:
`test_smoke_adl_logger.py` runs only with `RUN_ADL_LOGGER_SMOKE_TEST=1` and a
running stack, as its docstring explains.

The `llmoxie` environment installs the package with two extras from
`pyproject.toml`: `test` (pytest and httpx) and `loadtest` (locust, gevent and
matplotlib, which `llmoxie infra loadtest` uses).

### Running part of it

```bash
# The whole suite
pixi run -e llmoxie test
# One file
pixi run -e llmoxie pytest tests/data/test_reader.py
# One test
pixi run -e llmoxie pytest "tests/data/test_reader.py::TestParseEndUser::test_plain_dict"
# Tests whose names match a keyword
pixi run -e llmoxie pytest tests/ -k loadtest
# List the tests and count them, without running them
pixi run -e llmoxie pytest tests/ --collect-only -q
```

Always give pytest a path under `tests/`. A bare `pytest` also collects
`services/console/tests`, whose modules import packages the `llmoxie`
environment doesn't have, and stops with collection errors.

## The console

`services/console/tests` is a separate, end-to-end suite: it signs in through
Keycloak and works through the console and the gateway over HTTP, so it needs
the whole stack running. `pixi run -e llmoxie test` doesn't run it. To run it:

```bash
pixi run -e llmoxie up            # start the stack; needs docker/.env
pixi run -e llmoxie console-test
```

`console-test` runs
`docker-compose --profile test run --rm --build console-tests` in `docker/`: it
builds the suite's image and runs it in a container on the stack's network.
Setting up `docker/.env` is covered in [Local stack](local-stack.md). What the
suite covers, and how to run it against another stack, is in
[Console](console.md#tests).

Two parts need no stack. `tests/test_shapes.py` checks which fields each
response may carry, and runs from the repository root with
`pixi run -e llmoxie pytest services/console/tests/test_shapes.py`. The front
end's own tests are Vitest files beside the code in
`services/console/frontend/src`. They use the console's own Pixi workspace,
which provides Node.js, so run them from `services/console`:

```bash
cd services/console
pixi run ui-install   # npm ci: install the front end's packages, once
pixi run ui-check     # npm run check: eslint, tsc -b, then vitest run
```

In CI, `test_shapes.py` runs as part of the Console end-to-end job, but
`ui-check` doesn't run, so run it yourself. That job builds the console image,
which runs `npm run build` (`tsc -b && vite build`), so a type error does fail
it; lint and the Vitest tests don't run in CI.

## What CI runs

A pull request against `main` runs these jobs:

| Workflow   | Job                | The same check locally                                                                 |
| ---------- | ------------------ | -------------------------------------------------------------------------------------- |
| `ci.yml`   | Test on Ubuntu     | `pixi run -e llmoxie test`                                                             |
| `ci.yml`   | Pre-commit Hooks   | `pixi run -e llmoxie pre-commit-all`                                                   |
| `ci.yml`   | Console end-to-end | `pixi run -e llmoxie up`, then `pixi run -e llmoxie console-test`                      |
| `ci.yml`   | k3s bundled        | `pixi run -e llmoxie k3s-up`, then `k3s-test`, `k3s-drill-pitr` and `k3s-drill-pgdump` |
| `ci.yml`   | k3s site           | `pixi run -e llmoxie k3s-up-site`, then `k3s-test`                                     |
| `ci.yml`   | CI Summary         | Fails unless the five jobs above all passed                                            |
| `docs.yml` | Build the site     | `pixi run -e docs docs-build`                                                          |

Read the Docs also builds a preview of the site and reports it as the
`docs/readthedocs.org:llmoxie` check. CI doesn't run `okf-validate`, so run
`verify` locally before you push. The external link check (`check-links.yml`)
runs on `main` and weekly, not on pull requests.

## Other test guides

- [Backup script test](backup-script-test.md): testing the PostgreSQL backup
  script by hand against the local stack.
