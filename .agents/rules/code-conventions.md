# Code Conventions

**Load when:** naming a new module, class, function or constant, or answering a
style question.

## Naming

| Kind              | Convention         | Example                              |
| ----------------- | ------------------ | ------------------------------------ |
| Python modules    | `snake_case.py`    | `keycloak_users.py`                  |
| Classes           | `PascalCase`       | `DeploymentError`, `UserPlan`        |
| Functions/methods | `snake_case`       | `read_emails()`, `check_azure_cli()` |
| Constants         | `UPPER_SNAKE_CASE` | `PULUMI_PROJECT_NAME`                |
| Config files      | `kebab-case.yaml`  | `llmoxie-config.yaml`                |

## Style

Ruff lints and formats Python through pre-commit (`ruff-check --fix` and
`ruff-format`). `pyproject.toml` sets excludes and pins the lint rules to
`select = ["E4", "E7", "E9", "F"]`, Ruff's pre-0.16 defaults. Pre-commit skips
`services/console/` entirely, so Ruff does not check the console's Python. The
`.flake8` file in the repo root isn't used by any hook or CI job. Don't follow
its 120-character limit; `ruff-format` wraps at 88. Run
`pixi run -e llmoxie pre-commit-all`; see
[pre-commit-and-quality.md](pre-commit-and-quality.md).

## Follow Existing Patterns

When unsure, copy the nearest existing code:

- `src/llmoxie/cli.py`: Typer commands
- `src/llmoxie/deployment/`: `infra init|validate|deploy` logic (see
  [infrastructure.md](infrastructure.md))
- `src/llmoxie/infrastructure/resources/`: Pulumi resources
- `src/llmoxie/data/`: request-log tooling
