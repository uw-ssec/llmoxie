"""Tests for the backup and restore scripts in the backup image.

Both are loaded by path with ``fsspec`` stubbed, so neither ``adlfs`` nor
``s3fs`` is needed here. ``PG_ROOT`` is pointed at a temporary tree that holds
the clients the image ships, majors 16 and 17.
"""

import importlib.util
import io
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
PASSWORD = "s3cr3t-Pa55word"
DB_URL = f"postgresql://admin:{PASSWORD}@db.example.org:5432/litellm_db?sslmode=require"
AZURE_CONN = "DefaultEndpointsProtocol=https;AccountName=acct;AccountKey=a2V5;"


FSSPEC = types.ModuleType("fsspec")
FSSPEC.core = types.SimpleNamespace(url_to_fs=None)
FSSPEC.open = None


def _load(name: str, extra: dict | None = None) -> types.ModuleType:
    with mock.patch.dict(sys.modules, {"fsspec": FSSPEC, **(extra or {})}):
        spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


mod = _load("backup_postgres")
restore_mod = _load("restore_postgres", {"backup_postgres": mod})


class FakeFS:
    """Records what the scripts open, create and read through fsspec."""

    def __init__(self) -> None:
        self.opened: list[tuple[str, str]] = []
        self.created: list[str] = []
        self.buckets: set[str] = set()
        self.files: dict[str, bytes] = {}

    @staticmethod
    def _path(url: str) -> str:
        return url.split("://", 1)[1]

    # fsspec.core.url_to_fs
    def url_to_fs(self, url: str, **opts):
        return self, self._path(url).rstrip("/")

    # fsspec.open
    def open(self, url: str, mode: str, **opts):
        self.opened.append((url, mode))
        path = self._path(url)
        if "r" in mode:
            if path not in self.files:
                raise FileNotFoundError(url)
            return io.BytesIO(self.files[path])
        fs = self

        class Writer(io.BytesIO):
            def close(self) -> None:
                fs.files[path] = self.getvalue()
                super().close()

        return Writer()

    # filesystem methods
    def exists(self, path: str) -> bool:
        return path in self.buckets

    def mkdir(self, path: str, **kw) -> None:
        self.created.append(path)
        self.buckets.add(path)

    def ls(self, prefix: str, detail: bool = False) -> list[str]:
        return sorted(p for p in self.files if p.startswith(prefix))

    def rm(self, path: str) -> None:
        del self.files[path]


class FakePopen:
    """pg_dump: records its argv and environment and writes a small dump."""

    calls: list["FakePopen"] = []

    def __init__(self, argv, stdout=None, stderr=None, env=None):
        self.argv = argv
        self.env = env
        self.stdout = io.BytesIO(b"PGDMP fake dump")
        self.stderr = io.BytesIO(b"")
        self.returncode = 0
        FakePopen.calls.append(self)

    def wait(self) -> int:
        return self.returncode


@pytest.fixture(autouse=True)
def pg_root(tmp_path, monkeypatch) -> Path:
    """A /usr/lib/postgresql with the image's clients, 16 and 17."""
    root = tmp_path / "postgresql"
    for major in (16, 17):
        bindir = root / str(major) / "bin"
        bindir.mkdir(parents=True)
        for tool in ("pg_dump", "pg_restore", "psql"):
            (bindir / tool).touch()
    monkeypatch.setattr(mod, "PG_ROOT", str(root))
    return root


@pytest.fixture
def fake_fs(monkeypatch) -> FakeFS:
    fs = FakeFS()
    monkeypatch.setattr(mod.fsspec, "open", fs.open)
    monkeypatch.setattr(mod.fsspec.core, "url_to_fs", fs.url_to_fs)
    return fs


@pytest.fixture
def job_env(monkeypatch) -> None:
    """The environment the Container Apps job and the chart's CronJob set."""
    monkeypatch.setenv("DATABASE_URL", DB_URL)
    monkeypatch.setenv("BACKUP_DESTINATION", "s3://backups/llmoxie/")
    monkeypatch.setenv("BACKUP_KEEP_LAST_N", "7")
    monkeypatch.delenv("AWS_ENDPOINT_URL", raising=False)


@pytest.fixture
def popen(monkeypatch) -> list[FakePopen]:
    FakePopen.calls = []
    monkeypatch.setattr(mod.subprocess, "Popen", FakePopen)
    return FakePopen.calls


# --- Storage options ----------------------------------------------------------------


def test_azure_options_are_unchanged(monkeypatch):
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", AZURE_CONN)
    for destination in ("az://pg-backups/llmaven/", "abfs://pg-backups/"):
        assert mod._storage_options(destination) == {"connection_string": AZURE_CONN}


def test_s3_options_carry_the_endpoint(monkeypatch):
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://offsite.llmoxie.internal:30900")
    assert mod._storage_options("s3://backups/") == {
        "client_kwargs": {"endpoint_url": "http://offsite.llmoxie.internal:30900"}
    }
    monkeypatch.delenv("AWS_ENDPOINT_URL")
    assert mod._storage_options("s3://backups/") == {}


def test_unknown_scheme_is_refused():
    with pytest.raises(ValueError) as err:
        mod._storage_options("gs://backups/")
    for scheme in ("az://", "abfs://", "s3://"):
        assert scheme in str(err.value)


# --- Client version -----------------------------------------------------------------


def test_an_unsupported_server_stops_before_any_write(monkeypatch, fake_fs, job_env):
    monkeypatch.setattr(mod, "server_major", lambda url: 18)
    with pytest.raises(
        RuntimeError,
        match="PostgreSQL 18 is not supported by this image; supported: 16, 17",
    ):
        mod.backup()
    assert not fake_fs.opened
    assert not fake_fs.created


def test_the_job_exits_non_zero_naming_the_supported_majors(
    monkeypatch, capsys, fake_fs, job_env
):
    monkeypatch.setattr(mod, "server_major", lambda url: 15)
    monkeypatch.setattr(sys, "argv", ["backup_postgres.py"])
    with pytest.raises(SystemExit) as exit_:
        mod.main()
    assert exit_.value.code == 1
    assert "supported: 16, 17" in capsys.readouterr().err
    assert not fake_fs.opened


@pytest.mark.parametrize("major", [16, 17])
def test_the_client_matches_the_server(
    monkeypatch, capsys, fake_fs, job_env, popen, major
):
    monkeypatch.setattr(mod, "server_major", lambda url: major)
    fake_fs.buckets.add("backups")
    mod.backup()
    (call,) = popen
    assert call.argv[0] == f"{mod.PG_ROOT}/{major}/bin/pg_dump"
    # The job's log names the client, so a cluster test can check it.
    assert f"{mod.PG_ROOT}/{major}/bin/pg_dump" in capsys.readouterr().out


def test_the_image_root_is_debians():
    module = _load("backup_postgres")
    assert module.PG_ROOT == "/usr/lib/postgresql"
    assert module.SUPPORTED_MAJORS == (16, 17)


def test_pg_bin_falls_back_to_path_without_the_image_root(monkeypatch, tmp_path):
    monkeypatch.setattr(mod, "PG_ROOT", str(tmp_path / "absent"))
    assert mod.pg_bin("pg_dump", 15) == "pg_dump"


def test_server_major_reads_server_version_num(monkeypatch):
    seen = {}

    def run(argv, **kw):
        seen["argv"], seen["env"] = argv, kw["env"]
        return subprocess.CompletedProcess(argv, 0, stdout="160004\n", stderr="")

    monkeypatch.setattr(mod.subprocess, "run", run)
    assert mod.server_major(DB_URL) == 16
    assert "SHOW server_version_num" in " ".join(seen["argv"])
    assert seen["argv"][0] == f"{mod.PG_ROOT}/17/bin/psql"
    assert PASSWORD not in " ".join(seen["argv"])
    assert seen["env"]["PGPASSWORD"] == PASSWORD


def test_server_major_uses_whichever_client_is_installed(monkeypatch, pg_root):
    (pg_root / "17" / "bin" / "psql").unlink()
    seen = {}

    def run(argv, **kw):
        seen["argv"] = argv
        return subprocess.CompletedProcess(argv, 0, stdout="170012\n", stderr="")

    monkeypatch.setattr(mod.subprocess, "run", run)
    assert mod.server_major(DB_URL) == 17
    assert seen["argv"][0] == f"{mod.PG_ROOT}/16/bin/psql"


def test_the_connection_reaches_libpq_through_the_environment(
    monkeypatch, fake_fs, job_env, popen
):
    monkeypatch.setattr(mod, "server_major", lambda url: 16)
    fake_fs.buckets.add("backups")
    mod.backup()
    (call,) = popen
    assert not any("postgresql://" in arg or PASSWORD in arg for arg in call.argv)
    assert {k: call.env[k] for k in call.env if k.startswith("PG")} == {
        "PGHOST": "db.example.org",
        "PGPORT": "5432",
        "PGUSER": "admin",
        "PGPASSWORD": PASSWORD,
        "PGDATABASE": "litellm_db",
        "PGSSLMODE": "require",
    }


def test_libpq_env_decodes_and_refuses_unknown_parameters():
    env = mod._libpq_env(
        "postgresql://u%40x:p%2Fw@[::1]:6432,h2/my%20db?sslrootcert=%2Fca.crt"
    )
    assert env == {
        "PGUSER": "u@x",
        "PGPASSWORD": "p/w",
        "PGHOST": "::1,h2",
        "PGPORT": "6432,",
        "PGDATABASE": "my db",
        "PGSSLROOTCERT": "/ca.crt",
    }
    with pytest.raises(ValueError, match="'frobnicate'") as err:
        mod._libpq_env(f"postgresql://admin:{PASSWORD}@h/db?frobnicate=1")
    assert PASSWORD not in str(err.value)


# --- Destination --------------------------------------------------------------------


def test_the_destination_is_created_only_when_missing(fake_fs):
    mod.ensure_destination("s3://backups/llmoxie/", {})
    assert fake_fs.created == ["backups"]
    mod.ensure_destination("s3://backups/llmoxie/", {})
    assert fake_fs.created == ["backups"]


def test_backup_writes_the_dump_under_the_database_name(
    monkeypatch, fake_fs, job_env, popen
):
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    mod.backup()
    assert fake_fs.created == ["backups"]
    (key,) = fake_fs.files
    assert key.startswith("backups/llmoxie/litellm_db/") and key.endswith(".dump")
    assert fake_fs.files[key] == b"PGDMP fake dump"


# --- Restore ------------------------------------------------------------------------


DUMP_KEY = "litellm_db/2026-12-03T02-00-00Z.dump"
LATER_DUMP_KEY = "litellm_db/2026-12-04T02-00-00Z.dump"


@pytest.fixture
def restore_env(monkeypatch, job_env) -> None:
    monkeypatch.setenv("RESTORE_DUMP_KEY", DUMP_KEY)
    monkeypatch.delenv("RESTORE_FORCE", raising=False)


class FakeDatabase:
    """`subprocess.run` for the restore: pg_restore, and psql on the record.

    `restores` is the record table's dump keys, oldest first, or None while
    the table does not exist. pg_restore replaces it with `dumped`, the record
    the dump itself holds (None: the dump has no record table, so an existing
    one is left as it is).
    """

    def __init__(self, restores=None, dumped=None, pg_restore_exit=0) -> None:
        self.restores = restores
        self.dumped = dumped
        self.pg_restore_exit = pg_restore_exit
        self.pg_restores: list[tuple[list[str], dict, bytes]] = []
        self.psql: list[tuple[list[str], dict, str]] = []

    def __call__(self, argv, **kw):
        if argv[0].endswith("pg_restore"):
            self.pg_restores.append((argv, kw["env"], Path(argv[-1]).read_bytes()))
            if self.pg_restore_exit == 0 and self.dumped is not None:
                self.restores = list(self.dumped)
            return subprocess.CompletedProcess(argv, self.pg_restore_exit)
        assert argv[0].endswith("psql"), argv
        sql = kw.get("input") or ""
        self.psql.append((argv, kw["env"], sql))
        out = ""
        if "INSERT INTO" in sql:
            prefix = "--set=dump_key="
            (key,) = [a[len(prefix) :] for a in argv if a.startswith(prefix)]
            self.restores = (self.restores or []) + [key]
        elif "to_regclass" in sql:
            out = "t" if self.restores is not None else "f"
        elif "SELECT" in sql and self.restores:
            out = f"2026-12-04 03:00:00+00|{self.restores[-1]}"
        return subprocess.CompletedProcess(argv, 0, stdout=out + "\n", stderr="")


@pytest.fixture
def dump_in_destination(fake_fs) -> None:
    for key in (DUMP_KEY, LATER_DUMP_KEY):
        fake_fs.files[f"backups/llmoxie/{key}"] = b"PGDMP x"


def test_restore_uses_the_matching_pg_restore_and_the_safe_flags(
    monkeypatch, fake_fs, restore_env
):
    fake_fs.files["backups/llmoxie/litellm_db/2026-12-03T02-00-00Z.dump"] = b"PGDMP x"
    monkeypatch.setattr(mod, "server_major", lambda url: 16)
    db = FakeDatabase()
    monkeypatch.setattr(restore_mod.subprocess, "run", db)
    restore_mod.restore()
    ((argv, env, dump),) = db.pg_restores
    seen = {"argv": argv, "env": env, "dump": dump}
    assert seen["argv"][:-1] == [
        f"{mod.PG_ROOT}/16/bin/pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--dbname=litellm_db",
    ]
    assert seen["dump"] == b"PGDMP x"
    assert seen["env"]["PGDATABASE"] == "litellm_db"
    assert seen["env"]["PGPASSWORD"] == PASSWORD
    assert not any(PASSWORD in arg or "://" in arg for arg in seen["argv"])
    assert not Path(seen["argv"][-1]).exists()


def test_restore_without_a_dump_key_names_it(monkeypatch, fake_fs, job_env):
    monkeypatch.delenv("RESTORE_DUMP_KEY", raising=False)
    with pytest.raises(ValueError, match="RESTORE_DUMP_KEY"):
        restore_mod.restore()
    assert not fake_fs.opened


def test_restore_refuses_an_unsupported_server_before_downloading(
    monkeypatch, fake_fs, restore_env
):
    monkeypatch.setattr(mod, "server_major", lambda url: 15)
    with pytest.raises(RuntimeError, match="PostgreSQL 15 is not supported"):
        restore_mod.restore()
    assert not fake_fs.opened


def test_a_failed_pg_restore_fails_the_run(monkeypatch, fake_fs, restore_env):
    fake_fs.files["backups/llmoxie/litellm_db/2026-12-03T02-00-00Z.dump"] = b"PGDMP x"
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    db = FakeDatabase(pg_restore_exit=1)
    monkeypatch.setattr(restore_mod.subprocess, "run", db)
    with pytest.raises(RuntimeError, match="pg_restore exited 1"):
        restore_mod.restore()
    assert db.restores is None  # nothing recorded


# --- Restore record: a re-run does not restore the same dump again -------------------


@pytest.fixture
def database(monkeypatch, fake_fs, restore_env, dump_in_destination) -> FakeDatabase:
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    db = FakeDatabase()
    monkeypatch.setattr(restore_mod.subprocess, "run", db)
    return db


def test_a_first_restore_records_its_dump_key(database):
    restore_mod.restore()
    assert len(database.pg_restores) == 1
    assert database.restores == [DUMP_KEY]
    # The record is written as the restoring login, to the restored database.
    for argv, env, _ in database.psql:
        assert argv[0] == f"{mod.PG_ROOT}/17/bin/psql"
        assert env["PGDATABASE"] == "litellm_db"
        assert not any(PASSWORD in arg for arg in argv)


def test_the_same_dump_again_is_skipped(database, capsys):
    restore_mod.restore()
    restore_mod.restore()  # the Job deleted and run again
    assert len(database.pg_restores) == 1
    assert database.restores == [DUMP_KEY]
    out = capsys.readouterr().out.strip().splitlines()
    assert out[-1].startswith(f"{DUMP_KEY} was already restored into 'litellm_db'")


def test_a_different_dump_is_restored(database, monkeypatch):
    restore_mod.restore()
    monkeypatch.setenv("RESTORE_DUMP_KEY", LATER_DUMP_KEY)
    restore_mod.restore()
    assert len(database.pg_restores) == 2
    assert database.restores == [DUMP_KEY, LATER_DUMP_KEY]


def test_force_restores_the_same_dump_again(database, monkeypatch):
    restore_mod.restore()
    monkeypatch.setenv("RESTORE_FORCE", "true")
    restore_mod.restore()
    assert len(database.pg_restores) == 2
    assert database.restores == [DUMP_KEY, DUMP_KEY]


def test_the_record_survives_restoring_a_dump_that_holds_an_older_record(
    database, monkeypatch
):
    # A dump taken after an earlier restore holds the record table with that
    # restore's row; pg_restore --clean puts it back, and then this restore's
    # own row is the newest.
    database.restores = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    database.dumped = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    monkeypatch.setenv("RESTORE_DUMP_KEY", LATER_DUMP_KEY)
    restore_mod.restore()
    assert database.restores[-1] == LATER_DUMP_KEY
    restore_mod.restore()  # and a re-run of it is skipped
    assert len(database.pg_restores) == 1


def test_the_record_is_kept_in_its_own_schema(database):
    # Not in public, which Prisma and Alembic manage for the services.
    restore_mod.restore()
    (insert,) = [sql for _, _, sql in database.psql if "INSERT INTO" in sql]
    assert "INSERT INTO llmoxie.restores" in insert
    assert "CREATE SCHEMA IF NOT EXISTS llmoxie" in insert
    # The key reaches psql as a variable, never spliced into the SQL.
    assert DUMP_KEY not in insert and ":'dump_key'" in insert
