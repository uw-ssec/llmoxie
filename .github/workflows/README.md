# GitHub Actions Workflows

This directory contains GitHub Actions workflows for continuous integration and
deployment.

## Workflows

Every job runs on a Blacksmith runner (`blacksmith-4vcpu-ubuntu-2404`) except
`publish.yml`'s jobs and the reusable zizmor job, which run on GitHub's
`ubuntu-latest`. The workflows that use Pixi pin `PIXI_VERSION: v0.85.0`.

### CI Workflow (`ci.yml`)

**Purpose**: Runs the test suite, the pre-commit hooks and the console's
end-to-end suite on every push and pull request.

**Triggers**:

- Push to `main` or `feature/**` branches
- Pull requests to `main`
- Manual workflow dispatch

**Permissions and secrets**: no `permissions` block (the repository's default
`GITHUB_TOKEN` permissions) and no secrets.

**Jobs**:

#### 1. `test-linux` - Linux Tests

- **Timeout**: 30 minutes
- **Tests**: The full suite in a single step:
  `pixi run -e llmoxie pytest tests/ --verbose --tb=short --color=yes`. Any test
  failure fails the job.
- **Environment**: the `llmoxie` Pixi environment (Python 3.12). Checks out full
  history so hatch-vcs can derive the package version from the tags.
- **Caching**: the Pixi environment is cached; this job writes the cache only on
  pushes to `main`.

#### 2. `pre-commit` - Code Quality Checks

- **Timeout**: 10 minutes
- **Checks**: `pixi run -e llmoxie pre-commit-all --show-diff-on-failure`, every
  hook in `.pre-commit-config.yaml` on every file (pre-commit skips
  `services/console/`)

#### 3. `console-e2e` - Console end-to-end

- **Timeout**: 45 minutes
- **Steps**: in `docker/`, writes a `.env` from `.env.example` with throwaway
  `LITELLM_MASTER_KEY` and `OKF_HUB_MASTER_KEY_HEX` values, starts the stack
  with `docker compose up -d --build --wait --wait-timeout 900`, and runs the
  console's suite with
  `docker compose --profile test run --rm --build console-tests`. It prints the
  services' logs on failure and always removes the stack and its volumes.

#### 4. `k3s-bundled` - k3s bundled

- **Timeout**: 60 minutes
- **Steps**: raises `fs.inotify.max_user_instances` to 512 (both k3d clusters'
  nodes share the runner's limit), runs `install-k3d`, starts the local stack
  with every battery bundled (`k3s-up`, values
  `charts/llmoxie/ci/bundled-values.yaml`), and runs the Helm chart's cluster
  suite (`k3s-test`). It then runs the two restore drills, `k3s-drill-pitr` and
  `k3s-drill-pgdump`, each of which deletes and rebuilds the `llmoxie` cluster
  from the backups in `llmoxie-offsite`. On failure it prints the pods, events,
  the PostgreSQL Clusters and Backups, and every pod's logs; it always deletes
  the stack (`k3s-delete`).

#### 5. `k3s-site` - k3s site

- **Timeout**: 60 minutes
- **Steps**: as `k3s-bundled`, but the release runs on the site's own
  PostgreSQL, Redis and Azure Blob (Azurite) in the off-site cluster
  (`k3s-up-site`, values `charts/llmoxie/ci/site-values.yaml`), and only the
  cluster suite runs, no drills. On failure it also prints the off-site
  cluster's pods and logs; it always deletes the stack.

#### 6. `summary` - CI Summary

- **Needs**: `test-linux`, `pre-commit`, `console-e2e`, `k3s-bundled`,
  `k3s-site`
- **Always runs**: even if earlier jobs fail
- **Result**: writes the job results to the run summary and fails the run unless
  all five jobs succeeded

---

### Build Services Workflow (`build-services.yml`)

**Purpose**: Builds the service container images and pushes them to the GitHub
Container Registry.

**Triggers**:

- Push to `main` with changes in `docker/**`, `services/console/**`,
  `scripts/backup_postgres.py`, `scripts/restore_postgres.py`, the request
  loggers (`src/llmoxie/infrastructure/resources/adl_logger.py`,
  `spend_logger.py`), or `.github/workflows/build-services.yml`
- Release published
- Manual workflow dispatch

**Permissions and secrets**: `contents: read` and `packages: write`;
`GITHUB_TOKEN` logs in to `ghcr.io`.

**Images Built** (`ghcr.io/{repo}-<name>`):

| Image      | Dockerfile                                   | Context             | Platforms                |
| ---------- | -------------------------------------------- | ------------------- | ------------------------ |
| `mlflow`   | `docker/dockerfiles/mlflow.dockerfile`       | `docker/`           | linux/amd64, linux/arm64 |
| `litellm`  | `docker/dockerfiles/litellm.dockerfile`      | repository root     | linux/amd64              |
| `backup`   | `docker/dockerfiles/backup.dockerfile`       | repository root     | linux/amd64, linux/arm64 |
| `keycloak` | `docker/dockerfiles/keycloak.dockerfile`     | repository root     | linux/amd64, linux/arm64 |
| `console`  | `services/console/Dockerfile` (`app` target) | `services/console/` | linux/amd64              |

**Features**:

- Docker layer caching through the Blacksmith builder, keyed per Dockerfile
- Tags: the branch name, `<branch>-<sha>` on branch builds, the release's
  version and `<major>.<minor>` on releases, and `latest` on the default branch
- A `summary` job lists the images and their pull commands

---

### Documentation Workflow (`docs.yml`)

**Purpose**: Builds the Zensical docs site so a broken build fails the pull
request. Read the Docs publishes the site (`.readthedocs.yaml`); this workflow
does not.

**Triggers**:

- Pull requests to `main`
- Push to `main`
- Manual workflow dispatch

**Permissions and secrets**: `contents: read`; no secrets.

**Job** `build` (15 minutes): `pixi run -e docs docs-build`
(`zensical build --clean --strict`) in the `docs` environment. The Pixi cache is
written only on pushes to `main`. A newer run on the same pull request cancels
the running one.

---

### Publish Workflow (`publish.yml`)

**Purpose**: Builds the sdist and wheel and publishes them with PyPI trusted
publishing; no tokens are stored in the repository.

**Triggers**:

- Push to `main`: publishes a CalVer dev build (`YYYY.M.MICRO.devN`) to TestPyPI
- Release published: publishes the release to PyPI, unless it is marked as a
  pre-release

**Permissions and secrets**: `contents: read` for the build, `id-token: write`
for the two publish jobs, which run in the `testpypi` and `pypi` GitHub
environments; no secrets.

**Jobs**:

- `build`: in the `build` environment, without a Pixi cache. On a push it sets
  the dev version with `tools/release_version.py dev`; on a release it checks
  that the tag is CalVer and, after the build, that the distributions carry the
  tag's version. Runs `pixi run -e build build-dist` and uploads `dist/`.
- `publish-testpypi` (pushes only): uploads to TestPyPI, skipping versions that
  already exist.
- `publish-pypi` (non-pre-release releases only): uploads to PyPI.

---

### Check Links Workflow (`check-links.yml`)

**Purpose**: Checks external URLs in Markdown with lychee (`lychee.toml`). It
never runs on pull requests, so a third-party outage cannot fail one; the docs
build checks internal links.

**Triggers**:

- Push to `main` with changes to Markdown files, `.agents/**`, `lychee.toml`, or
  the workflow file
- Weekly, Mondays at 07:17 UTC
- Manual workflow dispatch

**Permissions and secrets**: `contents: read` and `issues: write`;
`GITHUB_TOKEN` raises GitHub's rate limit for lychee and manages the issue.

**Job** `lychee` (30 minutes): runs `pixi run -e links links-check`, reusing a
lychee cache between runs, and writes the report to the run summary. Broken
links fail the job. The weekly run also keeps one open "Broken external links"
issue: it opens or updates it while links are broken and closes it once a run
passes.

---

### Workflow Security Lint (`zizmor.yml`)

**Purpose**: Lints the workflow files for security problems with zizmor.

**Triggers**: pull requests to `main` and pushes to `main` that change
`.github/workflows/**`.

**Permissions and secrets**: grants `contents: read` and
`security-events: write`; no secrets.

**Job** `lint`: calls the organization's reusable workflow
`uw-ssec/.github/.github/workflows/zizmor-lint.yml@main` with `enforce: false`,
so findings appear as annotations and the job does not fail on them.

---

## Local Testing

### Running Tests Locally

```bash
# Install dependencies
pixi install -e llmoxie

# Run the full test suite (the same command CI runs)
pixi run -e llmoxie pytest tests/ -v

# Run pre-commit hooks on all files (the same task CI runs)
pixi run -e llmoxie pre-commit-all
```

---

## Troubleshooting

### Common Issues

**1. Pixi installation fails**

- Ensure pixi version matches `PIXI_VERSION` in workflow
- Check that `pixi.toml` and `pixi.lock` are up to date

**2. Pre-commit hooks fail**

- Run `pixi run -e llmoxie pre-commit-all` locally
- Check `.pre-commit-config.yaml` for hook configuration
- Update hooks: `pixi run -e llmoxie python -m pre_commit autoupdate` (the
  `pre-commit` Pixi task already runs `pre-commit run`, so
  `pixi run -e llmoxie pre-commit autoupdate` would run
  `pre-commit run autoupdate`)

**3. Cache issues**

- GitHub Actions cache is immutable once written
- Clear cache via GitHub UI: Settings > Actions > Caches
- Cache is scoped to branch (main branch cache is shared)

---

## Workflow Maintenance

### Updating Pixi Version

1. Update `PIXI_VERSION` in `ci.yml`
2. Test locally with new version: `pixi --version`
3. Update pixi.toml `requires-pixi` field if needed

### Adding New Tests

1. Add test files to `tests/` directory
2. CI picks them up automatically; the single `pytest tests/` step runs the
   whole directory

### Modifying Pre-commit Hooks

1. Edit `.pre-commit-config.yaml`
2. Test locally: `pixi run -e llmoxie pre-commit-all`
3. Commit changes (pre-commit will auto-update on next run)

---

## Best Practices

1. **Keep workflows fast**: Use caching, parallel jobs, and fail-fast strategies
2. **Separate concerns**: Different jobs for tests, linting, builds
3. **Platform awareness**: Use service containers on Linux; no job here runs on
   macOS
4. **Informative summaries**: Use `$GITHUB_STEP_SUMMARY` for readable output
5. **Conditional execution**: Use `if: always()` for cleanup/summary jobs
6. **Timeout limits**: Prevent runaway jobs with reasonable timeouts

---

## References

- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [Pixi Documentation](https://pixi.sh)
- [Pre-commit Documentation](https://pre-commit.com)
