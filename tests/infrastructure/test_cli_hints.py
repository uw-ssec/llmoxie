"""Check that the commands named in CLI hints and help text exist.

Hints such as "run: llmoxie status" once named commands that only exist under
`llmoxie infra`. This scans every string literal in the CLI and deployment
modules for `llmoxie <command>` and resolves it against the Typer app.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import click
import pytest
import typer

import llmoxie
from llmoxie.cli import app

SRC = Path(llmoxie.__file__).resolve().parent
SCANNED = sorted(
    [
        SRC / "cli.py",
        SRC / "infrastructure" / "config" / "loader.py",
        *(SRC / "deployment").glob("*.py"),
        *(SRC / "infrastructure_backup").glob("*.py"),
    ]
)

# "llmoxie" followed by at least one word that could be a subcommand.
HINT = re.compile(r"(?<![\w./-])llmoxie((?: [a-z][a-z0-9-]*)+)")

# Prose such as "the llmoxie infra commands" names a group, not a command.
PROSE_AFTER_GROUP = {"commands"}


def _string_literals(path: Path) -> list[str]:
    """Return every string constant in a module, f-string parts included."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def _hints() -> list[tuple[str, str]]:
    found = []
    for path in SCANNED:
        for text in _string_literals(path):
            for match in HINT.finditer(text):
                found.append((path.relative_to(SRC).as_posix(), match.group(0)))
    return found


def _resolves(words: list[str]) -> bool:
    """Walk the words down the command tree; stop at the first leaf command."""
    root = typer.main.get_command(app)
    command: click.Command = root
    for word in words:
        if not isinstance(command, click.Group):
            return True
        if word not in command.commands:
            return word in PROSE_AFTER_GROUP and command is not root
        command = command.commands[word]
    return True


HINTS = _hints()


def test_scan_finds_hints():
    assert len(HINTS) > 10


@pytest.mark.parametrize(("module", "hint"), HINTS, ids=[f"{m}:{h}" for m, h in HINTS])
def test_hint_names_a_registered_command(module, hint):
    words = hint.split()[1:]
    assert _resolves(words), f"{module} names '{hint}', which is not a command"


# --- secrets named in the init and validate hints ---------------------------

EXPORTED = re.compile(r"(LLMOXIE_SECRETS_[A-Z0-9_]+)=")
MISSING = re.compile(r"\(set (LLMOXIE_SECRETS_[A-Z0-9_]+)\)")


def _missing_secret_vars(tmp_path, monkeypatch) -> tuple[set[str], list[str]]:
    """Validate a freshly generated config with no secrets set."""
    from llmoxie.deployment import validate as validate_mod
    from llmoxie.infrastructure.config.defaults import get_config_template_yaml
    from llmoxie.infrastructure.config.loader import load_config

    config_path = tmp_path / "llmoxie-config.yaml"
    config_path.write_text(get_config_template_yaml("dev"))
    monkeypatch.setattr(validate_mod, "get_llmoxie_secrets", lambda _p=None: {})
    ok, messages = validate_mod.check_secrets(load_config(config_path))
    assert ok is False
    return set(MISSING.findall("\n".join(messages))), messages


def test_validate_hint_exports_every_missing_secret(tmp_path, monkeypatch):
    missing, messages = _missing_secret_vars(tmp_path, monkeypatch)
    assert missing
    assert set(EXPORTED.findall("\n".join(messages))) == missing


def test_init_hint_exports_every_secret_a_new_config_needs(
    tmp_path, monkeypatch, capsys
):
    from llmoxie.deployment import init as init_mod

    missing, _ = _missing_secret_vars(tmp_path, monkeypatch)
    capsys.readouterr()
    monkeypatch.setattr(init_mod, "get_azure_subscription_id", lambda: None)
    monkeypatch.setattr(init_mod, "get_azure_tenant_id", lambda: None)
    init_mod.initialize_config(
        environment="dev", output_path=tmp_path / "new.yaml", interactive=False
    )
    out = capsys.readouterr().out
    export_lines = [line for line in out.splitlines() if "export " in line]
    assert set(EXPORTED.findall("\n".join(export_lines))) == missing
