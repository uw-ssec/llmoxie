"""The old llmaven names keep working for one release, with a warning (#187)."""

import subprocess
import tomllib
from pathlib import Path

import pytest
from typer.testing import CliRunner

from llmoxie import cli
from llmoxie.infrastructure.resources.key_vault import get_llmoxie_secrets_from_env
from llmoxie.infrastructure.utils import secrets
from llmoxie.infrastructure.utils.secrets import (
    SecretPrefixConflictError,
    adopt_legacy_secret_env,
    load_env_file,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def warnings(monkeypatch):
    """Collect pulumi.log.warn lines and reset the once-per-run memory."""
    lines: list[str] = []
    monkeypatch.setattr(
        secrets.pulumi.log, "warn", lambda msg, *a, **k: lines.append(msg)
    )
    monkeypatch.setattr(secrets, "_warned_legacy_names", set())
    return lines


# --- LLMAVEN_SECRETS_* -> LLMOXIE_SECRETS_* ---------------------------------


def test_legacy_secret_is_copied_to_the_new_prefix(warnings):
    environ = {"LLMAVEN_SECRETS_LITELLM_MASTER_KEY": "sk-1"}
    adopt_legacy_secret_env(environ)
    assert environ["LLMOXIE_SECRETS_LITELLM_MASTER_KEY"] == "sk-1"
    assert environ["LLMAVEN_SECRETS_LITELLM_MASTER_KEY"] == "sk-1"


def test_legacy_secret_warns_once_and_never_shows_the_value(warnings):
    environ = {
        "LLMAVEN_SECRETS_LITELLM_MASTER_KEY": "sk-1",
        "LLMAVEN_SECRETS_FOO": "bar",
    }
    adopt_legacy_secret_env(environ)
    adopt_legacy_secret_env(environ)
    assert len(warnings) == 1
    assert "LLMAVEN_SECRETS_FOO" in warnings[0]
    assert "LLMAVEN_SECRETS_LITELLM_MASTER_KEY" in warnings[0]
    assert "LLMOXIE_SECRETS_" in warnings[0]
    assert "sk-1" not in warnings[0] and "bar" not in warnings[0]


def test_new_prefix_alone_does_not_warn(warnings):
    environ = {"LLMOXIE_SECRETS_FOO": "bar"}
    adopt_legacy_secret_env(environ)
    assert environ == {"LLMOXIE_SECRETS_FOO": "bar"}
    assert warnings == []


def test_both_prefixes_with_the_same_value_are_accepted(warnings):
    environ = {"LLMOXIE_SECRETS_FOO": "bar", "LLMAVEN_SECRETS_FOO": "bar"}
    adopt_legacy_secret_env(environ)
    assert environ["LLMOXIE_SECRETS_FOO"] == "bar"


def test_both_prefixes_with_different_values_fail_without_showing_values(warnings):
    environ = {"LLMOXIE_SECRETS_FOO": "new-value", "LLMAVEN_SECRETS_FOO": "old-value"}
    with pytest.raises(SecretPrefixConflictError) as excinfo:
        adopt_legacy_secret_env(environ)
    message = str(excinfo.value)
    assert "LLMOXIE_SECRETS_FOO" in message and "LLMAVEN_SECRETS_FOO" in message
    assert "new-value" not in message and "old-value" not in message


def test_env_file_with_the_legacy_prefix_loads_under_the_new_prefix(
    tmp_path, monkeypatch, warnings
):
    monkeypatch.delenv("LLMOXIE_SECRETS_FROM_FILE", raising=False)
    monkeypatch.delenv("LLMAVEN_SECRETS_FROM_FILE", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("LLMAVEN_SECRETS_FROM_FILE=value\n")
    load_env_file(env_file)
    import os

    assert os.environ["LLMOXIE_SECRETS_FROM_FILE"] == "value"
    monkeypatch.delenv("LLMOXIE_SECRETS_FROM_FILE")
    monkeypatch.delenv("LLMAVEN_SECRETS_FROM_FILE")


def test_env_file_conflicting_with_the_shell_fails(tmp_path, monkeypatch, warnings):
    monkeypatch.setenv("LLMOXIE_SECRETS_CLASH", "shell-value")
    monkeypatch.delenv("LLMAVEN_SECRETS_CLASH", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("LLMAVEN_SECRETS_CLASH=file-value\n")
    with pytest.raises(SecretPrefixConflictError):
        load_env_file(env_file)
    monkeypatch.delenv("LLMAVEN_SECRETS_CLASH", raising=False)


def test_legacy_secret_keeps_its_key_vault_name(monkeypatch, warnings):
    """Key Vault names come from the suffix, so the prefix change renames no secret."""
    monkeypatch.setenv("LLMAVEN_SECRETS_AZURE_OPENAI_API_KEY", "abc")
    monkeypatch.delenv("LLMOXIE_SECRETS_AZURE_OPENAI_API_KEY", raising=False)
    import os

    adopt_legacy_secret_env(os.environ)
    found = get_llmoxie_secrets_from_env()
    assert found["azure-openai-api-key"] == "abc"
    assert list(found).count("azure-openai-api-key") == 1
    monkeypatch.delenv("LLMOXIE_SECRETS_AZURE_OPENAI_API_KEY")


# --- config filenames -------------------------------------------------------


@pytest.mark.parametrize(
    ("present", "expected", "warns"),
    [
        ([], "llmoxie-config.yaml", False),
        (["llmoxie-config.yaml"], "llmoxie-config.yaml", False),
        (["llmaven-config.yaml"], "llmaven-config.yaml", True),
        (["llmoxie-config.yaml", "llmaven-config.yaml"], "llmoxie-config.yaml", False),
    ],
)
def test_default_config_falls_back_to_the_legacy_filename(
    tmp_path, monkeypatch, capsys, present, expected, warns
):
    monkeypatch.chdir(tmp_path)
    for name in present:
        (tmp_path / name).write_text("")
    assert cli._default_config_path(None) == Path(expected)
    err = capsys.readouterr().err
    assert ("deprecated" in err) is warns


def test_default_backup_config_falls_back_to_the_legacy_filename(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "llmaven-backup-config.yaml").write_text("")
    assert cli._default_backup_config_path(None) == Path("llmaven-backup-config.yaml")
    assert "llmoxie-backup-config.yaml" in capsys.readouterr().err


def test_explicit_config_path_is_used_as_given(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "llmoxie-config.yaml").write_text("")
    assert cli._default_config_path("llmaven-config.prod.yaml") == Path(
        "llmaven-config.prod.yaml"
    )
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(
    "name",
    [
        "llmoxie-config.yaml",
        "llmoxie-config.prod.yaml",
        "llmoxie-backup-config.yaml",
        "llmaven-config.yaml",
    ],
)
def test_config_files_under_either_name_are_gitignored(name):
    result = subprocess.run(["git", "check-ignore", "-q", name], cwd=REPO)
    assert result.returncode == 0, f"{name} is not gitignored"


# --- CLI command name -------------------------------------------------------


def test_both_commands_are_installed():
    scripts = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]["scripts"]
    assert scripts["llmoxie"] == "llmoxie.cli:main"
    assert scripts["llmaven"] == "llmoxie.cli:legacy_main"


def test_legacy_command_warns_then_runs_the_cli(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(cli, "main", lambda: ran.append(True))
    cli.legacy_main()
    assert ran == [True]
    err = capsys.readouterr().err
    assert "llmaven" in err and "llmoxie" in err and "deprecated" in err


def test_cli_adopts_legacy_secrets_before_any_command(monkeypatch):
    calls = []
    monkeypatch.setattr(
        cli, "adopt_legacy_secret_env", lambda *a, **k: calls.append(True)
    )
    result = CliRunner().invoke(cli.app, ["version"])
    assert result.exit_code == 0, result.output
    assert calls == [True]


def test_cli_reports_a_secret_prefix_conflict_and_exits(monkeypatch):
    def conflict(*a, **k):
        raise SecretPrefixConflictError(
            "LLMOXIE_SECRETS_FOO and LLMAVEN_SECRETS_FOO differ"
        )

    monkeypatch.setattr(cli, "adopt_legacy_secret_env", conflict)
    result = CliRunner().invoke(cli.app, ["version"])
    assert result.exit_code == 1
    assert "LLMAVEN_SECRETS_FOO" in result.output


def test_version_names_llmoxie():
    result = CliRunner().invoke(cli.app, ["version"])
    assert "LLMoxie version" in result.output
