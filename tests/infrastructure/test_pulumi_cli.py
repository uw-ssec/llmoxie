"""The Pulumi CLI lookup, its validate check and `infra install-pulumi` (#68).

The pip package ships the Pulumi SDK but not the `pulumi` binary that the
automation API shells out to. No test here runs or downloads a real CLI:
`pulumi version` is faked where the SDK calls it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import yaml
from pulumi import automation as auto
from semver import VersionInfo
from typer.testing import CliRunner

from llmoxie.cli import app
from llmoxie.deployment import deploy, deploy_backup, pulumi_cli
from llmoxie.deployment import validate as validate_mod
from llmoxie.deployment.deploy import DeploymentError
from llmoxie.deployment.pulumi_cli import SDK_VERSION, PulumiCLIError
from llmoxie.deployment.validate import ValidationError, check_pulumi_cli

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def fake_pulumi_cli():
    """Override conftest's stub: these tests exercise the real lookup."""


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("PULUMI_AUTOMATION_API_SKIP_VERSION_CHECK", raising=False)
    return tmp_path


@pytest.fixture()
def no_download(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("must not download the Pulumi CLI")

    monkeypatch.setattr(auto.PulumiCommand, "install", refuse)
    monkeypatch.setattr("pulumi.automation._cmd._download_to_file", refuse)


def _installed_binary(home):
    return str(home / ".pulumi" / "versions" / str(SDK_VERSION) / "bin" / "pulumi")


def _fake_clis(monkeypatch, clis: dict[str, str]):
    """Fake `pulumi version` for each binary path in clis; others are missing."""

    def check_output(args, env=None):
        if args[0] not in clis:
            raise FileNotFoundError(2, "No such file or directory", args[0])
        return f"v{clis[args[0]]}\n".encode()

    monkeypatch.setattr("pulumi.automation._cmd.subprocess.check_output", check_output)


class TestResolvePulumiCommand:
    def test_path_cli_wins(self, home, monkeypatch, no_download):
        _fake_clis(
            monkeypatch, {"pulumi": "3.200.0", _installed_binary(home): "3.273.0"}
        )

        command = pulumi_cli.resolve_pulumi_command()

        assert command.command == "pulumi"
        assert command.version == VersionInfo.parse("3.200.0")

    def test_installed_cli_when_none_on_path(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {_installed_binary(home): "3.273.0"})

        assert pulumi_cli.resolve_pulumi_command().command == _installed_binary(home)

    def test_installed_cli_when_path_cli_too_old(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {"pulumi": "3.0.0", _installed_binary(home): "3.273.0"})

        assert pulumi_cli.resolve_pulumi_command().command == _installed_binary(home)

    def test_error_when_neither(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {})

        with pytest.raises(PulumiCLIError) as e:
            pulumi_cli.resolve_pulumi_command()

        assert "not found" in str(e.value)
        assert "llmoxie infra install-pulumi" in str(e.value)
        assert pulumi_cli.PULUMI_INSTALL_DOCS in str(e.value)

    def test_error_names_a_broken_path_cli(self, home, monkeypatch, no_download):
        def check_output(args, env=None):
            if args[0] == "pulumi":
                raise subprocess.CalledProcessError(1, args)
            raise FileNotFoundError(2, "No such file or directory", args[0])

        monkeypatch.setattr(
            "pulumi.automation._cmd.subprocess.check_output", check_output
        )

        with pytest.raises(PulumiCLIError, match="pulumi on PATH is unusable"):
            pulumi_cli.resolve_pulumi_command()


class TestCheckPulumiCli:
    def test_found_reports_version(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {"pulumi": "3.200.0"})

        ok, message = check_pulumi_cli()

        assert ok
        assert "v3.200.0" in message

    def test_missing_points_to_install_pulumi(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {})

        ok, message = check_pulumi_cli()

        assert not ok
        assert "llmoxie infra install-pulumi" in message
        assert "https://www.pulumi.com/docs/install/" in message

    def test_too_old_fails(self, home, monkeypatch, no_download):
        _fake_clis(monkeypatch, {"pulumi": "3.0.0"})

        ok, message = check_pulumi_cli()

        assert not ok
        assert "Minimum version requirement failed" in message
        assert "llmoxie infra install-pulumi" in message

    def test_validate_config_fails_on_it(self, tmp_path, capsys):
        config = {
            "project": {"name": "llmaven", "environment": "dev", "location": "eastus"},
            "azure": {
                "subscription_id": "00000000-0000-0000-0000-000000000000",
                "tenant_id": "00000000-0000-0000-0000-000000000000",
                "resource_group": "rg-test",
            },
            "litellm": {
                "config_file": str(REPO_ROOT / "docker" / "config.yaml"),
                "env_vars": {"LITELLM_SALT_KEY": "test-salt"},
            },
        }
        path = tmp_path / "llmoxie-config.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        ok = (True, "ok")
        with (
            patch.object(validate_mod, "check_azure_cli", return_value=ok),
            patch.object(validate_mod, "check_subscription_access", return_value=ok),
            patch.object(validate_mod, "check_required_providers", return_value=ok),
            patch.object(validate_mod, "check_secrets", return_value=(True, [])),
            patch.object(
                validate_mod, "check_pulumi_cli", return_value=(False, "no pulumi")
            ),
            pytest.raises(ValidationError),
        ):
            validate_mod.validate_config(path)

        assert "✗ no pulumi" in capsys.readouterr().out


FAKE_COMMAND = SimpleNamespace(command="pulumi", version=SDK_VERSION)


@pytest.fixture()
def stack_env(monkeypatch):
    for name in ("PULUMI_BACKEND_URL", "AZURE_STORAGE_ACCOUNT", "AZURE_STORAGE_KEY"):
        monkeypatch.delenv(name, raising=False)
    config = SimpleNamespace(
        azure=SimpleNamespace(resource_group="rg-test", subscription_id=None),
        project=SimpleNamespace(pulumi_state_store="pulumistatetest"),
    )
    monkeypatch.setattr(deploy, "load_config", lambda path: config)
    monkeypatch.setattr(deploy, "create_pulumi_program", lambda path: None)
    monkeypatch.setattr(deploy, "_get_storage_key", lambda *args: "secret-key")
    monkeypatch.setattr(
        deploy_backup,
        "_load_backup_config",
        lambda path: {
            "azure": {"resource_group": "rg-backup"},
            "project": {
                "name": "llmaven-backup",
                "environment": "test",
                "pulumi_state_store": "pulumistatebackup",
            },
        },
    )
    monkeypatch.setattr(deploy_backup, "create_backup_storage_program", lambda p: None)
    monkeypatch.setattr(deploy_backup, "_get_storage_key", lambda *args: "secret-key")


def _get_main_stack():
    return deploy.get_stack("llmaven-test", deploy.PULUMI_PROJECT_NAME, "c.yaml")


def _get_backup_stack():
    return deploy_backup.get_backup_stack("backup.yaml")


@pytest.mark.parametrize("get", [_get_main_stack, _get_backup_stack])
class TestStacksUseTheResolvedCli:
    def test_passes_pulumi_command(self, stack_env, monkeypatch, get):
        monkeypatch.setattr(pulumi_cli, "resolve_pulumi_command", lambda: FAKE_COMMAND)
        with patch.object(auto, "create_or_select_stack") as create_stack:
            get()

        assert create_stack.call_args.kwargs["opts"].pulumi_command is FAKE_COMMAND

    def test_missing_cli_fails_before_the_stack(self, stack_env, monkeypatch, get):
        def missing():
            raise PulumiCLIError("Pulumi CLI not found")

        monkeypatch.setattr(pulumi_cli, "resolve_pulumi_command", missing)
        with (
            patch.object(auto, "create_or_select_stack") as create_stack,
            pytest.raises(DeploymentError, match="^Pulumi CLI not found$"),
        ):
            get()

        create_stack.assert_not_called()


class FakePulumiCommand:
    """Records install() calls; the constructor finds a CLI only if installed."""

    installed: set[str] = set()
    install_calls: list[dict] = []

    def __init__(self, root=None, version=None, skip_version_check=False):
        self.command = f"{root}/bin/pulumi"
        if root not in self.installed:
            raise FileNotFoundError(2, "No such file or directory", self.command)
        self.version = version

    @classmethod
    def install(cls, root=None, version=None, skip_version_check=False):
        cls.install_calls.append({"root": root, "version": version})
        cls.installed.add(root)
        return cls(root=root, version=version)


@pytest.fixture()
def fake_command_class(home, monkeypatch):
    monkeypatch.setattr(FakePulumiCommand, "installed", set())
    monkeypatch.setattr(FakePulumiCommand, "install_calls", [])
    monkeypatch.setattr(auto, "PulumiCommand", FakePulumiCommand)
    return FakePulumiCommand


class TestInstallPulumi:
    def test_default_installs_sdk_version_at_sdk_root(self, home, fake_command_class):
        result = CliRunner().invoke(app, ["infra", "install-pulumi"])

        assert result.exit_code == 0, result.output
        root = str(home / ".pulumi" / "versions" / str(SDK_VERSION))
        assert fake_command_class.install_calls == [
            {"root": root, "version": SDK_VERSION}
        ]
        assert f"{root}/bin" in result.output
        assert "use it when no pulumi is on PATH" in result.output

    def test_root_and_version_options(self, tmp_path, fake_command_class):
        root = tmp_path / "cli"

        result = CliRunner().invoke(
            app,
            ["infra", "install-pulumi", "--root", str(root), "--version", "v3.200.0"],
        )

        assert result.exit_code == 0, result.output
        assert fake_command_class.install_calls == [
            {"root": str(root.resolve()), "version": VersionInfo.parse("3.200.0")}
        ]
        assert f'export PATH="{root.resolve()}/bin:$PATH"' in result.output

    def test_already_installed_does_not_download(self, home, fake_command_class):
        root = str(home / ".pulumi" / "versions" / str(SDK_VERSION))
        fake_command_class.installed.add(root)

        result = CliRunner().invoke(app, ["infra", "install-pulumi"])

        assert result.exit_code == 0, result.output
        assert fake_command_class.install_calls == []
        assert "Already installed" in result.output

    def test_rejects_an_invalid_version(self, fake_command_class):
        result = CliRunner().invoke(
            app, ["infra", "install-pulumi", "--version", "latest"]
        )

        assert result.exit_code == 2
        assert fake_command_class.install_calls == []
