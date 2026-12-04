"""Deploy LLMoxie infrastructure to Azure.

This module provides the implementation for the 'llmoxie infra deploy' command.
Uses Pulumi Automation API for programmatic infrastructure deployment.
"""

import json
import os
import subprocess
import time
from pathlib import Path

from pulumi import automation as auto

from ..infrastructure.config.loader import load_config, update_config_fields
from ..infrastructure.main import create_pulumi_program
from . import pulumi_cli
from .validate import ValidationError, validate_config

# The Pulumi project of the main stack. The state backend keys stacks by
# project, so every live stack sits under this name. Changing it hides them
# all: the next deploy would build fresh infrastructure beside the old. It is
# deliberately not config.project.name and not renamed by the llmoxie rebrand
# (#187). Migrating it is a separate, deliberate state move.
PULUMI_PROJECT_NAME = "llmaven"
CONTAINER_NAME = "pulumi-state"
PULUMI_BACKEND_URL = f"azblob://{CONTAINER_NAME}?storage_account={{storage_account}}"
# az error codes meaning the storage account (or its resource group) doesn't exist
AZ_NOT_FOUND_CODES = ("ResourceNotFound", "ResourceGroupNotFound")


class DeploymentError(Exception):
    """Exception raised when deployment fails."""


def _run_az_command(
    args: list[str], check: bool = True, subscription_id: str | None = None
) -> subprocess.CompletedProcess:
    """Run an Azure CLI command, in subscription_id if given.

    Passing --subscription per call keeps the user's CLI default untouched.
    """
    if subscription_id:
        args = args + ["--subscription", subscription_id]
    try:
        return subprocess.run(
            ["az"] + args,
            capture_output=True,
            text=True,
            check=check,
        )
    except subprocess.CalledProcessError as e:
        raise DeploymentError(f"Azure CLI command failed: {e.stderr.strip()}")
    except FileNotFoundError:
        raise DeploymentError(
            "Azure CLI is not installed. Install it from: https://aka.ms/InstallAzureCLI"
        )


def _get_storage_key(
    rg_name: str, storage_account: str, subscription_id: str | None
) -> str | None:
    """Get storage account key if storage exists.

    Args:
        rg_name: Resource group name
        storage_account: Storage account name
        subscription_id: Azure subscription that holds the storage account,
            or None for the Azure CLI default
    Returns:
        Storage account key if it exists, None if the storage account or its
        resource group doesn't exist
    Raises:
        DeploymentError: If the lookup fails for any other reason, such as an
            expired Azure CLI login. The message includes the az error.
    """
    result = _run_az_command(
        [
            "storage",
            "account",
            "show",
            "--name",
            storage_account,
            "--resource-group",
            rg_name,
            "--output",
            "json",
        ],
        check=False,
        subscription_id=subscription_id,
    )

    if result.returncode != 0:
        if any(code in result.stderr for code in AZ_NOT_FOUND_CODES):
            return None
        raise DeploymentError(
            f"Could not look up storage account '{storage_account}' in resource "
            f"group '{rg_name}': {result.stderr.strip()}"
        )

    try:
        keys_result = _run_az_command(
            [
                "storage",
                "account",
                "keys",
                "list",
                "--account-name",
                storage_account,
                "--resource-group",
                rg_name,
                "--output",
                "json",
            ],
            subscription_id=subscription_id,
        )
        keys = json.loads(keys_result.stdout)
        return keys[0]["value"]
    except (DeploymentError, ValueError, KeyError, IndexError) as e:
        raise DeploymentError(
            f"Could not read the key for storage account '{storage_account}' in "
            f"resource group '{rg_name}': {e}"
        ) from e


def _get_unique_name(base_name: str, max_len: int = 24) -> str:
    """Generate a unique name by appending a UUID up to max length.

    Args:
        base_name: Base name to use
        max_len: Maximum length of the final name
    Returns:
        Unique name string
    """
    import uuid

    return (base_name + uuid.uuid4().hex)[:max_len]


def initialize_azure_infra(config_path: Path) -> None:
    """Initialize Azure infrastructure for Pulumi state management and deployments.

    This function configures Azure resources used by Pulumi
    for state management and subsequent infrastructure deployments by:
    - Creating a resource group for Pulumi backend storage and all LLMoxie resources
    - Creating a storage account and a blob container for storing Pulumi states
    - Updating the configuration file with the new resource group and storage account details

    The resource group and backend storage are created
    only if their details are not present in the configuration file and do not already exist in Azure.

    Args:
        config_path: Path to LLMoxie configuration file

    Raises:
        DeploymentError: If Azure CLI commands fail or storage creation fails,
            for example when the Azure CLI is not installed or not
            authenticated, or the storage account name already exists in Azure
            or does not meet naming requirements.
    """

    config = load_config(config_path)

    # Check if backend URL is already configured
    if config.project.pulumi_state_store:
        backend_url = PULUMI_BACKEND_URL.format(
            storage_account=config.project.pulumi_state_store
        )
        print(f"   Using existing backend: {backend_url}")
        return

    # Extract configuration values
    subscription_id = config.azure.subscription_id
    project_name = config.project.name
    location = config.project.location

    # Define resource names
    rg_name = f"rg-{project_name}-{location}"
    storage_account = _get_unique_name("pulumistate", 24)
    if not (
        storage_account.isalnum()
        and storage_account == storage_account.lower()
        and 3 <= len(storage_account) <= 24
    ):
        raise DeploymentError(
            "Storage account names must only use lowercase letters and numbers, and be between 3 and 24 characters in length."
        )

    try:
        # Check if storage already exists
        storage_key = _get_storage_key(rg_name, storage_account, subscription_id)

        if storage_key is not None:
            print(f"   ✓ Storage account already exists: {storage_account}")
        else:
            # Create resource group
            _run_az_command(
                [
                    "group",
                    "create",
                    "--name",
                    rg_name,
                    "--location",
                    location,
                    "--tags",
                    "purpose=pulumi-state",
                    f"project={project_name}",
                ],
                subscription_id=subscription_id,
            )
            print(f"   ✓ Resource group created: {rg_name}")

            # Create storage account
            _run_az_command(
                [
                    "storage",
                    "account",
                    "create",
                    "--name",
                    storage_account,
                    "--resource-group",
                    rg_name,
                    "--location",
                    location,
                    "--sku",
                    "Standard_LRS",
                    "--kind",
                    "StorageV2",
                    "--tags",
                    "purpose=pulumi-state-store",
                    f"project={project_name}",
                ],
                subscription_id=subscription_id,
            )
            print(f"   ✓ Storage account created: {storage_account}")

            # Get storage account key
            result = _run_az_command(
                [
                    "storage",
                    "account",
                    "keys",
                    "list",
                    "--account-name",
                    storage_account,
                    "--resource-group",
                    rg_name,
                    "--output",
                    "json",
                ],
                subscription_id=subscription_id,
            )
            keys = json.loads(result.stdout)
            storage_key = keys[0]["value"]

            # Create blob container
            _run_az_command(
                [
                    "storage",
                    "container",
                    "create",
                    "--name",
                    CONTAINER_NAME,
                    "--account-name",
                    storage_account,
                    "--account-key",
                    storage_key,
                ],
                subscription_id=subscription_id,
            )
            print(f"   ✓ Blob container created: {CONTAINER_NAME}")

        print()
        print("   ✓ Pulumi backend storage configured.")

        # Update config file with backend info
        update_config_fields(
            config_path,
            {
                "azure.resource_group": rg_name,
                "project.pulumi_state_store": storage_account,
            },
        )
    except DeploymentError as e:
        print(f"   ⚠️ Error during Pulumi backend setup: {e}")
        raise
    except Exception as e:
        print(f"   ⚠️ Unexpected error: {e}")
        raise DeploymentError(f"   Failed to create Pulumi backend storage: {e}")


def delete_resource_group(config_path: str) -> None:
    """Delete Azure resource group using Azure CLI.

    Args:
        config_path: Path to LLMoxie configuration file

    Raises:
        AttributeError: If deletion fails. The az helper raises DeploymentError,
            and the handler then reads its missing ``stderr`` attribute.
    """
    config = load_config(config_path)
    rg_name = config.azure.resource_group

    print(f"   Deleting resource group: {rg_name}")
    try:
        _run_az_command(
            ["group", "delete", "--name", rg_name, "--yes"],
            subscription_id=config.azure.subscription_id,
        )
        print(f"   ✓ Resource group deleted: {rg_name}")
    except DeploymentError as e:
        print(f"   ⚠️ Failed to delete resource group ({rg_name}): {e.stderr}")
        raise


def pulumi_workspace_options() -> auto.LocalWorkspaceOptions:
    """Workspace options that run the Pulumi CLI found by pulumi_cli.

    Raises:
        DeploymentError: If no usable Pulumi CLI is found. Nothing is
            downloaded; `llmoxie infra install-pulumi` does that.
    """
    try:
        command = pulumi_cli.resolve_pulumi_command()
    except pulumi_cli.PulumiCLIError as e:
        raise DeploymentError(str(e))
    return auto.LocalWorkspaceOptions(pulumi_command=command)


def get_stack(
    stack_name: str,
    project_name: str,
    config_path: Path,
) -> auto.Stack:
    """Get or create a Pulumi stack using Automation API with inline program.

    Args:
        stack_name: Name of the stack
        project_name: Name of the Pulumi project
        config_path: Path to LLMoxie configuration file

    Returns:
        Stack object

    Raises:
        DeploymentError: If stack creation fails
    """
    # Before any az call or stack access, so a missing CLI fails cleanly
    opts = pulumi_workspace_options()
    try:
        # Create inline Pulumi program
        program = create_pulumi_program(config_path)

        # Load configuration and set environment variables to use Azure Blob Storage as a Pulumi backend
        config = load_config(config_path)
        rg_name = config.azure.resource_group
        storage_account = config.project.pulumi_state_store
        subscription_id = config.azure.subscription_id
        if not rg_name or not storage_account:
            raise DeploymentError("Pulumi backend is not configured properly.")

        os.environ.setdefault(
            "PULUMI_BACKEND_URL",
            PULUMI_BACKEND_URL.format(storage_account=storage_account),
        )
        os.environ.setdefault("AZURE_STORAGE_ACCOUNT", storage_account)
        if "AZURE_STORAGE_KEY" not in os.environ:
            storage_key = _get_storage_key(rg_name, storage_account, subscription_id)
            if storage_key is None:
                raise DeploymentError(
                    f"Could not read the key for Pulumi state storage account "
                    f"'{storage_account}' in resource group '{rg_name}', "
                    f"subscription '{subscription_id}'. Check that it exists "
                    "and that your Azure CLI login can access it."
                )
            os.environ["AZURE_STORAGE_KEY"] = storage_key

        # Create or select stack with inline program
        try:
            stack = auto.create_or_select_stack(
                stack_name=stack_name,
                project_name=project_name,
                program=program,
                opts=opts,
            )
            # Pin the azure-native provider to the configured subscription
            # instead of the Azure CLI default. Stack config takes precedence
            # over ARM_SUBSCRIPTION_ID and any earlier stack setting.
            if subscription_id:
                stack.set_config(
                    "azure-native:subscriptionId",
                    auto.ConfigValue(value=subscription_id),
                )
        except Exception as e:
            raise DeploymentError(f"Failed to create or select stack: {e}")

        return stack

    except Exception as e:
        raise DeploymentError(f"Failed to initialize stack: {e}")


# Preview operations that leave resources untouched
NO_CHANGE_OPS = {"same", "read"}


def _raise_if_changes(change_summary: dict) -> None:
    """Raise DeploymentError if a preview change summary contains any change.

    Args:
        change_summary: Operation counts from a Pulumi preview

    Raises:
        DeploymentError: If any operation other than same/read is planned
    """
    changes = {
        op: count
        for op, count in change_summary.items()
        if op not in NO_CHANGE_OPS and count
    }
    if changes:
        summary = ", ".join(f"{op}: {count}" for op, count in sorted(changes.items()))
        raise DeploymentError(
            f"--expect-no-changes was set but the preview plans changes ({summary}). "
            "Nothing was deployed."
        )


REALM_JOB_PROGRESS_S = 30
# The container name in the realm job's template (resources/keycloak.py)
REALM_JOB_CONTAINER = "realm-import"


def _job_logs_hint(
    job_name: str, rg: str, execution: str, container: str, sub: str | None
):
    sub_arg = f" --subscription {sub}" if sub else ""
    return (
        "Read its output with (needs the `containerapp` CLI extension): "
        f"az containerapp job logs show --name {job_name} --resource-group {rg} "
        f"--execution {execution} --container {container}{sub_arg}"
    )


def _job_status_hint(job_name: str, rg: str, execution: str, sub: str | None):
    sub_arg = f" --subscription {sub}" if sub else ""
    return (
        f"az containerapp job execution show --name {job_name} "
        f"--resource-group {rg} --job-execution-name {execution}{sub_arg}"
    )


def run_job(
    config,
    job_name: str,
    purpose: str,
    timeout_s: int = 600,
    poll_s: int = 10,
    *,
    container: str,
    label: str = "job",
) -> None:
    """Start a Container Apps job and wait for it to succeed.

    purpose is a gerund phrase ("Applying the Keycloak realm") used in progress
    and error messages; container and label name the job's container (for the
    log hint) and what progress lines call it.

    Every az call uses the configured subscription. Any terminal status other
    than Succeeded (Failed, Stopped, Degraded) fails the deploy. The timeout is
    wall-clock, so slow az calls count against it.

    Raises:
        DeploymentError: If the job fails, stops, or outlasts timeout_s
    """
    rg = config.azure.resource_group
    sub = config.azure.subscription_id

    started = _run_az_command(
        [
            "containerapp", "job", "start",
            "--name", job_name,
            "--resource-group", rg,
            "-o", "json",
        ],
        subscription_id=sub,
    )  # fmt: skip
    try:
        execution = json.loads(started.stdout).get("name")
    except (json.JSONDecodeError, AttributeError):
        execution = None
    if not execution:
        raise DeploymentError(
            f"Started job '{job_name}' ({purpose}) but could not read its execution "
            f"name from the Azure CLI output: {started.stdout.strip()}"
        )
    print(f"{purpose} (job {job_name}, execution {execution})...")

    begin = time.monotonic()
    deadline = begin + timeout_s
    last_progress = None
    status = "Unknown"
    while True:
        shown = _run_az_command(
            [
                "containerapp", "job", "execution", "show",
                "--name", job_name,
                "--resource-group", rg,
                "--job-execution-name", execution,
                "-o", "json",
            ],
            subscription_id=sub,
        )  # fmt: skip
        try:
            properties = json.loads(shown.stdout)["properties"]
            status = properties["status"]
        except (json.JSONDecodeError, KeyError, TypeError):
            raise DeploymentError(
                f"Job '{job_name}' ({purpose}) execution '{execution}': the Azure CLI "
                "returned no properties.status, so its state is unknown. Check it "
                f"with: {_job_status_hint(job_name, rg, execution, sub)}"
            )
        elapsed = int(time.monotonic() - begin)
        if status == "Succeeded":
            print(f"✓ {purpose}: done")
            return
        if status in ("Failed", "Stopped", "Degraded"):
            detail = " ".join(
                f"{k}: {properties[k]}."
                for k in ("reason", "message")
                if isinstance(properties, dict) and properties.get(k)
            )
            raise DeploymentError(
                f"Job '{job_name}' ({purpose}) execution '{execution}' ended {status}. "
                + (detail + " " if detail else "")
                + _job_logs_hint(job_name, rg, execution, container, sub)
            )
        if time.monotonic() >= deadline:
            break
        if last_progress is None or elapsed - last_progress >= REALM_JOB_PROGRESS_S:
            print(f"  {label} {status} ({elapsed}s)")
            last_progress = elapsed
        time.sleep(poll_s)

    raise DeploymentError(
        f"Job '{job_name}' ({purpose}) execution '{execution}' did not finish within "
        f"{timeout_s}s (last status {status}). Check it with: "
        f"{_job_status_hint(job_name, rg, execution, sub)}. "
        + _job_logs_hint(job_name, rg, execution, container, sub)
    )


def run_realm_job(
    config, job_name: str, timeout_s: int = 600, poll_s: int = 10
) -> None:
    """Start the Keycloak realm job and wait for it to succeed."""
    run_job(
        config,
        job_name,
        "Applying the Keycloak realm",
        timeout_s,
        poll_s,
        container=REALM_JOB_CONTAINER,
        label="realm job",
    )


# (stack output, purpose, failure subject, container) in run order
CONSOLE_JOBS = (
    (
        "console_db_job",
        "Setting up the console database",
        "setting up the console database",
        "console-db",
    ),
    (
        "console_init_job",
        "Creating the broker's LiteLLM key",
        "creating the broker's LiteLLM key",
        "console-init",
    ),
)
KNOWLEDGE_JOB = (
    "console_knowledge_job",
    "Setting up knowledge for existing organizations",
    "setting up knowledge for existing organizations",
    "console-know",
)


def console_jobs(config) -> tuple[tuple[str, str, str, str], ...]:
    """CONSOLE_JOBS, then the knowledge backfill when the hub is on."""
    if config.knowledge_hub.enabled is True:
        return (*CONSOLE_JOBS, KNOWLEDGE_JOB)
    return CONSOLE_JOBS


def _refuse_realm_rename(stack, configured: str) -> None:
    """Refuse a deploy that would rename an already-deployed realm."""
    deployed = stack.outputs().get("keycloak_realm")
    if deployed is not None and deployed.value != configured:
        raise DeploymentError(
            f"keycloak.realm.name is '{configured}' but the stack deployed realm "
            f"'{deployed.value}'. The realm name is part of the token issuer "
            "https://<keycloak.hostname>/realms/<name>, so changing it would "
            f"invalidate every client. Set it back to '{deployed.value}'."
        )


def deploy_infrastructure(
    config_path: Path,
    preview: bool = False,
    auto_approve: bool = False,
    env_file_path: Path | None = None,
    expect_no_changes: bool = False,
) -> None:
    """Deploy LLMoxie infrastructure to Azure.

    Args:
        config_path: Path to configuration file
        preview: Preview changes without deploying
        auto_approve: Automatically approve deployment
        env_file_path: Optional path to .env file to load secrets from
        expect_no_changes: Fail without deploying if the preview plans any
            resource change

    Raises:
        DeploymentError: If deployment fails
    """
    print("🚀 LLMoxie Infrastructure Deployment")
    print()

    # Validate configuration first
    print("Step 1: Validating configuration...")
    print()
    try:
        validate_config(
            config_path, strict=False, skip_secrets=False, env_file_path=env_file_path
        )
    except ValidationError as e:
        print()
        print("❌ Configuration validation failed. Fix errors and try again.")
        raise DeploymentError(str(e))

    print()
    print("=" * 70)
    print()

    # Step 2 creates the resource group and state storage when they are not
    # configured, which would be a change outside the Pulumi preview
    if expect_no_changes:
        backend_config = load_config(config_path)
        if not (
            backend_config.azure.resource_group
            and backend_config.project.pulumi_state_store
        ):
            raise DeploymentError(
                "--expect-no-changes requires an existing deployment: "
                "azure.resource_group and project.pulumi_state_store must be set."
            )

    # Initialize Azure infrastructure for Pulumi state management and subsequent deployments
    print("Step 2: Initializing Azure infrastructure...")
    initialize_azure_infra(config_path)

    print()
    print("=" * 70)
    print()

    # Load configuration from file
    config = load_config(config_path)

    # Handle Pulumi passphrase setting
    if not config.project.enable_passphrase:
        # Disable passphrase requirement by setting empty string
        os.environ.setdefault("PULUMI_CONFIG_PASSPHRASE", "")
    else:
        # Passphrase required - check if it's set
        if (
            "PULUMI_CONFIG_PASSPHRASE" not in os.environ
            or not os.environ["PULUMI_CONFIG_PASSPHRASE"]
        ):
            raise DeploymentError(
                "Passphrase protection is enabled in config but PULUMI_CONFIG_PASSPHRASE "
                "environment variable is not set. Either set the environment variable or "
                "disable passphrase protection by setting 'enable_passphrase: false' in the config."
            )

    stack_name = f"{config.project.name}-{config.project.environment}"
    project_name = PULUMI_PROJECT_NAME

    print(f"Step 3: {'Previewing' if preview else 'Deploying'} infrastructure...")
    print(f"Stack: {stack_name}")
    print(f"Location: {config.project.location}")
    print()

    try:
        # Get or create stack
        print("Initializing Pulumi stack...")
        stack = get_stack(
            stack_name=stack_name,
            project_name=project_name,
            config_path=config_path,
        )
        print(f"✓ Stack initialized: {stack_name}")
        print()

        if config.keycloak.enabled:
            _refuse_realm_rename(stack, config.keycloak.realm.name)

        # Install plugins
        print("Installing required Pulumi plugins...")
        stack.workspace.install_plugin("azure-native", "v2.0.0")
        stack.workspace.install_plugin("azuread", "v5.0.0")
        stack.workspace.install_plugin("random", "v4.0.0")
        print("✓ Plugins installed")
        print()

        # Run preview or update
        if preview:
            print("Running Pulumi preview...")
            print()

            preview_result = stack.preview(
                on_output=lambda msg: print(msg),
            )

            print()
            print("✓ Preview completed")
            print()
            print(
                f"Resources to create: {preview_result.change_summary.get('create', 0)}"
            )
            print(
                f"Resources to update: {preview_result.change_summary.get('update', 0)}"
            )
            print(
                f"Resources to delete: {preview_result.change_summary.get('delete', 0)}"
            )
            print()
            if expect_no_changes:
                _raise_if_changes(preview_result.change_summary)
            print("To deploy, run:")
            print(f"  llmoxie infra deploy --config {config_path}")
        else:
            if expect_no_changes:
                # stack.up() runs with --skip-preview, so its expect_no_changes
                # only errors after applying changes. Preview first to refuse
                # before anything is touched.
                print("Checking that the deployment makes no changes...")
                print()
                check = stack.preview(on_output=lambda msg: print(msg))
                print()
                _raise_if_changes(check.change_summary)
                print("✓ Preview plans no changes")
                print()

            # Confirm deployment
            if not auto_approve:
                print("⚠️  This will deploy infrastructure to Azure.")
                print(f"   Estimated cost: ${estimate_cost(config)}/month")
                print()
                try:
                    confirm = input("Continue? (yes/no): ").strip().lower()
                    if confirm != "yes":
                        print("Deployment cancelled.")
                        return
                except (KeyboardInterrupt, EOFError):
                    print("\nDeployment cancelled.")
                    return

            print("Running Pulumi deployment...")
            print()

            # Run update. With expect_no_changes, this still errors (after the
            # fact) if something drifted between the preview and the update.
            up_result = stack.up(
                on_output=lambda msg: print(msg),
                expect_no_changes=expect_no_changes or None,
            )

            print()
            print("=" * 70)
            print()
            print("✅ Deployment completed successfully!")
            print()

            # Show outputs
            if up_result.outputs:
                print("Deployment Outputs:")
                for key, output in up_result.outputs.items():
                    print(f"  {key}: {output.value}")
                print()

            if config.keycloak.enabled:
                job_output = (up_result.outputs or {}).get("keycloak_realm_job")
                if job_output is None:
                    raise DeploymentError(
                        "The deployment did not export keycloak_realm_job, so the "
                        "Keycloak realm was not applied."
                    )
                try:
                    run_realm_job(config, job_output.value)
                except DeploymentError as e:
                    skipped = ""
                    if config.console.enabled is True:
                        skipped = (
                            ". The console database and key jobs did not run "
                            "(console-db, console-init)."
                        )
                        if config.knowledge_hub.enabled is True:
                            skipped = (
                                ". The console database, key and knowledge jobs "
                                "did not run (console-db, console-init, "
                                "console-know)."
                            )
                    raise DeploymentError(
                        "Infrastructure deployed, but the Keycloak realm was not "
                        f"applied: {e}{skipped}"
                    )
                if config.console.enabled is True:
                    for output_name, purpose, failed, container in console_jobs(config):
                        job_output = (up_result.outputs or {}).get(output_name)
                        if job_output is None:
                            raise DeploymentError(
                                f"The deployment did not export {output_name}, so "
                                f"{failed} did not run."
                            )
                        try:
                            run_job(
                                config,
                                job_output.value,
                                purpose,
                                container=container,
                                label="console job",
                            )
                        except DeploymentError as e:
                            raise DeploymentError(
                                f"Infrastructure deployed, but {failed} did not "
                                f"finish: {e}"
                            )
                print()

            print("Next steps:")
            print(
                f"  1. Check deployment status: llmoxie infra status --config {config_path}"
            )
            print("  2. View resources in Azure Portal")
            print("  3. Access your services via the URLs shown above")
            print()

    except auto.errors.CommandError as e:
        raise DeploymentError(f"Pulumi command failed: {e}")
    except Exception as e:
        raise DeploymentError(f"Deployment failed: {e}")


def destroy_infrastructure(config_path: Path) -> None:
    """Destroy LLMoxie infrastructure in Azure.

    Args:
        config_path: Path to configuration file

    Raises:
        DeploymentError: If destruction fails
    """
    print("🗑️  LLMoxie Infrastructure Destruction")
    print()
    print("⚠️  WARNING: This will delete all resources!")
    print("⚠️  Data will be lost unless backups exist!")
    print()

    # Get stack name
    from ..infrastructure.config.loader import load_config

    config = load_config(config_path)

    # Handle Pulumi passphrase setting
    if not config.project.enable_passphrase:
        os.environ.setdefault("PULUMI_CONFIG_PASSPHRASE", "")
    else:
        if (
            "PULUMI_CONFIG_PASSPHRASE" not in os.environ
            or not os.environ["PULUMI_CONFIG_PASSPHRASE"]
        ):
            raise DeploymentError(
                "Passphrase protection is enabled in config but PULUMI_CONFIG_PASSPHRASE "
                "environment variable is not set."
            )

    stack_name = f"{config.project.name}-{config.project.environment}"
    project_name = PULUMI_PROJECT_NAME

    print(f"Stack: {stack_name}")
    print()

    try:
        # Get stack
        stack = get_stack(
            stack_name=stack_name,
            project_name=project_name,
            config_path=config_path,
        )

        # Run destroy
        print("Running Pulumi destroy...")
        stack.destroy(
            on_output=lambda msg: print(msg),
        )

        print()
        print("✅ Infrastructure destroyed successfully")
        print()

        # Optionally remove the stack
        try:
            confirm = input("Remove stack history? (yes/no): ").strip().lower()
            if confirm == "yes":
                stack.workspace.remove_stack(stack_name)
                print(f"✓ Stack {stack_name} removed")
        except (KeyboardInterrupt, EOFError):
            print("\nStack history preserved")

    except auto.errors.CommandError as e:
        raise DeploymentError(f"Pulumi destroy failed: {e}")
    except Exception as e:
        raise DeploymentError(f"Destruction failed: {e}")


def refresh_infrastructure(
    config_path: Path,
    auto_approve: bool = False,
) -> None:
    """Refresh Pulumi stack state from actual cloud resources.

    Compares the actual state of cloud resources with Pulumi's state
    without making any changes. Useful for detecting drift.

    Args:
        config_path: Path to configuration file
        auto_approve: Automatically approve refresh

    Raises:
        DeploymentError: If refresh fails
    """
    print("🔄 LLMoxie Infrastructure Refresh")
    print()

    # Get stack name
    from ..infrastructure.config.loader import load_config

    config = load_config(config_path)

    # Handle Pulumi passphrase setting
    if not config.project.enable_passphrase:
        os.environ.setdefault("PULUMI_CONFIG_PASSPHRASE", "")
    else:
        if (
            "PULUMI_CONFIG_PASSPHRASE" not in os.environ
            or not os.environ["PULUMI_CONFIG_PASSPHRASE"]
        ):
            raise DeploymentError(
                "Passphrase protection is enabled in config but PULUMI_CONFIG_PASSPHRASE "
                "environment variable is not set."
            )

    stack_name = f"{config.project.name}-{config.project.environment}"
    project_name = PULUMI_PROJECT_NAME

    print(f"Stack: {stack_name}")
    print()

    try:
        # Get stack
        print("Initializing Pulumi stack...")
        stack = get_stack(
            stack_name=stack_name,
            project_name=project_name,
            config_path=config_path,
        )
        print(f"✓ Stack initialized: {stack_name}")
        print()

        # Install plugins
        print("Installing required Pulumi plugins...")
        stack.workspace.install_plugin("azure-native", "v2.0.0")
        stack.workspace.install_plugin("azuread", "v5.0.0")
        stack.workspace.install_plugin("random", "v4.0.0")
        print("✓ Plugins installed")
        print()

        # Confirm refresh
        if not auto_approve:
            print("⚠️  This will update the stack state from actual cloud resources.")
            print("   No changes will be made to resources.")
            print()
            try:
                confirm = input("Continue? (yes/no): ").strip().lower()
                if confirm != "yes":
                    print("Refresh cancelled.")
                    return
            except (KeyboardInterrupt, EOFError):
                print("\nRefresh cancelled.")
                return

        print("Running Pulumi refresh...")
        print()

        # Run refresh
        refresh_result = stack.refresh(
            on_output=lambda msg: print(msg),
        )

        print()
        print("=" * 70)
        print()
        print("✅ Refresh completed successfully!")
        print()

        # Show summary if available
        if hasattr(refresh_result, "summary") and refresh_result.summary:
            summary = refresh_result.summary
            print("Refresh Summary:")
            if hasattr(summary, "resource_changes") and summary.resource_changes:
                for action, count in summary.resource_changes.items():
                    print(f"  {action}: {count}")
            print()

        print("Stack state has been updated from actual cloud resources.")
        print()
        print("Next steps:")
        print(
            f"  1. Check deployment status: llmoxie infra status --config {config_path}"
        )
        print("  2. If drift detected, run: llmoxie infra deploy to reconcile")
        print()

    except auto.errors.StackNotFoundError:
        print("⚠️  Stack not found")
        print()
        print("Deploy infrastructure first:")
        print(f"  llmoxie infra deploy --config {config_path}")
    except auto.errors.CommandError as e:
        raise DeploymentError(f"Pulumi refresh failed: {e}")
    except Exception as e:
        raise DeploymentError(f"Refresh failed: {e}")


def cancel_stack_operation(config_path: Path) -> None:
    """Cancel an in-progress Pulumi stack operation.

    Args:
        config_path: Path to configuration file

    Raises:
        DeploymentError: If cancel operation fails
    """
    print("🛑 Cancelling Pulumi Stack Operation")
    print()

    # Get stack name
    from ..infrastructure.config.loader import load_config

    config = load_config(config_path)

    # Handle Pulumi passphrase setting
    if not config.project.enable_passphrase:
        os.environ.setdefault("PULUMI_CONFIG_PASSPHRASE", "")
    else:
        if (
            "PULUMI_CONFIG_PASSPHRASE" not in os.environ
            or not os.environ["PULUMI_CONFIG_PASSPHRASE"]
        ):
            raise DeploymentError(
                "Passphrase protection is enabled in config but PULUMI_CONFIG_PASSPHRASE "
                "environment variable is not set."
            )

    stack_name = f"{config.project.name}-{config.project.environment}"
    project_name = PULUMI_PROJECT_NAME

    print(f"Stack: {stack_name}")
    print()

    try:
        # Get stack
        print("Initializing Pulumi stack...")
        stack = get_stack(
            stack_name=stack_name,
            project_name=project_name,
            config_path=config_path,
        )
        print(f"✓ Stack initialized: {stack_name}")
        print()

        # Cancel the stack operation
        print("Attempting to cancel in-progress operation...")
        print()

        try:
            stack.cancel()
            print()
            print("=" * 70)
            print()
            print("✅ Stack operation cancelled successfully!")
            print()
            print("Note: The operation may take a moment to fully stop.")
            print()
            print("Next steps:")
            print(
                f"  1. Check stack status: llmoxie infra status --config {config_path}"
            )
            print("  2. If needed, retry the operation")
            print()
        except Exception as e:
            # Check if there's actually no operation in progress
            if (
                "no update in progress" in str(e).lower()
                or "not found" in str(e).lower()
            ):
                print("ℹ️  No operation currently in progress on this stack.")
                print()
            else:
                raise

    except auto.errors.StackNotFoundError:
        print("⚠️  Stack not found")
        print()
        print("Deploy infrastructure first:")
        print(f"  llmoxie infra deploy --config {config_path}")
    except auto.errors.CommandError as e:
        raise DeploymentError(f"Failed to cancel stack operation: {e}")
    except Exception as e:
        raise DeploymentError(f"Cancel operation failed: {e}")


def show_deployment_status(config_path: Path) -> None:
    """Show deployment status and outputs.

    Args:
        config_path: Path to configuration file

    Raises:
        DeploymentError: If status check fails
    """
    print("📊 LLMoxie Deployment Status")
    print()

    # Get stack name
    from ..infrastructure.config.loader import load_config

    config = load_config(config_path)

    # Handle Pulumi passphrase setting
    if not config.project.enable_passphrase:
        os.environ.setdefault("PULUMI_CONFIG_PASSPHRASE", "")
    else:
        if (
            "PULUMI_CONFIG_PASSPHRASE" not in os.environ
            or not os.environ["PULUMI_CONFIG_PASSPHRASE"]
        ):
            raise DeploymentError(
                "Passphrase protection is enabled in config but PULUMI_CONFIG_PASSPHRASE "
                "environment variable is not set."
            )

    stack_name = f"{config.project.name}-{config.project.environment}"
    project_name = PULUMI_PROJECT_NAME

    print(f"Stack: {stack_name}")
    print()

    try:
        # Get stack
        stack = get_stack(
            stack_name=stack_name,
            project_name=project_name,
            config_path=config_path,
        )

        # Get stack outputs
        outputs = stack.outputs()

        if not outputs:
            print("⚠️  No deployment found or stack has no outputs")
            print()
            print("Deploy infrastructure first:")
            print(f"  llmoxie infra deploy --config {config_path}")
            return

        print("Deployment Outputs:")
        print()

        for key, output in sorted(outputs.items()):
            print(f"  {key}: {output.value}")

        print()
        print("✓ Deployment is active")
        print()

        # Get stack info
        try:
            info = stack.info()
            if info:
                print("Stack Information:")
                # Access available attributes from UpdateSummary
                if hasattr(info, "result") and info.result:
                    print(f"  Last update result: {info.result}")
                if hasattr(info, "start_time") and info.start_time:
                    print(f"  Start time: {info.start_time}")
                if hasattr(info, "end_time") and info.end_time:
                    print(f"  End time: {info.end_time}")
                if hasattr(info, "resource_changes") and info.resource_changes:
                    print(f"  Resource changes: {info.resource_changes}")
                print()
        except Exception as e:
            # Stack info may not be available in all cases
            print(f"  (Stack details unavailable: {e})")
            print()

    except auto.errors.StackNotFoundError:
        print("⚠️  Stack not found")
        print()
        print("Deploy infrastructure first:")
        print(f"  llmoxie infra deploy --config {config_path}")
    except auto.errors.CommandError as e:
        raise DeploymentError(f"Failed to get stack status: {e}")
    except Exception as e:
        raise DeploymentError(f"Status check failed: {e}")


def estimate_cost(config) -> str:
    """Estimate monthly cost.

    Args:
        config: Configuration object

    Returns:
        Cost estimate string
    """
    from .validate import estimate_monthly_cost

    min_cost, max_cost = estimate_monthly_cost(config)
    return f"{min_cost:.2f}-{max_cost:.2f}"
