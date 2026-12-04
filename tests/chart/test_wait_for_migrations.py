"""wait_for_migrations.py, the init container that holds a LiteLLM replica back
until the migration Job has applied every migration its image ships, run
against a stub psycopg and a folder of migrations instead of a server."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

from .helm import CHART

SCRIPT = CHART / "files" / "wait_for_migrations.py"
PASSWORD = "db-password-never-printed"


class OperationalError(Exception):
    pass


class UndefinedTable(Exception):
    pass


class FakeLedger:
    """Answers each connection with the next scripted outcome: a list of
    finished migration names, or an exception to raise."""

    def __init__(self) -> None:
        self.outcomes: list = []
        self.queries: list[str] = []
        self.connects: list[tuple] = []

    def connect(self, *args, **kwargs):
        self.connects.append((args, kwargs))
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, OperationalError):  # the server does not answer
            raise outcome
        ledger = self

        class Connection:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, query, params=None):
                ledger.queries.append(str(query))
                if isinstance(outcome, Exception):  # e.g. no ledger table yet
                    raise outcome

                class Cursor:
                    def fetchall(self):
                        return [(name,) for name in outcome]

                return Cursor()

        return Connection()


@pytest.fixture
def ledger(monkeypatch: pytest.MonkeyPatch) -> FakeLedger:
    fake = FakeLedger()
    psycopg = types.ModuleType("psycopg")
    psycopg.connect = fake.connect
    psycopg.OperationalError = OperationalError
    errors = types.ModuleType("psycopg.errors")
    errors.UndefinedTable = UndefinedTable
    psycopg.errors = errors
    monkeypatch.setitem(sys.modules, "psycopg", psycopg)
    monkeypatch.setitem(sys.modules, "psycopg.errors", errors)
    monkeypatch.setenv("PGHOST", "llmoxie-postgres-rw")
    monkeypatch.setenv("PGDATABASE", "litellm_db")
    monkeypatch.setenv("PGPASSWORD", PASSWORD)
    monkeypatch.setenv("WAIT_SECONDS", "600")
    return fake


@pytest.fixture
def shipped_folder(tmp_path: Path) -> Path:
    """A migrations folder as litellm_proxy_extras ships it: one directory per
    migration, beside Prisma's lock file."""
    folder = tmp_path / "migrations"
    for name in ("20250326162113_baseline", "20250326171002_add_daily_user_table"):
        (folder / name).mkdir(parents=True)
        (folder / name / "migration.sql").write_text("SELECT 1;")
    (folder / "migration_lock.toml").write_text('provider = "postgresql"\n')
    return folder


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch, shipped_folder: Path):
    spec = importlib.util.spec_from_file_location("wait_for_migrations", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.slept = []
    monkeypatch.setattr(module.time, "sleep", module.slept.append)
    monkeypatch.setattr(module, "migrations_folder", lambda: shipped_folder)
    return module


def test_pending_is_what_the_image_ships_and_the_ledger_lacks(script) -> None:
    pending = script.pending
    assert pending({"1_a", "2_b"}, {"1_a"}) == {"2_b"}
    assert (
        pending({"1_a"}, {"1_a", "0_older"}) == set()
    )  # a database ahead of the image does not block


def test_shipped_names_are_the_migration_directories(script, shipped_folder) -> None:
    assert script.shipped(shipped_folder) == {
        "20250326162113_baseline",
        "20250326171002_add_daily_user_table",
    }


def test_the_ledger_counts_only_finished_migrations_never_rolled_back(
    script, ledger
) -> None:
    ledger.outcomes = [["20250326162113_baseline"]]
    assert script.finished() == {"20250326162113_baseline"}
    (query,) = ledger.queries
    assert "_prisma_migrations" in query
    assert "finished_at IS NOT NULL" in query and "rolled_back_at IS NULL" in query


def test_libpq_reads_the_login_from_the_environment(script, ledger) -> None:
    ledger.outcomes = [[]]
    script.finished()
    (args, kwargs) = ledger.connects[0]
    assert args == ("",) and PASSWORD not in repr(kwargs)


def test_it_waits_until_the_job_has_applied_every_migration(
    script, ledger, capsys
) -> None:
    ledger.outcomes = [
        OperationalError("connection refused"),  # the server is not up
        UndefinedTable('relation "_prisma_migrations" does not exist'),  # no Job yet
        ["20250326162113_baseline"],  # the Job is halfway
        ["20250326162113_baseline", "20250326171002_add_daily_user_table"],
    ]
    assert script.main() == 0
    assert len(script.slept) == 3
    out = capsys.readouterr()
    assert "1 of 2 migrations" in out.out
    assert PASSWORD not in out.out + out.err


def test_it_gives_up_naming_what_is_missing(
    script, ledger, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("WAIT_SECONDS", "0")
    ledger.outcomes = [["20250326162113_baseline"]]
    assert script.main() == 1
    err = capsys.readouterr().err
    assert "gave up" in err and "20250326171002_add_daily_user_table" in err


def test_an_image_that_ships_no_migrations_is_an_error(
    script, ledger, monkeypatch, tmp_path, capsys
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setattr(script, "migrations_folder", lambda: empty)
    ledger.outcomes = [[]]
    assert script.main() == 1
    assert "no migrations" in capsys.readouterr().err
