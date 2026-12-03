# Testing

LLMoxie has two test suites: the main suite in `tests/`, which runs anywhere
without services or cloud accounts, and the console's end-to-end suite in
`services/console/tests`, which needs the full local stack. Every command below
runs in a Pixi environment; install the development one once with
`pixi install -e llmoxie`.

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

`verify` doesn't run the console suite or build the docs site. If your change
touches the console or the stack, also run
[the console suite](#the-console-suite); if it touches the docs, also run
`pixi run -e docs docs-build`.

## The main suite

```text
tests/
├── data/              # llmoxie.data: the request-log reader and session grouping
├── infrastructure/    # Pulumi programs, config, deploy helpers and CLI commands
├── test_platform_scope.py
├── test_release_version.py
└── test_version.py
```

- `tests/data/` tests `llmoxie.data.reader` and `llmoxie.data.group_sessions`
  against the request-log fixture in `tests/data/fixtures/`.
- `tests/infrastructure/` tests the Pulumi programs, the config schema and
  loader, the deploy and validate helpers, and the `llmoxie infra` commands. The
  Pulumi programs run against Pulumi's mocks, and `conftest.py` stands in for
  the Pulumi CLI lookup, so these tests need neither the Pulumi CLI nor an Azure
  account.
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

## The console suite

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

## What CI runs

A pull request against `main` runs these jobs:

| Workflow   | Job                | The same check locally                                            |
| ---------- | ------------------ | ----------------------------------------------------------------- |
| `ci.yml`   | Test on Ubuntu     | `pixi run -e llmoxie test`                                        |
| `ci.yml`   | Pre-commit Hooks   | `pixi run -e llmoxie pre-commit-all`                              |
| `ci.yml`   | Console end-to-end | `pixi run -e llmoxie up`, then `pixi run -e llmoxie console-test` |
| `ci.yml`   | CI Summary         | Fails unless the three jobs above all passed                      |
| `docs.yml` | Build the site     | `pixi run -e docs docs-build`                                     |

Read the Docs also builds a preview of the site and reports it as the
`docs/readthedocs.org:llmoxie` check. CI doesn't run `okf-validate`, so run
`verify` locally before you push. The external link check (`check-links.yml`)
runs on `main` and weekly, not on pull requests.

## Other test guides

- [Backup script test](backup-script-test.md): testing the PostgreSQL backup
  script by hand against the local stack.
