"""Command-line interface for LLMoxie.

This module defines the `llmoxie` command and its `infra` and `backup-infra`
command groups.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from time import sleep
from typing import TYPE_CHECKING, NoReturn

import typer
from rich.console import Console

from llmoxie.infrastructure.utils.secrets import (
    SecretPrefixConflictError,
    adopt_legacy_secret_env,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import date

    from mlflow import MlflowClient

    from llmoxie.deployment.loadtest import LoadTestResults

console = Console()
console_err = Console(stderr=True)

app = typer.Typer(
    name="llmoxie",
    pretty_exceptions_show_locals=False,
    help="LLMoxie - CLI for the AI platform (LiteLLM gateway + MLflow observability)",
    add_completion=False,
)

CONFIG_FILE = "llmoxie-config.yaml"
BACKUP_CONFIG_FILE = "llmoxie-backup-config.yaml"
# Deprecated defaults, still found for one release (#187).
LEGACY_CONFIG_FILE = "llmaven-config.yaml"
LEGACY_BACKUP_CONFIG_FILE = "llmaven-backup-config.yaml"


@app.callback()
def _adopt_legacy_names() -> None:
    try:
        adopt_legacy_secret_env()
    except SecretPrefixConflictError as e:
        console_err.print(f"[red]✗[/red] {e}")
        raise typer.Exit(code=1)


def _resolve_config_path(config: str | None, default: str, legacy: str) -> Path:
    """The given path, else the default file, else the deprecated legacy file."""
    if config:
        return Path(config)
    if not Path(default).exists() and Path(legacy).exists():
        typer.echo(f"{legacy} is deprecated; rename it to {default}.", err=True)
        return Path(legacy)
    return Path(default)


def _default_config_path(config: str | None) -> Path:
    return _resolve_config_path(config, CONFIG_FILE, LEGACY_CONFIG_FILE)


def _default_backup_config_path(config: str | None) -> Path:
    return _resolve_config_path(config, BACKUP_CONFIG_FILE, LEGACY_BACKUP_CONFIG_FILE)


# Create subcommand for infrastructure management
infra_app = typer.Typer(
    name="infra",
    pretty_exceptions_show_locals=False,
    help="Infrastructure deployment and management commands",
    add_completion=False,
)
app.add_typer(infra_app)

# Create subcommand for backup storage infrastructure management
backup_infra_app = typer.Typer(
    name="backup-infra",
    pretty_exceptions_show_locals=False,
    help="Backup storage infrastructure commands",
    add_completion=False,
)
app.add_typer(backup_infra_app)


# Shared --env-file option: enforces consistent Typer Path validation
# across `infra validate`, `infra deploy`, and `infra extract`.
ENV_FILE_OPTION = typer.Option(
    None,
    "--env-file",
    "-e",
    help="Path to .env file containing LLMOXIE_SECRETS_* variables",
    exists=True,
    dir_okay=False,
    file_okay=True,
    readable=True,
    resolve_path=True,
    path_type=Path,
)


@infra_app.command()
def init(
    environment: str = typer.Option(
        "dev",
        "--environment",
        "-e",
        help="Environment to configure (dev, staging, prod)",
    ),
    output: str | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Output path for configuration file",
    ),
    interactive: bool = typer.Option(
        True,
        is_flag=True,
        help="Interactive mode with prompts",
    ),
) -> None:
    """Initialize LLMoxie deployment configuration.

    Generates llmoxie-config.yaml with sensible defaults for the specified environment.

    Examples:
        Interactive setup for dev:
            llmoxie infra init

        Generate prod config non-interactively:
            llmoxie infra init -e prod -o llmoxie-config.prod.yaml --no-interactive
    """
    from pathlib import Path

    from llmoxie.deployment.init import initialize_config

    output_path = Path(output) if output else Path(CONFIG_FILE)

    initialize_config(
        environment=environment,
        output_path=output_path,
        interactive=interactive,
    )


@infra_app.command()
def validate(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
    strict: bool = typer.Option(
        False,
        "--strict",
        is_flag=True,
        help="Fail on warnings (useful for CI/CD)",
    ),
    skip_secrets: bool = typer.Option(
        False,
        "--skip-secrets",
        is_flag=True,
        help="Skip secrets validation (use with caution)",
    ),
    env_file: Path | None = ENV_FILE_OPTION,
) -> None:
    """Validate LLMoxie deployment configuration.

    Validates:
    - Configuration file syntax and schema
    - Azure prerequisites and permissions
    - Secrets presence via LLMOXIE_SECRETS_* environment variables
    - Cost estimation

    Examples:
        Validate default config:
            llmoxie infra validate

        Strict validation for CI/CD:
            llmoxie infra validate --config llmoxie-config.prod.yaml --strict

        Skip secrets check (infrastructure-only validation):
            llmoxie infra validate --skip-secrets

        Load secrets from .env file:
            llmoxie infra validate --env-file .env.secrets
    """

    from llmoxie.deployment.validate import ValidationError, validate_config

    config_path = _default_config_path(config)

    try:
        validate_config(
            config_path=config_path,
            strict=strict,
            skip_secrets=skip_secrets,
            env_file_path=env_file,
        )
    except ValidationError:
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Validation failed: {e}")
        raise typer.Exit(code=1)


@infra_app.command(name="install-pulumi")
def install_pulumi(
    root: Path | None = typer.Option(
        None,
        "--root",
        help="Directory to install into (default: ~/.pulumi/versions/<version>)",
        file_okay=False,
        path_type=Path,
    ),
    version: str | None = typer.Option(
        None,
        "--version",
        help="Pulumi CLI version (default: the installed Pulumi SDK's version)",
    ),
) -> None:
    """Install the Pulumi CLI that the infra commands drive.

    The pip package includes the Pulumi SDK but not the `pulumi` binary.
    A usable `pulumi` on PATH takes precedence; otherwise the infra commands
    use the one installed at the default root. Does nothing if that version
    is already installed there.

    Examples:
        Install the version matching the SDK:
            llmoxie infra install-pulumi

        Install a given version somewhere else:
            llmoxie infra install-pulumi --version 3.200.0 --root ./pulumi-cli
    """
    from pulumi import automation as auto
    from semver import VersionInfo

    from llmoxie.deployment.pulumi_cli import (
        PULUMI_INSTALL_DOCS,
        SDK_VERSION,
        UNUSABLE_CLI_ERRORS,
        default_install_root,
        describe,
    )

    try:
        cli_version = (
            VersionInfo.parse(version.removeprefix("v")) if version else SDK_VERSION
        )
    except ValueError:
        console_err.print(f"[red]✗[/red] Not a valid version: {version}")
        raise typer.Exit(code=2)
    install_root = (
        root.expanduser().resolve() if root else default_install_root(cli_version)
    )

    try:
        command = auto.PulumiCommand(root=str(install_root), version=cli_version)
        typer.echo(f"✓ Already installed: {describe(command)}")
    except UNUSABLE_CLI_ERRORS:
        typer.echo(f"Installing Pulumi CLI v{cli_version} into {install_root} ...")
        try:
            command = auto.PulumiCommand.install(
                root=str(install_root), version=cli_version
            )
        except Exception as e:
            console_err.print(
                f"[red]✗[/red] Pulumi CLI install failed: {e}\n"
                f"  Install it manually: {PULUMI_INSTALL_DOCS}"
            )
            raise typer.Exit(code=1)
        typer.echo(f"✓ Installed {describe(command)}")

    bin_dir = install_root / "bin"
    if install_root == default_install_root():
        typer.echo(
            "The llmoxie infra commands use it when no pulumi is on PATH. "
            "To run pulumi yourself, add it to PATH:"
        )
    else:
        typer.echo(
            "The llmoxie infra commands look only on PATH and in "
            f"{default_install_root()}, so add it to PATH:"
        )
    typer.echo(f'  export PATH="{bin_dir}:$PATH"')


@infra_app.command()
def deploy(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
    preview: bool = typer.Option(
        False,
        "--preview",
        "-p",
        is_flag=True,
        help="Preview changes without deploying",
    ),
    auto_approve: bool = typer.Option(
        False,
        "--yes",
        "-y",
        is_flag=True,
        help="Automatically approve deployment",
    ),
    env_file: Path | None = ENV_FILE_OPTION,
    expect_no_changes: bool = typer.Option(
        False,
        "--expect-no-changes",
        is_flag=True,
        help="Fail without deploying if the preview plans any resource change",
    ),
) -> None:
    """Deploy LLMoxie infrastructure to Azure.

    Deploys all resources defined in the configuration file.
    Automatically validates configuration before deployment.

    Examples:
        Preview deployment:
            llmoxie infra deploy --preview

        Deploy with auto-approval:
            llmoxie infra deploy --yes

        Deploy only if nothing would change (e.g., to sync state safely):
            llmoxie infra deploy --expect-no-changes

        Deploy specific config:
            llmoxie infra deploy --config llmoxie-config.staging.yaml

        Deploy with secrets from .env file:
            llmoxie infra deploy --env-file .env.secrets
    """

    from llmoxie.deployment.deploy import DeploymentError, deploy_infrastructure

    config_path = _default_config_path(config)

    try:
        deploy_infrastructure(
            config_path=config_path,
            preview=preview,
            auto_approve=auto_approve,
            env_file_path=env_file,
            expect_no_changes=expect_no_changes,
        )
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Deployment failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Deployment failed: {e}")
        raise typer.Exit(code=1)


@infra_app.command()
def destroy(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
    auto_approve: bool = typer.Option(
        False,
        "--yes",
        "-y",
        is_flag=True,
        help="Automatically approve destruction",
    ),
) -> None:
    """Destroy LLMoxie infrastructure in Azure.

    WARNING: This will delete all resources defined in the configuration.
    Data will be lost unless backups exist.

    Examples:
        Destroy with confirmation:
            llmoxie infra destroy

        Destroy with auto-approval:
            llmoxie infra destroy --yes
    """

    from llmoxie.deployment.deploy import DeploymentError, destroy_infrastructure

    config_path = _default_config_path(config)

    if not auto_approve:
        typer.confirm(
            "⚠️  This will destroy all infrastructure. Are you sure?",
            abort=True,
        )

    try:
        destroy_infrastructure(config_path=config_path)
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Destruction failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Destruction failed: {e}")
        raise typer.Exit(code=1)


@infra_app.command()
def status(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
) -> None:
    """Show deployment status and outputs.

    Displays:
    - Stack information
    - Resource URLs
    - Connection strings
    - Deployment status

    Examples:
        Show status:
            llmoxie infra status
    """

    from llmoxie.deployment.deploy import DeploymentError, show_deployment_status

    config_path = _default_config_path(config)

    try:
        show_deployment_status(config_path=config_path)
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Status check failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Status check failed: {e}")
        raise typer.Exit(code=1)


@infra_app.command()
def refresh(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
    auto_approve: bool = typer.Option(
        False,
        "--yes",
        "-y",
        is_flag=True,
        help="Automatically approve refresh",
    ),
) -> None:
    """Refresh Pulumi stack state from actual cloud resources.

    Updates Pulumi's state to match the actual cloud resources; changes no
    cloud resources. Useful for detecting drift before the next deploy.

    Examples:
        Refresh stack state:
            llmoxie infra refresh

        Refresh with auto-approval:
            llmoxie infra refresh --yes
    """

    from llmoxie.deployment.deploy import DeploymentError, refresh_infrastructure

    config_path = _default_config_path(config)

    try:
        refresh_infrastructure(
            config_path=config_path,
            auto_approve=auto_approve,
        )
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Refresh failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Refresh failed: {e}")
        raise typer.Exit(code=1)


@infra_app.command(name="keycloak-users")
def keycloak_users(
    config: str | None = typer.Option(
        None, "--config", "-c", help="Path to configuration file"
    ),
    csv_file: Path = typer.Option(
        ..., "--csv", help="CSV with an 'email' column (the invitation CSV)"
    ),
    out: Path = typer.Option(
        ..., "--out", help="New file for the temporary passwords (created 0600)"
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Show what would be created and create nothing"
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation"),
) -> None:
    """Create Keycloak accounts for invitees from a CSV.

    Each account has a verified email and a temporary password the invitee
    must change at first sign-in. Passwords go only to --out, never the
    terminal. Needs a client IP in keycloak.admin_allowed_ips.

    Examples:
        llmoxie infra keycloak-users --csv team.csv --out passwords.csv --dry-run
        llmoxie infra keycloak-users -c llmoxie-config.yaml --csv team.csv --out passwords.csv
    """
    from llmoxie.deployment.keycloak_users import (
        KeycloakUsersError,
        create_users,
        open_admin_client,
        plan_users,
        read_emails,
    )

    config_path = _default_config_path(config)
    try:
        emails = read_emails(csv_file)
    except (ValueError, OSError) as e:
        console_err.print(f"[red]✗[/red] {e}")
        raise typer.Exit(code=1)
    if not emails:
        console_err.print(f"[red]✗[/red] {csv_file} has no email addresses")
        raise typer.Exit(code=1)
    if not dry_run and out.exists():
        console_err.print(
            f"[red]✗[/red] {out} already exists; refusing to overwrite it"
        )
        raise typer.Exit(code=1)

    try:
        client, realm = open_admin_client(config_path)
        with client:
            plan = plan_users(client, realm, emails)
            typer.echo(
                f"{len(emails)} distinct addresses: {len(plan.create)} to create, "
                f"{len(plan.existing)} already have an account (left alone)"
            )
            for email in plan.create:
                typer.echo(f"  create   {email}")
            for email in plan.existing:
                typer.echo(f"  existing {email}")
            if dry_run:
                typer.echo("Dry run: nothing created.")
                return
            if not plan.create:
                return
            if not yes and not typer.confirm(
                f"Create {len(plan.create)} accounts?", default=False
            ):
                raise typer.Exit(code=1)
            existed: list[str] = []
            created = create_users(client, realm, plan.create, out, existed)
    except KeycloakUsersError as e:
        console_err.print(f"[red]✗[/red] {e}")
        raise typer.Exit(code=1)
    for email in existed:
        typer.echo(f"  already existed {email}")
    if created:
        typer.echo(f"Created {created} accounts. Temporary passwords: {out}")
    else:
        typer.echo("Created no accounts; no password file was kept.")


class ExtractSource(str, Enum):
    litellm = "litellm"
    mlflow = "mlflow"


def _get_llmoxie_secrets(env_file: Path | None) -> dict:
    """Wrapper to keep secrets import local and easy to mock in tests."""
    from llmoxie.infrastructure.utils.secrets import get_llmoxie_secrets

    return get_llmoxie_secrets(env_file)


def _get_litellm_credentials(env_file: Path | None) -> tuple[str, str]:
    secrets = _get_llmoxie_secrets(env_file)

    # Secrets are normalized to kebab-case when loaded from LLMOXIE_SECRETS_*.
    litellm_master_key = secrets.get("litellm-master-key")
    if not litellm_master_key:
        _fail_extract("Missing: LLMOXIE_SECRETS_LITELLM_MASTER_KEY")

    litellm_base_url = secrets.get("litellm-base-url")
    if not litellm_base_url:
        _fail_extract("Missing: LLMOXIE_SECRETS_LITELLM_BASE_URL")

    return litellm_base_url, litellm_master_key


def _parse_utc_date(date_value: str) -> date:
    """Parse a YYYY-MM-DD date, exiting with a helpful message on failure."""

    try:
        return datetime.strptime(date_value, "%Y-%m-%d").date()
    except ValueError as exc:
        _fail_extract(f"Invalid date format for {date_value}: {exc}. Use YYYY-MM-DD.")


def _fail_extract(message: str, code: int = 1) -> NoReturn:
    from rich.markup import escape

    console_err.print(f"[red]✗[/red] {escape(message)}")
    raise typer.Exit(code=code)


def _serialize_to_jsonl(records: list[object]) -> str:
    import io
    import json

    import jsonlines

    buffer = io.StringIO()
    with jsonlines.Writer(
        buffer,
        dumps=lambda obj: json.dumps(obj, ensure_ascii=False),
    ) as writer:
        writer.write_all(records)

    return buffer.getvalue()


def _prepare_extract_output_file(
    output_file: Path | None,
    source: ExtractSource,
    from_date: str,
    to_date: str,
    use_zip: bool = True,
) -> Path:
    use_default_path = output_file is None
    filename_prefix = "llmaven_"
    base_suffix = f"_{from_date}_to_{to_date}"
    filename_suffix = f"{base_suffix}.zip" if use_zip else base_suffix

    if source.value == ExtractSource.litellm:
        path = output_file or Path(
            f"{filename_prefix}litellm_spend_logs{filename_suffix}"
        )
    elif source.value == ExtractSource.mlflow:
        path = output_file or Path(
            f"{filename_prefix}mlflow_experiment_traces{filename_suffix}"
        )
    else:
        _fail_extract(f"Source is not supported: {source}")

    # Ensure the output path's type matches the chosen mode (zip vs directory).
    if path.exists():
        if use_zip and path.is_dir():
            _fail_extract(
                f"Output path is a directory but zip mode is enabled: {path}. "
                "Pass --no-zip to write JSONL files into a directory."
            )
        if not use_zip and path.is_file():
            _fail_extract(
                f"Output path is a file but --no-zip writes to a directory: {path}"
            )

    # If user provided --out, ensure parent exists (argument parsing doesn’t create directories)
    if not use_default_path:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            _fail_extract(f"Cannot create output directory: {e}")

    if path.exists() and not typer.confirm(f"Output path exists: {path}. Overwrite?"):
        console.print("[yellow]![/yellow] Extraction cancelled.")
        raise typer.Exit(code=0)

    return path


class _ExtractWriter:
    """Write per-day JSONL entries to either a zip archive or a directory.

    Why: lets the extract pipeline stay shape-identical whether `--no-zip` is
    used or not, instead of branching on every writestr call.
    """

    def __init__(self, output_path: Path, *, use_zip: bool, file_prefix: str) -> None:
        self._output_path = output_path
        self._use_zip = use_zip
        # Only files named `<file_prefix>*.jsonl` are treated as previous extract
        # output; everything else in a reused directory belongs to the user.
        self._file_prefix = file_prefix
        self._zipf_ctx = None
        self._zipf = None

    def __enter__(self) -> _ExtractWriter:
        if self._use_zip:
            import zipfile

            self._zipf_ctx = zipfile.ZipFile(
                self._output_path, mode="w", compression=zipfile.ZIP_DEFLATED
            )
            # Use the __enter__ return value so callers (and test mocks) see the
            # post-__enter__ object, matching a plain `with zipfile.ZipFile(...)`.
            self._zipf = self._zipf_ctx.__enter__()
        else:
            # If the directory previously existed and the user confirmed overwrite,
            # remove stale output from a previous extract of the same source so it
            # doesn't linger alongside new output. Unrelated files are left alone.
            if self._output_path.is_dir():
                for child in self._output_path.glob(f"{self._file_prefix}*.jsonl"):
                    if child.is_file():
                        child.unlink()
            self._output_path.mkdir(parents=True, exist_ok=True)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._zipf_ctx is not None:
            self._zipf_ctx.__exit__(exc_type, exc, tb)
            self._zipf_ctx = None
            self._zipf = None

    def writestr(self, name: str, data: str) -> None:
        if self._zipf is not None:
            self._zipf.writestr(name, data)
        else:
            (self._output_path / name).write_text(data, encoding="utf-8")


class _TransientHTTPError(Exception):
    """Marker raised internally so the retry helper knows a response should be retried."""

    def __init__(self, message: str, status_code: int):
        super().__init__(message)
        self.status_code = status_code


# Retry config for transient HTTP failures (5xx + 429) and connection errors.
# Exposed at module scope so tests can monkey-patch a no-wait variant.
_RETRY_MAX_ATTEMPTS = 5
_RETRY_WAIT_MULTIPLIER = 1.0
_RETRY_WAIT_MIN_SECONDS = 1.0
_RETRY_WAIT_MAX_SECONDS = 10.0


def _is_transient_http_status(status_code: int) -> bool:
    return status_code == 429 or 500 <= status_code < 600


def _http_get_with_retry(
    client,
    *,
    url: str,
    params: dict,
    headers: dict,
):
    """Issue an HTTP GET, retrying on transient HTTP failures and connection errors.

    Retries on:
      - httpx.RequestError (connect timeouts, DNS failures, etc.)
      - HTTP 429 (rate limited)
      - HTTP 5xx (server errors)

    Non-retryable HTTP errors (e.g. 4xx other than 429) surface immediately
    via raise_for_status().
    """
    import httpx

    for attempt in range(1, _RETRY_MAX_ATTEMPTS + 1):
        try:
            resp = client.get(url, params=params, headers=headers)
            if _is_transient_http_status(resp.status_code):
                raise _TransientHTTPError(
                    f"transient HTTP {resp.status_code} from {url}",
                    status_code=resp.status_code,
                )
            resp.raise_for_status()
            return resp
        except (_TransientHTTPError, httpx.RequestError):
            if attempt == _RETRY_MAX_ATTEMPTS:
                raise
            # Exponential backoff: multiplier * 2**(attempt-1), clamped to [min, max].
            wait = _RETRY_WAIT_MULTIPLIER * 2 ** (attempt - 1)
            sleep(max(_RETRY_WAIT_MIN_SECONDS, min(wait, _RETRY_WAIT_MAX_SECONDS)))


def _extract_litellm_logs(
    start_date_obj: date,
    end_date_obj: date,
    output_file: Path,
    env_file: Path | None,
    use_zip: bool = True,
) -> None:
    import httpx

    litellm_base_url, litellm_master_key = _get_litellm_credentials(env_file)

    endpoint = f"{litellm_base_url.rstrip('/')}/spend/logs"
    headers = {"Authorization": f"Bearer {litellm_master_key}"}

    console.print(
        f"[blue]→[/blue] Extracting LiteLLM logs "
        f"{start_date_obj.isoformat()} → {end_date_obj.isoformat()} (inclusive UTC dates)"
    )

    total_records = 0

    with (
        _ExtractWriter(
            output_file, use_zip=use_zip, file_prefix="litellm_spend_logs_"
        ) as zipf,
        httpx.Client(timeout=30.0) as http_client,
    ):
        current_date = start_date_obj
        while current_date <= end_date_obj:
            date_str = current_date.isoformat()
            day_records: list[object] = []
            # failed_hours: list[int] = []

            # /spend/logs only accepts YYYY-MM-DD (no time component).
            # summarize=false returns individual records instead of daily aggregates.
            next_date_str = (current_date + timedelta(days=1)).isoformat()
            params = {
                "start_date": date_str,
                "end_date": next_date_str,
                "summarize": "false",
            }

            try:
                resp = _http_get_with_retry(
                    http_client,
                    url=endpoint,
                    params=params,
                    headers=headers,
                )
            except (_TransientHTTPError, httpx.HTTPError) as exc:
                # Retries are exhausted or the error is not transient; fail
                # rather than fall through to a stale or unbound `resp`.
                _fail_extract(f"LiteLLM /spend/logs failed for {date_str}: {exc}")

            try:
                body = resp.json()
                if not isinstance(body, list):
                    raise ValueError(f"expected list, got {type(body).__name__}")
                day_records.extend(body)
            except Exception as exc:
                console_err.print(f"[yellow]![/yellow] {date_str}: skipping ({exc})")

            total_records += len(day_records)

            try:
                jsonl_payload = _serialize_to_jsonl(day_records)
            except Exception as exc:
                _fail_extract(f"Failed to serialize records for {date_str}: {exc}")

            if day_records:
                zipf.writestr(
                    f"litellm_spend_logs_{date_str}.jsonl",
                    jsonl_payload,
                )

            console.print(f"[green]✓[/green] {date_str}: {len(day_records)} records")
            current_date += timedelta(days=1)

    console.print(
        "[green]✓[/green] Extraction complete! "
        f"{total_records} total records written to: {output_file}"
    )


def _utc_date_to_epoch_ms(d: date) -> int:
    return int(datetime.combine(d, time.min, tzinfo=UTC).timestamp() * 1000)


def _fetch_mlflow_experiment_ids_for_date_range(
    mlflow_client: MlflowClient,
    start_date_obj: date,
    end_date_obj: date,
    before_request: Callable[[], object] | None = None,
) -> list[str]:
    from mlflow.entities import ViewType

    experiment_ids: list[str] = []
    page_token: str | None = None

    # Use only creation_time as a coarse pre-filter for experiments.
    # If an experiment was created after the requested window ends, it cannot
    # contain traces from that window, so excluding it is safe.
    #
    # We intentionally do NOT filter on search_experiment's last_update_time here:
    # in practice, experiment-level update metadata is not a reliable proxy for
    # whether the experiment contains traces in the requested time range. Using it
    # can false negatives by excluding experiments that still had matching traces.
    #
    # The authoritative time filter remains the trace-level predicate in
    # search_traces(...), which filters directly on trace.timestamp_ms.
    end_ms = _utc_date_to_epoch_ms(end_date_obj)
    date_filter_string = f"creation_time < {end_ms}"

    while True:
        if before_request is not None:
            before_request()
        experiments = mlflow_client.search_experiments(
            view_type=ViewType.ACTIVE_ONLY,
            filter_string=date_filter_string,
            max_results=1000,
            page_token=page_token,
        )

        experiment_ids.extend(exp.experiment_id for exp in experiments)

        page_token = experiments.token
        if not page_token:
            break

    return experiment_ids


def _fetch_mlflow_experiment_traces_in_date_range(
    client: MlflowClient,
    experiment_ids: list[str],
    start_ms: int,
    end_ms: int,
    before_request: Callable[[], object] | None = None,
) -> list[object]:
    if not experiment_ids:
        return []

    date_filter_string = (
        f"trace.timestamp_ms >= {start_ms} AND trace.timestamp_ms < {end_ms}"
    )

    all_traces = []
    page_token: str | None = None
    page_num = 0

    with console.status("[blue]Fetching MLflow traces...[/blue]") as status:
        while True:
            page_num += 1
            status.update(
                f"[blue]Fetching MLflow traces...[/blue] "
                f"(page {page_num}, {len(all_traces)} collected)"
            )

            if before_request is not None:
                before_request()
            traces = client.search_traces(
                locations=experiment_ids,
                filter_string=date_filter_string,
                max_results=500,
                order_by=["timestamp_ms ASC"],
                page_token=page_token,
                include_spans=True,
            )

            all_traces.extend(traces)

            page_token = traces.token
            if not page_token:
                break

    return all_traces


def _get_mlflow_tracking_uri(env_file: Path | None) -> str:
    secrets = _get_llmoxie_secrets(env_file)

    # Secrets are normalized to kebab-case when loaded from LLMOXIE_SECRETS_*.
    mlflow_tracking_uri = secrets.get("mlflow-tracking-uri")
    if not mlflow_tracking_uri:
        _fail_extract("Missing: LLMOXIE_SECRETS_MLFLOW_TRACKING_URI")

    return mlflow_tracking_uri


_TOKEN_REFRESH_MARGIN_SECONDS = 60.0
_DEFAULT_TOKEN_LIFETIME_SECONDS = 300.0


def _safe_url(url: object) -> str:
    """Reduce a URL to scheme, host and path for messages (no userinfo/query)."""
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(str(url))
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        return f"{parts.scheme}://{host}{parts.path}"
    except Exception:
        return "<invalid URL>"


class _KeycloakToken:
    """Keycloak client-credentials token for MLflow, kept fresh while it runs.

    The client secret lives only here. __repr__ is masked and every failure is
    reported without chained context, so tracebacks that show locals (Typer's
    default) cannot reveal it.
    """

    __slots__ = ("_expires_at", "_secret", "_token", "_url")

    def __init__(self, url: str, secret: str) -> None:
        self._url = url
        self._secret = secret
        self._token: str | None = None
        self._expires_at = 0.0

    def __repr__(self) -> str:
        return "_KeycloakToken(<redacted>)"

    @classmethod
    def from_env_file(cls, env_file: Path | None) -> _KeycloakToken | None:
        secrets = _get_llmoxie_secrets(env_file)
        token_url = secrets.get("keycloak-token-url")
        client_secret = secrets.get("keycloak-cli-client-secret")
        if not token_url and not client_secret:
            return None
        if not token_url:
            _fail_extract("Missing: LLMOXIE_SECRETS_KEYCLOAK_TOKEN_URL")
        if not client_secret:
            _fail_extract("Missing: LLMOXIE_SECRETS_KEYCLOAK_CLI_CLIENT_SECRET")
        if not token_url.lower().startswith("https://"):
            # The client secret is posted to this URL; the message does not
            # repeat it, since it may carry credentials.
            _fail_extract(
                "keycloak-token-url must start with https://: the CLI client "
                "secret is sent to it"
            )
        return cls(token_url, client_secret)

    def _request(self) -> tuple[str | None, str | None]:
        """Return (error message, None) or (None, token); never raises."""
        import time

        import httpx

        status = ""
        try:
            response = httpx.post(
                self._url,
                data={
                    "grant_type": "client_credentials",
                    "client_id": "llmaven-cli",
                    "client_secret": self._secret,
                },
                timeout=30.0,
            )
            status = f"HTTP {response.status_code}"
            if response.status_code != 200:
                return f"Keycloak token request failed with {status}", None
            body = response.json()
            token = body["access_token"]
            if not isinstance(token, str) or not token:
                raise TypeError("access_token is not a non-empty string")
            try:
                lifetime = float(
                    body.get("expires_in", _DEFAULT_TOKEN_LIFETIME_SECONDS)
                )
            except (TypeError, ValueError):
                lifetime = _DEFAULT_TOKEN_LIFETIME_SECONDS
            self._expires_at = time.monotonic() + lifetime
        except Exception as exc:
            detail = f" ({status})" if status else ""
            return (
                f"Keycloak token request failed: {type(exc).__name__}{detail} "
                f"for {_safe_url(self._url)}",
                None,
            )
        return None, token

    def ensure_fresh(self) -> str:
        """Set MLFLOW_TRACKING_TOKEN, fetching a new token when near expiry."""
        import os
        import time

        if (
            self._token is None
            or time.monotonic() >= self._expires_at - _TOKEN_REFRESH_MARGIN_SECONDS
        ):
            error, token = self._request()
            if error is not None:
                _fail_extract(error)
            self._token = token
        os.environ["MLFLOW_TRACKING_TOKEN"] = self._token
        return self._token


def _get_mlflow_token(env_file: Path | None) -> str | None:
    """Fetch a Keycloak access token for MLflow's login, if configured."""
    source = _KeycloakToken.from_env_file(env_file)
    if source is None:
        return None
    error, token = source._request()
    if error is not None:
        _fail_extract(error)
    return token


def _extract_mlflow_logs(
    start_date_obj: date,
    end_date_obj: date,
    output_file: Path,
    env_file: Path | None,
    use_zip: bool = True,
) -> None:
    import os

    # Fail fast on a missing tracking URI, before any token request.
    _get_mlflow_tracking_uri(env_file)

    source = _KeycloakToken.from_env_file(env_file)
    if source is None:
        _extract_mlflow_traces(
            start_date_obj, end_date_obj, output_file, env_file, use_zip=use_zip
        )
        return

    # MLflow's client re-reads this per request; it is set only while the
    # extract runs and refreshed before each request batch.
    previous = os.environ.get("MLFLOW_TRACKING_TOKEN")
    try:
        source.ensure_fresh()
        _extract_mlflow_traces(
            start_date_obj,
            end_date_obj,
            output_file,
            env_file,
            use_zip=use_zip,
            before_request=source.ensure_fresh,
        )
    finally:
        if previous is None:
            os.environ.pop("MLFLOW_TRACKING_TOKEN", None)
        else:
            os.environ["MLFLOW_TRACKING_TOKEN"] = previous


def _extract_mlflow_traces(
    start_date_obj: date,
    end_date_obj: date,
    output_file: Path,
    env_file: Path | None,
    use_zip: bool = True,
    before_request: Callable[[], object] | None = None,
) -> None:
    from collections import defaultdict

    import mlflow
    from mlflow import MlflowClient

    # Initialize the MLflow client from the configured tracking backend.
    mlflow_tracking_uri = _get_mlflow_tracking_uri(env_file)
    mlflow.set_tracking_uri(mlflow_tracking_uri)
    mlflow_client = MlflowClient(tracking_uri=mlflow_tracking_uri)

    console.print(
        f"[blue]→[/blue] Extracting MLflow traces "
        f"{start_date_obj.isoformat()} → {end_date_obj.isoformat()} "
        f"(inclusive UTC dates; relevant experiments)"
    )

    # Fetch the candidate experiment ids once for the overall requested window.
    # This is only a coarse pre-filter; the authoritative date filtering happens
    # later at the trace level via trace.timestamp_ms.
    try:
        id_kwargs = {}
        if before_request is not None:
            id_kwargs["before_request"] = before_request
        experiment_ids = _fetch_mlflow_experiment_ids_for_date_range(
            mlflow_client,
            start_date_obj,
            end_date_obj,
            **id_kwargs,
        )
    except typer.Exit:
        raise
    except Exception as exc:
        _fail_extract(f"MLflow experiment search failed: {exc}")

    console.print(f"[blue]→[/blue] Found {len(experiment_ids)} MLflow experiment(s)")

    total_records = 0
    total_files_written = 0

    with _ExtractWriter(
        output_file, use_zip=use_zip, file_prefix="mlflow_traces_"
    ) as zipf:
        current_date = start_date_obj

        # Partition the export by UTC day using half-open windows [D, D+1).
        while current_date <= end_date_obj:
            next_date = current_date + timedelta(days=1)
            date_str = current_date.isoformat()

            # Fetch all traces for this UTC day across the candidate experiments.
            fetch_kwargs = {}
            if before_request is not None:
                fetch_kwargs["before_request"] = before_request
            try:
                traces = _fetch_mlflow_experiment_traces_in_date_range(
                    client=mlflow_client,
                    experiment_ids=experiment_ids,
                    start_ms=_utc_date_to_epoch_ms(current_date),
                    end_ms=_utc_date_to_epoch_ms(next_date),
                    **fetch_kwargs,
                )
            except typer.Exit:
                raise
            except Exception as exc:
                _fail_extract(f"MLflow trace search failed for {date_str}: {exc}")

            total_records += len(traces)

            # Group the day's traces by experiment id so the zip contains one file
            # per (experiment_id, UTC day) instead of mixing multiple experiments
            # into a single daily file.
            traces_by_experiment_id: dict[str, list[dict]] = defaultdict(list)

            try:
                for trace in traces:
                    # Normalize the MLflow trace object to a plain dict once, then
                    # reuse it both for grouping and JSON serialization.
                    trace_dict = trace.to_dict()
                    experiment_id = str(
                        trace_dict["info"]["trace_location"]["mlflow_experiment"][
                            "experiment_id"
                        ]
                    )
                    traces_by_experiment_id[experiment_id].append(trace_dict)
            except Exception as exc:
                _fail_extract(
                    f"Failed to group MLflow traces by experiment for {date_str}: {exc}"
                )

            # Write one JSONL file per experiment for this UTC day.
            for experiment_id, experiment_traces in traces_by_experiment_id.items():
                try:
                    jsonl_payload = _serialize_to_jsonl(experiment_traces)
                except Exception as exc:
                    _fail_extract(
                        "Failed to JSON-serialize MLflow traces for "
                        f"{date_str}, experiment {experiment_id}: {exc}"
                    )

                zipf.writestr(
                    f"mlflow_traces_{date_str}_experiment_{experiment_id}.jsonl",
                    jsonl_payload,
                )
                total_files_written += 1

            console.print(
                f"[green]✓[/green] {date_str}: {len(traces)} records "
                f"across {len(traces_by_experiment_id)} experiment(s)"
            )
            current_date = next_date

    console.print(
        "[green]✓[/green] Extraction complete! "
        f"{total_records} total records across {total_files_written} file(s) "
        f"written to: {output_file}"
    )


@infra_app.command()
def extract(
    source: ExtractSource = typer.Option(
        ExtractSource.litellm,
        "--source",
        case_sensitive=False,
        help="Extraction source: litellm or mlflow",
    ),
    from_date: str = typer.Option(
        ...,
        "--from",
        help="Start date (YYYY-MM-DD, interpreted as a UTC calendar date, inclusive)",
    ),
    to_date: str = typer.Option(
        ...,
        "--to",
        help="End date (YYYY-MM-DD, interpreted as a UTC calendar date, inclusive)",
    ),
    output_file: Path | None = typer.Option(
        None,
        "--out",
        help="Output path (zip file, or directory when --no-zip is used)",
        dir_okay=True,
        file_okay=True,
        writable=True,
        resolve_path=True,
        path_type=Path,
    ),
    no_zip: bool = typer.Option(
        False,
        "--no-zip",
        help=(
            "Write raw JSONL files into a directory instead of bundling them "
            "into a zip archive. Useful for small date ranges where unzipping "
            "is just an extra step."
        ),
    ),
    env_file: Path | None = ENV_FILE_OPTION,
) -> None:
    """Extract source logs/traces into day-partitioned JSONL files.

    Writes a zip archive, or a directory of JSONL files with --no-zip.

    Source semantics:
      - litellm: extracts /spend/logs records
      - mlflow: extracts traces from active experiments

    Timezone:
      - Input dates (--from/--to) are interpreted as UTC calendar dates.

    Date semantics:
      - Records are partitioned by UTC day using half-open intervals [D, D+1).

    Note:
      - A future enhancement could add --tz to interpret --from/--to as calendar
        dates in an arbitrary timezone, then fetch a UTC-date superset from LiteLLM
        and filter records client-side by timestamp into the desired local ranges.
    """
    if source != ExtractSource.litellm and source != ExtractSource.mlflow:
        _fail_extract(f"Source is not supported: {source}")

    # Fail before any request when the data extra is missing; main() names it.
    import jsonlines  # noqa: F401

    if source == ExtractSource.mlflow:
        import mlflow  # noqa: F401

    # Parse & validate dates
    start_date_obj = _parse_utc_date(from_date)
    end_date_obj = _parse_utc_date(to_date)

    if start_date_obj > end_date_obj:
        _fail_extract("--from must be <= --to")

    use_zip = not no_zip

    # Validate output file
    output_file = _prepare_extract_output_file(
        output_file,
        source,
        from_date,
        to_date,
        use_zip=use_zip,
    )

    if source == ExtractSource.litellm:
        _extract_litellm_logs(
            start_date_obj,
            end_date_obj,
            output_file,
            env_file,
            use_zip=use_zip,
        )
    elif source == ExtractSource.mlflow:
        _extract_mlflow_logs(
            start_date_obj,
            end_date_obj,
            output_file,
            env_file,
            use_zip=use_zip,
        )
    # else: source is validated in the initial check.


@infra_app.command()
def cancel(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to configuration file",
    ),
) -> None:
    """Cancel an in-progress Pulumi stack operation.

    Cancels any currently running update, refresh, or destroy operation
    on the stack. This is useful when an operation is stuck or taking
    too long.

    Examples:
        Cancel in-progress operation:
            llmoxie infra cancel

        Cancel operation for specific config:
            llmoxie infra cancel --config llmoxie-config.staging.yaml
    """

    from llmoxie.deployment.deploy import DeploymentError, cancel_stack_operation

    config_path = _default_config_path(config)

    try:
        cancel_stack_operation(config_path=config_path)
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Cancel failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Cancel failed: {e}")
        raise typer.Exit(code=1)


def _print_loadtest_results(results: LoadTestResults) -> None:
    from rich.table import Table

    table = Table(title="Load Test Results", show_header=True, header_style="bold")
    table.add_column("Metric", style="dim")
    table.add_column("Value")

    rows = [
        ("Workers", str(results.workers)),
        ("Dataset size", f"{results.dataset_size:,} request(s)"),
        ("Total requests sent", f"{results.total_requests:,}"),
        ("Requests not sent", f"{results.unsent_requests:,}"),
        ("Failed requests", f"{results.failed_requests:,}"),
        ("  Content policy (400)", f"{results.content_policy_errors:,}"),
        ("Fallback requests", f"{results.fallback_requests:,}"),
        (
            "Fallback rate",
            "unknown"
            if results.fallback_rate_pct is None
            else f"{results.fallback_rate_pct:.2f}%",
        ),
        ("  Unclassified", f"{results.fallback_unclassified_requests:,}"),
        ("Served model counts", results.served_model_counts_json),
        ("Error rate", f"{results.error_rate_pct:.2f}%"),
        ("Throughput", f"{results.throughput_rps:.1f} req/s"),
        ("Latency p50", f"{results.latency_p50_ms:.0f} ms"),
        ("Latency p95", f"{results.latency_p95_ms:.0f} ms"),
        ("Latency p99", f"{results.latency_p99_ms:.0f} ms"),
        ("Latency avg", f"{results.latency_avg_ms:.0f} ms"),
        ("Tokens in  (total)", f"{results.tokens_in_total:,}"),
        ("Tokens out (total)", f"{results.tokens_out_total:,}"),
        ("Tokens in  (avg)", f"{results.tokens_in_avg:.1f}"),
        ("Tokens out (avg)", f"{results.tokens_out_avg:.1f}"),
    ]
    for label, value in rows:
        table.add_row(label, value)
    console.print(table)


@infra_app.command()
def loadtest(
    requests_file: Path = typer.Argument(
        ...,
        help="JSONL file of LiteLLM proxy log entries (each line must contain a proxy_server_request field)",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        resolve_path=True,
    ),
    workers: int = typer.Option(
        50, "--workers", "-w", min=1, help="Number of concurrent virtual users"
    ),
    model: str = typer.Option(
        ...,
        "--model",
        "-m",
        help="Anthropic model name to test (e.g. claude-haiku-4-5-20251001). Must match a model configured on the proxy.",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Save results to a file: CSV for a .csv path, JSON otherwise",
        dir_okay=False,
        resolve_path=True,
    ),
    env_file: Path | None = ENV_FILE_OPTION,
) -> None:
    """Load test the LiteLLM proxy using historical requests.

    Reads LLMOXIE_SECRETS_LITELLM_BASE_URL and LLMOXIE_SECRETS_LITELLM_MASTER_KEY
    from the environment (or --env-file).  Only Anthropic Messages entries
    (call_type 'anthropic_messages') are replayed, each exactly once, to the
    proxy's /v1/messages endpoint with --model substituted.  Failed responses,
    including request previews, are logged to errors-<model>-<workers>-<ts>.log
    in the current directory.

    Examples:
        Quick smoke test with 10 workers:
            llmoxie infra loadtest requests.jsonl --model claude-haiku-4-5-20251001 --workers 10

        Higher concurrency with results appended to a CSV:
            llmoxie infra loadtest requests.jsonl \\
                --model claude-haiku-4-5-20251001 \\
                --workers 150 --output results.csv --env-file .env
    """
    from llmoxie.deployment.loadtest import (
        _ANTHROPIC_API_PATH,
        LoadTestError,
        _load_requests,
        preflight_check,
        run_load_test,
        save_results,
    )

    base_url, api_key = _get_litellm_credentials(env_file)

    # ── Preflight: fire one request so failures are immediately visible ──────
    try:
        sample_dataset = _load_requests(requests_file, model=model)
    except LoadTestError as e:
        console_err.print(f"[red]✗[/red] {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Failed to load requests file: {e}")
        raise typer.Exit(code=1)
    console.print(
        f"[blue]→[/blue] Loaded {len(sample_dataset):,} request(s) from {requests_file.name}"
    )

    if not sample_dataset:
        console_err.print("[red]✗[/red] No valid requests found in JSONL file")
        raise typer.Exit(code=1)

    first_req = sample_dataset[0]
    console.print(
        f"[blue]→[/blue] Preflight check against {base_url.rstrip('/')}{_ANTHROPIC_API_PATH}"
    )
    pf = preflight_check(base_url, api_key, _ANTHROPIC_API_PATH, first_req)
    if pf.error:
        console_err.print(f"[red]✗[/red] Preflight failed — {pf.error}")
        console_err.print(f"  URL: {pf.url}")
        if pf.response_body:
            console_err.print(f"  Response: {pf.response_body}")
        raise typer.Exit(code=1)
    elif not pf.ok:
        console_err.print(
            f"[red]✗[/red] Preflight got HTTP {pf.status_code} — aborting load test"
        )
        console_err.print(f"  URL:      {pf.url}")
        console_err.print(f"  Response: {pf.response_body}")
        raise typer.Exit(code=1)
    else:
        console.print("[green]✓[/green] Preflight OK (HTTP 200)")

    console.print(f"[blue]→[/blue] Starting load test: {workers} workers")

    _ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    _safe_model = re.sub(r"[^a-zA-Z0-9_-]", "_", model)
    error_log = Path(f"errors-{_safe_model}-{workers}-{_ts}.log")

    try:
        results = run_load_test(
            requests_file=requests_file,
            base_url=base_url,
            api_key=api_key,
            model=model,
            workers=workers,
            error_log=error_log,
        )
    except LoadTestError as e:
        console_err.print(f"[red]✗[/red] Load test failed: {e}")
        raise typer.Exit(code=1)

    _print_loadtest_results(results)

    if output:
        save_results(results, output)
        console.print(f"[green]✓[/green] Results saved to {output}")

    if error_log.exists():
        n = sum(1 for _ in error_log.open(encoding="utf-8"))
        console.print(f"[yellow]![/yellow] {n} error(s) logged to {error_log}")

    if results.unsent_requests:
        console_err.print(
            f"[red]✗[/red] Load test stopped at its deadline with "
            f"{results.unsent_requests:,} request(s) not sent; results are partial"
        )
        raise typer.Exit(code=1)


@backup_infra_app.command(name="deploy")
def backup_infra_deploy(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to backup configuration file",
    ),
    preview: bool = typer.Option(
        False,
        "--preview",
        "-p",
        is_flag=True,
        help="Preview changes without deploying",
    ),
    auto_approve: bool = typer.Option(
        False,
        "--yes",
        "-y",
        is_flag=True,
        help="Automatically approve deployment",
    ),
) -> None:
    """Deploy the backup storage infrastructure to Azure.

    Creates the resource group, storage account, and pg-backups container
    in an isolated stack. This stack is intentionally separate from the main
    stack so that backups survive a main-stack destroy.

    Examples:
        Preview deployment:
            llmoxie backup-infra deploy --preview

        Deploy with auto-approval:
            llmoxie backup-infra deploy --yes

        Deploy with explicit config path:
            llmoxie backup-infra deploy --config llmoxie-backup-config.yaml
    """

    from llmoxie.deployment.deploy_backup import DeploymentError, deploy_backup_storage

    config_path = _default_backup_config_path(config)

    try:
        deploy_backup_storage(
            config_path=config_path,
            preview=preview,
            auto_approve=auto_approve,
        )
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] Backup deployment failed: {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Backup deployment failed: {e}")
        raise typer.Exit(code=1)


@backup_infra_app.command(name="output")
def backup_infra_output(
    config: str | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to backup configuration file",
    ),
    secret: str | None = typer.Option(
        None,
        "--secret",
        help="Name of a secret output to retrieve (revealed in plaintext)",
    ),
    name: str | None = typer.Option(
        None,
        "--name",
        "-n",
        help="Name of a non-secret output to retrieve",
    ),
) -> None:
    """Print a backup stack output value to stdout.

    Use --secret to retrieve and reveal secret outputs (e.g. connection strings).
    Use --name for non-secret outputs. Exactly one of --secret or --name is required.

    The value is printed to stdout so it can be captured by a subshell.

    Examples:
        Retrieve the storage connection string:
            llmoxie backup-infra output \\
              --config llmoxie-backup-config.yaml \\
              --secret backup_storage_connection_string

        Capture into the variable named by backup_job.connection_string_env
        (default LLMOXIE_SECRETS_BACKUP_STORAGE_CONNECTION_STRING):
            export LLMOXIE_SECRETS_BACKUP_STORAGE_CONNECTION_STRING=$(llmoxie backup-infra output \\
              --config llmoxie-backup-config.yaml \\
              --secret backup_storage_connection_string)
    """

    from llmoxie.deployment.deploy_backup import (
        DeploymentError,
        get_backup_stack_output,
    )

    if secret is None and name is None:
        console_err.print(
            "[red]✗[/red] Provide --secret <output-name> or --name <output-name>."
        )
        raise typer.Exit(code=1)
    if secret is not None and name is not None:
        console_err.print("[red]✗[/red] --secret and --name are mutually exclusive.")
        raise typer.Exit(code=1)

    config_path = _default_backup_config_path(config)
    output_name = secret if secret is not None else name
    reveal = secret is not None

    try:
        value = get_backup_stack_output(
            config_path=config_path,
            output_name=output_name,
            reveal_secret=reveal,
        )
        # Shell-captured values must bypass Rich's wrapping and tab expansion.
        typer.echo(value)
    except DeploymentError as e:
        console_err.print(f"[red]✗[/red] {e}")
        raise typer.Exit(code=1)
    except Exception as e:
        console_err.print(f"[red]✗[/red] Failed to retrieve output: {e}")
        raise typer.Exit(code=1)


@app.command()
def version() -> None:
    """Display the LLMoxie version."""
    from llmoxie import __version__

    console.print(f"LLMoxie version {__version__}")


# Top-level modules that only an optional extra installs.
_EXTRA_FOR_MODULE = {
    "mlflow": "data",
    "jsonlines": "data",
    "locust": "loadtest",
    "gevent": "loadtest",
}


def main() -> None:
    """Entry point for the CLI."""
    try:
        app()
    except ModuleNotFoundError as e:
        extra = _EXTRA_FOR_MODULE.get((e.name or "").split(".")[0])
        if extra is None:
            raise
        console_err.print(
            f"[red]✗[/red] This command needs {e.name}, from the {extra} extra. "
            f"Install it with: pip install 'llmoxie\\[{extra}]'"
        )
        raise SystemExit(1)


def legacy_main() -> None:
    """Entry point for the deprecated `llmaven` command."""
    typer.echo("The `llmaven` command is deprecated; use `llmoxie` instead.", err=True)
    main()


if __name__ == "__main__":
    main()
