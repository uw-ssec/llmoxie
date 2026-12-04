"""Initialize LLMoxie deployment configuration.

This module provides the implementation for the 'llmoxie infra init' command.
"""

import subprocess
import sys
from pathlib import Path

from ..infrastructure.config.defaults import get_config_template_yaml


def get_azure_subscription_id() -> str | None:
    """Get current Azure subscription ID from Azure CLI.

    Returns:
        Subscription ID if available, None otherwise
    """
    try:
        result = subprocess.run(
            ["az", "account", "show", "--query", "id", "-o", "tsv"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def get_azure_tenant_id() -> str | None:
    """Get current Azure tenant ID from Azure CLI.

    Returns:
        Tenant ID if available, None otherwise
    """
    try:
        result = subprocess.run(
            ["az", "account", "show", "--query", "tenantId", "-o", "tsv"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass
    return None


def prompt_for_input(prompt: str, default: str | None = None) -> str:
    """Prompt user for input with optional default value.

    Args:
        prompt: Prompt message
        default: Default value if user presses Enter

    Returns:
        User input or default value
    """
    if default:
        prompt = f"{prompt} [{default}]: "
    else:
        prompt = f"{prompt}: "

    try:
        user_input = input(prompt).strip()
        return user_input if user_input else (default or "")
    except (KeyboardInterrupt, EOFError):
        print("\nOperation cancelled.")
        sys.exit(1)


def initialize_config(
    environment: str = "dev",
    output_path: Path | None = None,
    interactive: bool = True,
) -> None:
    """Initialize LLMoxie deployment configuration.

    Generates llmoxie-config.yaml with sensible defaults for the specified environment.

    Args:
        environment: Environment to configure (dev, staging, prod)
        output_path: Output path for configuration file
        interactive: Enable interactive mode with prompts
    """
    if output_path is None:
        output_path = Path("llmoxie-config.yaml")
    else:
        output_path = Path(output_path)

    # Check if file already exists
    if output_path.exists():
        print(f"⚠️  Configuration file already exists: {output_path}")
        if interactive:
            overwrite = (
                prompt_for_input("Do you want to overwrite it? (yes/no)", "no").lower()
                == "yes"
            )
            if not overwrite:
                print("Operation cancelled.")
                return
        else:
            print(
                "Delete it, run interactively to confirm overwriting it, "
                "or choose a different path with --output."
            )
            return

    print(f"🚀 Initializing LLMoxie configuration for environment: {environment}")
    print()

    # Get Azure subscription info
    subscription_id = get_azure_subscription_id()
    tenant_id = get_azure_tenant_id()

    if interactive:
        print("📋 Configuration Setup")
        print()

        # Prompt for subscription ID
        if subscription_id:
            print(f"✓ Detected Azure subscription: {subscription_id}")
            use_detected = (
                prompt_for_input("Use this subscription? (yes/no)", "yes").lower()
                == "yes"
            )
            if not use_detected:
                subscription_id = prompt_for_input("Enter Azure subscription ID")
        else:
            print("⚠️  No Azure subscription detected.")
            print("   Make sure you're logged in: az login")
            subscription_id = prompt_for_input(
                "Enter Azure subscription ID (leave empty to set later)", ""
            )

        # Prompt for location
        location = prompt_for_input("Azure region", "eastus")

        print()
        print("ℹ️  Additional configuration can be customized in the generated file.")
        print()

    else:
        # Non-interactive mode
        location = "eastus"
        if not subscription_id:
            print("⚠️  Warning: Azure subscription ID not detected.")
            print("   Please update 'azure.subscription_id' in the generated config.")

    # Generate configuration template
    config_yaml = get_config_template_yaml(environment)

    # Replace placeholders if we have values
    if subscription_id:
        config_yaml = config_yaml.replace(
            'subscription_id: ""', f'subscription_id: "{subscription_id}"'
        )
    if tenant_id:
        config_yaml = config_yaml.replace(
            "tenant_id: null", f'tenant_id: "{tenant_id}"'
        )
    if location and location != "eastus":
        config_yaml = config_yaml.replace("location: eastus", f"location: {location}")

    # Write configuration file
    try:
        with open(output_path, "w") as f:
            f.write(config_yaml)
        print(f"✅ Configuration file created: {output_path}")
    except Exception as e:
        print(f"❌ Failed to write configuration file: {e}")
        sys.exit(1)

    # Print next steps
    print()
    print("📖 Next Steps:")
    print()
    print("1. Review and edit the configuration file:")
    print(f"   vim {output_path}")
    print()
    print("2. Set required secrets (choose one method):")
    print()
    print("   Option A: Export as environment variables:")
    print('   export LLMOXIE_SECRETS_LITELLM_MASTER_KEY="$(openssl rand -base64 32)"')
    print(
        '   export LLMOXIE_SECRETS_AZURE_API_BASE="https://your-resource.openai.azure.com"'
    )
    print('   export LLMOXIE_SECRETS_AZURE_API_KEY="your-azure-openai-key"')
    print('   export LLMOXIE_SECRETS_AZURE_API_VERSION="your-azure-openai-api-version"')
    print('   export LLMOXIE_SECRETS_ANTHROPIC_API_KEY="your-anthropic-key"')
    print('   export LLMOXIE_SECRETS_MLFLOW_EXPERIMENT_NAME="your-experiment-name"')
    print()
    print("   Option B: Create a .env file and use --env-file flag:")
    print("   Create .env.secrets with:")
    print("     LLMOXIE_SECRETS_LITELLM_MASTER_KEY=your-key-here")
    print("     LLMOXIE_SECRETS_AZURE_API_BASE=https://your-resource.openai.azure.com")
    print("     LLMOXIE_SECRETS_AZURE_API_KEY=your-azure-openai-key")
    print("     LLMOXIE_SECRETS_AZURE_API_VERSION=your-azure-openai-api-version")
    print("     LLMOXIE_SECRETS_ANTHROPIC_API_KEY=your-anthropic-key")
    print("     LLMOXIE_SECRETS_MLFLOW_EXPERIMENT_NAME=your-experiment-name")
    print()
    print("   To have the stack create the Azure AI Foundry model deployments,")
    print("   set foundry.enabled: true and list foundry.deployments; then skip the")
    print("   LLMOXIE_SECRETS_AZURE_API_* secrets, which the stack writes itself.")
    print()
    print("3. Validate the configuration:")
    print(f"   llmoxie infra validate --config {output_path}")
    print(
        f"   # Or with .env file: llmoxie infra validate --config {output_path} --env-file .env.secrets"
    )
    print()
    print("4. Deploy infrastructure:")
    print(f"   llmoxie infra deploy --config {output_path} --preview")
    print(
        f"   # Or with .env file: llmoxie infra deploy --config {output_path} --env-file .env.secrets --preview"
    )
    print()
    print("📚 Documentation:")
    print("   https://llmoxie.readthedocs.io/en/latest/azure-deployment/")
    print()
