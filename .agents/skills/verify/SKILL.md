---
name: verify
description:
  Use before claiming work is done, before committing, and before opening a pull
  request — runs the repository's quality gate and any checks specific to the
  files that changed.
---

# Verify

Run the checks that gate a commit or PR and report their real output.

## Instructions

1. Run `git status` (never use `-uall`) and `git diff --stat` to see what
   changed. `pre-commit run --all-files` skips untracked files, so `git add` any
   new files you intend to keep (by name, never `git add -A`) before the next
   step.

2. Run the gate:

   ```bash
   pixi run -e llmoxie verify
   ```

   This runs `pre-commit-all`, `okf-validate` (`okf validate --strict --drift`),
   and `test` (`pytest tests/`, the full suite).

   `verify` passing is not CI passing. On a PR, `ci.yml` also runs `console-e2e`
   (the console's end-to-end suite against the full Docker stack), `k3s-bundled`
   and `k3s-site` (the Helm chart on the k3d local stack) and fails the run
   unless they, the tests and pre-commit all succeed, and `docs.yml` fails the
   PR if the docs site does not build. `verify` runs none of these, and
   pre-commit skips `services/console/` entirely; the extra checks below cover
   the console and the docs.

3. If a pre-commit hook reports "files were modified by this hook", re-stage
   those files and rerun `pixi run -e llmoxie verify`. Auto-fixes are expected,
   not failures. If a hook modified a file you did not touch, tell the user
   rather than silently keeping the change.

4. Run the extra checks for the files that changed:

   | Changed file                                 | Extra check                                                                                     |
   | -------------------------------------------- | ----------------------------------------------------------------------------------------------- |
   | `docker/docker-compose.yml`                  | `docker compose -f docker/docker-compose.yml config --quiet` (needs `docker/.env`)              |
   | `docker/dockerfiles/*`                       | `docker build -f docker/dockerfiles/<name> .` (`docker` for mlflow) — ask first; large pulls    |
   | `docker/dockerfiles/backup.dockerfile`       | `docker build -f docker/dockerfiles/backup.dockerfile .` — repo-root context, as in CI          |
   | `src/llmoxie/infrastructure/`, `deployment/` | `pytest tests/infrastructure/`; `llmoxie infra deploy --preview` only with human approval       |
   | `pixi.toml` / `pixi.lock`                    | `head -1 pixi.lock` still reads `version: 7` (CI runs Pixi 0.85.0); review `git diff pixi.lock` |
   | `knowledge/`                                 | Covered by `okf-validate`; see the `okf-memory` skill for its traps                             |
   | `docs/`, `zensical.toml`, included files     | `pixi run -e docs docs-build`, as `docs.yml` runs it; see below                                 |
   | `services/console/`                          | The console checks below — ask first; they build images and start the full stack                |

   Docs changes include any README or other file a docs page pulls in with
   `--8<--`, and docstrings in `src/llmoxie/`, which the API reference pages
   render. For console changes, start the stack as `console-e2e` does
   (`docker compose up -d --build --wait` in `docker/`), then run
   `pixi run -e llmoxie console-test`; for front-end changes, also run
   `pixi run ui-install` and `pixi run ui-check` in `services/console/`.

   If Docker is not available, say the check was skipped and why.

5. Report: paste the final lines of each command's output, and list any check
   that was skipped.

## Rules

- Never claim a check passed without having run it in this session and read its
  output
- Never skip hooks (`--no-verify`) to get a green result
- Never "fix" an `okf validate` failure by deleting the concept it names without
  telling the user
- A failing check is a result — report it with its output rather than retrying
  until it passes by accident
