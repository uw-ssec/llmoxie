"""Find the Pulumi CLI that the automation API drives.

The automation API shells out to a `pulumi` binary, which the Python package
doesn't ship. Deploy commands use a usable `pulumi` on PATH, else the one
`llmoxie infra install-pulumi` put at the SDK's default install root. They
never download it themselves.
"""

import shutil
import subprocess
from pathlib import Path

from pulumi import automation as auto
from pulumi._version import version as SDK_VERSION

PULUMI_INSTALL_DOCS = "https://www.pulumi.com/docs/install/"

# What PulumiCommand raises when `pulumi version` can't run, fails, or reports
# a version below the SDK's minimum
UNUSABLE_CLI_ERRORS = (OSError, subprocess.CalledProcessError, auto.InvalidVersionError)


class PulumiCLIError(Exception):
    """Raised when no usable Pulumi CLI is found."""


def default_install_root(version=None) -> Path:
    """Where PulumiCommand.install puts a version by default.

    Mirrors the default in PulumiCommand.install: ~/.pulumi/versions/<version>,
    with the version matching the installed SDK.
    """
    return Path.home() / ".pulumi" / "versions" / str(version or SDK_VERSION)


def resolve_pulumi_command() -> auto.PulumiCommand:
    """Return a PulumiCommand for a usable CLI, without downloading one.

    A usable `pulumi` on PATH wins; otherwise the CLI at the default install
    root. PulumiCommand runs `pulumi version` and enforces the SDK's minimum
    CLI version (honoring PULUMI_AUTOMATION_API_SKIP_VERSION_CHECK).

    Raises:
        PulumiCLIError: If neither is usable
    """
    problems = []
    try:
        return auto.PulumiCommand()
    except FileNotFoundError:
        pass
    except UNUSABLE_CLI_ERRORS as e:
        problems.append(f"the pulumi on PATH is unusable: {str(e).rstrip('.')}")

    root = default_install_root()
    try:
        return auto.PulumiCommand(root=str(root))
    except FileNotFoundError:
        pass
    except UNUSABLE_CLI_ERRORS as e:
        problems.append(f"the pulumi in {root} is unusable: {str(e).rstrip('.')}")

    reason = "; ".join(problems) or f"Pulumi CLI not found on PATH or in {root}"
    raise PulumiCLIError(
        f"{reason}. Install it with: llmoxie infra install-pulumi "
        f"(or see {PULUMI_INSTALL_DOCS})"
    )


def describe(command: auto.PulumiCommand) -> str:
    """One line naming the CLI's version and location."""
    version = f"v{command.version}" if command.version else "(unknown version)"
    location = shutil.which(command.command) or command.command
    return f"Pulumi CLI {version} at {location}"
