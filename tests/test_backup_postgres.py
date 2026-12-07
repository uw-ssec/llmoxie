"""Tests for the backup and restore scripts in the backup image.

Both are loaded by path with ``fsspec`` stubbed, so neither ``adlfs`` nor
``s3fs`` is needed here. ``PG_ROOT`` is pointed at a temporary tree that holds
the clients the image ships, majors 16 and 17.
"""

import importlib.util
import io
import re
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
DESTINATION = "s3://backups/llmoxie/"  # job_env's BACKUP_DESTINATION
OTHER_DESTINATION = "s3://other-backups/llmoxie/"


@pytest.fixture
def restore_env(monkeypatch, job_env) -> None:
    monkeypatch.setenv("RESTORE_DUMP_KEY", DUMP_KEY)
    monkeypatch.delenv("RESTORE_FORCE", raising=False)


class FakeProcess:
    """A `subprocess.Popen` of the load: pg_restore writing the dump as SQL to
    its stdout, or the psql session reading it on its stdin."""

    def __init__(self, argv, returncode=0, output=b"", on_wait=None) -> None:
        self.argv = argv
        self.returncode = returncode
        self.stdout = io.BytesIO(output)
        self.stdin = io.BytesIO()
        self.stdin.close = lambda: None  # keep what was written readable
        self.on_wait = on_wait

    def wait(self) -> int:
        if self.on_wait:
            self.on_wait(self)
            self.on_wait = None
        return self.returncode

    def kill(self) -> None:
        pass


class FakeDatabase:
    """The restore's processes: `subprocess.run` for pg_restore --list and the
    skip check's psql, `subprocess.Popen` for the load.

    `restores` is the record table's dump keys, oldest first, or None while
    the table does not exist, and `destinations` the destination of each row
    (None for a row written before the record held one). `older_table` is
    true while the table lacks the destination column, as one written before
    then does. A committed load replaces the database with the dump: the
    record becomes `dumped` (with `dumped_destinations` and
    `dumped_older_table`), the record the dump itself holds (None: the dump has
    no record table), and then gains the row the load's own SQL inserts.
    Nothing changes unless the session sends COMMIT and psql exits 0.
    """

    def __init__(
        self, restores=None, dumped=None, pg_restore_exit=0, psql_exit=0, toc=""
    ) -> None:
        self.restores = restores
        self.destinations = [DESTINATION] * len(restores or [])
        self.older_table = False
        self.dumped = dumped
        self.dumped_destinations = None
        self.dumped_older_table = False
        self.pg_restore_exit = pg_restore_exit
        self.psql_exit = psql_exit
        self.toc = toc
        self.kept_schemas: list[str] = []  # schemas other than public with an extension
        self.extensions: list[str] = []  # the database's extensions, quoted as needed
        self.use_lists: list[str] = []  # each --use-list pg_restore was given
        # The login's other sessions on the database at each look; 0 after.
        self.other_sessions: list[int] = []
        self.pg_restores: list[tuple[list[str], bytes]] = []
        self.loads: list[tuple[list[str], dict, str]] = []
        self.psql: list[tuple[list[str], dict, str]] = []

    # subprocess.run
    def __call__(self, argv, **kw):
        if argv[0].endswith("pg_restore"):
            assert "--list" in argv, argv
            return subprocess.CompletedProcess(argv, 0, stdout=self.toc, stderr="")
        assert argv[0].endswith("psql"), argv
        sql = kw.get("input") or ""
        self.psql.append((argv, kw["env"], sql))
        out = ""
        if "to_regclass" in sql:
            out = "t" if self.restores is not None else "f"
        elif "quote_ident(e.extname)" in sql:
            out = "\n".join(self.extensions)
        elif "pg_extension" in sql:
            out = "\n".join(self.kept_schemas)
        elif "pg_stat_activity" in sql:
            out = str(self.other_sessions.pop(0) if self.other_sessions else 0)
        elif "SELECT" in sql and self.restores:
            if self.older_table and "to_jsonb" not in sql:
                return subprocess.CompletedProcess(argv, 3, stdout="", stderr="ERROR")
            destination = "" if self.older_table else self.destinations[-1] or ""
            out = f"2026-12-04 03:00:00+00|{destination}|{self.restores[-1]}"
        return subprocess.CompletedProcess(argv, 0, stdout=out + "\n", stderr="")

    # subprocess.Popen
    def popen(self, argv, **kw):
        if argv[0].endswith("pg_restore"):
            dump = Path(argv[-1]).read_bytes()
            self.pg_restores.append((argv, dump))
            for arg in argv:
                if arg.startswith("--use-list="):
                    self.use_lists.append(Path(arg.split("=", 1)[1]).read_text())
            return FakeProcess(argv, self.pg_restore_exit, b"-- the dump, as SQL\n")
        assert argv[0].endswith("psql"), argv
        return FakeProcess(argv, self.psql_exit, on_wait=lambda p: self._load(p, kw))

    def _load(self, process: FakeProcess, kw: dict) -> None:
        sql = process.stdin.getvalue().decode()
        self.loads.append((process.argv, kw["env"], sql))
        if self.psql_exit != 0 or "\nCOMMIT;" not in sql:
            return  # rolled back: the database is as it was
        self.restores = None if self.dumped is None else list(self.dumped)
        self.destinations = list(
            self.dumped_destinations or [DESTINATION] * len(self.dumped or [])
        )
        self.older_table = self.dumped is not None and self.dumped_older_table
        if "ADD COLUMN IF NOT EXISTS destination" in sql:
            self.older_table = False
        assert not self.older_table, "INSERT names a column the table lacks"
        self.restores = (self.restores or []) + [kw["env"]["LLMOXIE_RESTORE_DUMP_KEY"]]
        self.destinations.append(kw["env"]["LLMOXIE_RESTORE_DESTINATION"])


@pytest.fixture
def dump_in_destination(fake_fs) -> None:
    for key in (DUMP_KEY, LATER_DUMP_KEY):
        fake_fs.files[f"backups/llmoxie/{key}"] = b"PGDMP x"
        fake_fs.files[f"other-backups/llmoxie/{key}"] = b"PGDMP y"


def use(monkeypatch, db: FakeDatabase) -> FakeDatabase:
    monkeypatch.setattr(restore_mod.subprocess, "run", db)
    monkeypatch.setattr(restore_mod.subprocess, "Popen", db.popen)
    return db


def test_restore_uses_the_matching_pg_restore_and_the_safe_flags(
    monkeypatch, fake_fs, restore_env
):
    fake_fs.files["backups/llmoxie/litellm_db/2026-12-03T02-00-00Z.dump"] = b"PGDMP x"
    monkeypatch.setattr(mod, "server_major", lambda url: 16)
    db = use(monkeypatch, FakeDatabase())
    restore_mod.restore()
    ((argv, dump),) = db.pg_restores
    # pg_restore only turns the dump into SQL; it connects to nothing.
    assert argv[:-1] == [
        f"{mod.PG_ROOT}/16/bin/pg_restore",
        "--no-owner",
        "--no-privileges",
        "--file=-",
    ]
    assert dump == b"PGDMP x"
    # One psql session, logged in through the environment, loads it.
    ((load_argv, env, _),) = db.loads
    assert load_argv[0] == f"{mod.PG_ROOT}/16/bin/psql"
    assert "--set=ON_ERROR_STOP=1" in load_argv
    assert env["PGDATABASE"] == "litellm_db"
    assert env["PGPASSWORD"] == PASSWORD
    for args in (argv, load_argv):
        assert not any(PASSWORD in arg or "://" in arg for arg in args)
    assert not Path(argv[-1]).exists()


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


@pytest.mark.parametrize(
    "dump_key",
    [
        "mlflow_db/2026-12-03T02-00-00Z.dump",  # another database's dump
        "litellm_db_old/2026-12-03T02-00-00Z.dump",  # a name that only starts the same
        "2026-12-03T02-00-00Z.dump",  # no database at all
    ],
)
def test_a_dump_of_another_database_is_refused_before_anything(
    monkeypatch, fake_fs, restore_env, dump_key
):
    # Since a restore replaces the whole database, a mistyped key would empty
    # the service. Refused before the server is reached or the dump read.
    monkeypatch.setenv("RESTORE_DUMP_KEY", dump_key)
    reached = []
    monkeypatch.setattr(mod, "server_major", lambda url: reached.append(url) or 17)
    db = use(monkeypatch, FakeDatabase())
    with pytest.raises(ValueError) as refused:
        restore_mod.restore()
    message = str(refused.value)
    assert dump_key in message and "'litellm_db'" in message
    assert not reached and not fake_fs.opened
    assert not db.psql and not db.loads and not db.pg_restores


@pytest.mark.parametrize(
    "dump_key", [DUMP_KEY, f"/{DUMP_KEY}", "litellm_db/nested/2026-12-03.dump"]
)
def test_a_dump_of_the_database_it_restores_into_passes_the_check(
    monkeypatch, fake_fs, restore_env, dump_key
):
    # The pg_dump drill's key has this shape: <database>/<UTC timestamp>.dump.
    fake_fs.files[f"backups/llmoxie/{dump_key.lstrip('/')}"] = b"PGDMP x"
    monkeypatch.setenv("RESTORE_DUMP_KEY", dump_key)
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    db = use(monkeypatch, FakeDatabase())
    restore_mod.restore()
    assert db.restores == [dump_key.lstrip("/")]


ENCODED_DB_URL = f"postgresql://admin:{PASSWORD}@db.example.org:5432/my%20db"


def test_a_dump_of_a_percent_encoded_name_is_found_where_the_backup_wrote_it(
    monkeypatch, fake_fs, restore_env, popen
):
    # The backup writes under the URL's path as it is, still encoded.
    monkeypatch.setenv("DATABASE_URL", ENCODED_DB_URL)
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    monkeypatch.setattr(mod, "ensure_destination", lambda *a: None)
    mod.backup()
    (key,) = fake_fs.files
    dump_key = key.removeprefix("backups/llmoxie/")
    assert dump_key.startswith("my%20db/")
    # The restore accepts that key, and connects to the decoded name.
    monkeypatch.setenv("RESTORE_DUMP_KEY", dump_key)
    db = use(monkeypatch, FakeDatabase())
    restore_mod.restore()
    assert db.restores == [dump_key]
    ((_, env, _),) = db.loads
    assert env["PGDATABASE"] == "my db"


def test_a_decoded_name_is_not_the_prefix_of_a_percent_encoded_one(
    monkeypatch, fake_fs, restore_env
):
    monkeypatch.setenv("DATABASE_URL", ENCODED_DB_URL)
    monkeypatch.setenv("RESTORE_DUMP_KEY", "my db/2026-12-03T02-00-00Z.dump")
    db = use(monkeypatch, FakeDatabase())
    with pytest.raises(ValueError) as refused:
        restore_mod.restore()
    assert "'my%20db/'" in str(refused.value)
    assert not fake_fs.opened and not db.psql and not db.loads


def test_a_failed_pg_restore_fails_the_run(monkeypatch, fake_fs, restore_env):
    fake_fs.files["backups/llmoxie/litellm_db/2026-12-03T02-00-00Z.dump"] = b"PGDMP x"
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    db = use(monkeypatch, FakeDatabase(pg_restore_exit=1))
    with pytest.raises(RuntimeError, match="pg_restore exited 1"):
        restore_mod.restore()
    assert db.restores is None  # nothing recorded
    # The session never got its COMMIT, so the server rolls it all back.
    ((_, _, sql),) = db.loads
    assert "COMMIT" not in sql


# --- The load: clear, load and record in one transaction ----------------------------


@pytest.fixture
def database(monkeypatch, fake_fs, restore_env, dump_in_destination) -> FakeDatabase:
    monkeypatch.setattr(mod, "server_major", lambda url: 17)
    return use(monkeypatch, FakeDatabase())


def test_the_load_clears_loads_and_records_in_one_transaction(database):
    restore_mod.restore()
    ((_, _, sql),) = database.loads
    # One BEGIN and one COMMIT, around everything the session does.
    assert sql.count("BEGIN;") == 1 and sql.count("COMMIT;") == 1
    begin = sql.index("BEGIN;")
    clear = sql.index("DROP SCHEMA %I CASCADE")
    dump = sql.index("-- the dump, as SQL")
    insert = sql.index("INSERT INTO llmoxie.restores")
    commit = sql.index("COMMIT;")
    assert begin < clear < dump < insert < commit
    assert sql.rstrip().endswith("COMMIT;")


def test_the_server_notices_a_lost_restore_within_minutes(database):
    # A pod lost with its node leaves the transaction open, and its locks
    # held, until the server finds the client gone: two hours by default.
    restore_mod.restore()
    ((_, _, sql),) = database.loads
    settings = dict(
        re.findall(r"^SET (tcp_keepalives_\w+) = (\d+);$", sql, re.MULTILINE)
    )
    assert set(settings) == {
        "tcp_keepalives_idle",
        "tcp_keepalives_interval",
        "tcp_keepalives_count",
    }
    noticed = int(settings["tcp_keepalives_idle"]) + int(
        settings["tcp_keepalives_interval"]
    ) * int(settings["tcp_keepalives_count"])
    assert 60 <= noticed <= 180, noticed
    # For the whole session, set before the transaction begins: not SET LOCAL.
    begin = sql.index("BEGIN;")
    for name in settings:
        assert sql.index(f"SET {name} =") < begin
    assert "SET LOCAL tcp_" not in sql
    # Nothing else about waiting changes: the restore still waits for a dump
    # in flight to finish.
    for timeout in ("lock_timeout", "statement_timeout", "idle_in_transaction"):
        assert timeout not in sql


def test_the_clearing_keeps_what_the_setup_job_made(database):
    restore_mod.restore()
    ((_, _, sql),) = database.loads
    clear = sql[: sql.index("-- the dump, as SQL")]
    # DROP OWNED would revoke the database's CONNECT grants; the database,
    # its logins and the extensions a login cannot create again stay.
    for kept in ("DROP OWNED", "DROP DATABASE", "DROP ROLE", "DROP EXTENSION"):
        assert kept not in clear
    # Objects an extension owns, and PostgreSQL's own schemas, are spared.
    assert "deptype IN ('e', 'i')" in clear
    assert "pg_extension" in clear
    assert "information_schema" in clear


def test_a_failed_load_leaves_the_database_as_it_was(monkeypatch, database):
    database.restores = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    database.destinations = [DESTINATION]
    database.psql_exit = 3  # ON_ERROR_STOP: psql stopped on an error
    with pytest.raises(RuntimeError, match="psql exited 3"):
        restore_mod.restore()
    assert database.restores == ["litellm_db/2026-11-01T02-00-00Z.dump"]
    # A retry from the start restores it: nothing recorded it.
    database.psql_exit = 0
    restore_mod.restore()
    assert database.restores == [DUMP_KEY]


def test_a_dump_with_large_objects_is_refused_before_the_database_is_touched(
    database,
):
    # pg_restore writes large objects in a transaction of their own, which
    # would commit the load part-way.
    database.toc = (
        ";\n; Archive created at 2026-12-03 02:00:00 UTC\n"
        "3361; 2613 16385 BLOB - 16385 litellm\n"
    )
    with pytest.raises(RuntimeError, match="large objects"):
        restore_mod.restore()
    assert not database.loads and not database.pg_restores


EXTENSION_TOC = (
    ";\n; Archive created at 2026-12-03 02:00:00 UTC\n"
    "8; 2615 16424 SCHEMA - app litellm\n"
    "7; 2615 16386 SCHEMA - extensions litellm\n"
    "2; 3079 16387 EXTENSION - pgcrypto \n"
    "218; 1259 16425 TABLE app items litellm\n"
)


def test_a_schema_the_clearing_keeps_is_not_created_again(database):
    # The clearing keeps a schema an extension is in, so the dump's CREATE
    # SCHEMA for it would fail and roll the whole load back.
    database.toc = EXTENSION_TOC
    database.kept_schemas = ["extensions"]
    restore_mod.restore()
    (listed,) = database.use_lists
    assert listed == EXTENSION_TOC.replace(
        "7; 2615 16386 SCHEMA - extensions litellm\n", ""
    )
    assert database.restores == [DUMP_KEY]


def test_every_entry_is_restored_when_no_kept_schema_is_in_the_dump(database):
    database.toc = EXTENSION_TOC
    database.kept_schemas = ["other_extensions"]
    restore_mod.restore()
    ((argv, _),) = database.pg_restores
    assert not database.use_lists
    assert not any(arg.startswith("--use-list") for arg in argv)


COMMENTED_TOC = (
    ";\n; Archive created at 2026-12-03 02:00:00 UTC\n"
    "2; 3079 16387 EXTENSION - pgcrypto \n"
    "3481; 0 0 COMMENT - EXTENSION pgcrypto \n"
    "3; 3079 16388 EXTENSION - uuid-ossp \n"
    '3482; 0 0 COMMENT - EXTENSION "uuid-ossp" \n'
    "8; 2615 16424 SCHEMA - pgcrypto litellm\n"
    "3483; 0 0 COMMENT - SCHEMA pgcrypto litellm\n"
    "218; 1259 16425 TABLE public items litellm\n"
    "3484; 0 0 COMMENT public TABLE items litellm\n"
)


def test_the_comment_of_an_extension_already_there_is_left_out(database):
    # An extension the clearing keeps is an administrator's: commenting on it
    # again fails ("must be owner of extension") and rolls the load back.
    database.toc = COMMENTED_TOC
    database.extensions = ["plpgsql", "pgcrypto"]
    restore_mod.restore()
    (listed,) = database.use_lists
    # Only that comment goes: the extension's own entry, the other extension's
    # comment, and the comments on a schema of the same name and a table stay.
    assert listed == COMMENTED_TOC.replace(
        "3481; 0 0 COMMENT - EXTENSION pgcrypto \n", ""
    )
    assert database.restores == [DUMP_KEY]


def test_the_comment_of_an_extension_needing_quotes_is_left_out(database):
    # The server quotes the name as pg_dump writes it in the comment's entry.
    database.toc = COMMENTED_TOC
    database.extensions = ['"uuid-ossp"']
    restore_mod.restore()
    (listed,) = database.use_lists
    assert listed == COMMENTED_TOC.replace(
        '3482; 0 0 COMMENT - EXTENSION "uuid-ossp" \n', ""
    )


def test_the_comment_of_an_extension_the_load_creates_is_kept(database):
    database.toc = COMMENTED_TOC
    database.extensions = ["plpgsql", "citext"]
    restore_mod.restore()
    ((argv, _),) = database.pg_restores
    assert not database.use_lists
    assert not any(arg.startswith("--use-list") for arg in argv)


# --- Waiting for the service's sessions to close ------------------------------------


@pytest.fixture
def clock(monkeypatch, database) -> list[float]:
    """A fake clock that only sleeps move; each sleep checks nothing is loaded."""
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        assert not database.loads, "slept after the load began"
        slept.append(seconds)

    monkeypatch.setattr(
        restore_mod,
        "time",
        types.SimpleNamespace(monotonic=lambda: sum(slept), sleep=sleep),
    )
    return slept


def session_looks(database) -> int:
    return sum("pg_stat_activity" in sql for _, _, sql in database.psql)


def test_with_no_other_session_the_restore_looks_once_and_goes_on(
    database, clock, capsys
):
    restore_mod.restore()
    assert session_looks(database) == 1
    assert not clock
    assert "Waiting" not in capsys.readouterr().out
    assert database.restores == [DUMP_KEY]


def test_the_restore_waits_for_the_logins_other_sessions_to_close(
    database, clock, capsys
):
    # The service's pods are still stopping: their sessions close one by one.
    database.other_sessions = [2, 1, 0]
    restore_mod.restore()
    assert session_looks(database) == 3 and len(clock) == 2
    out = capsys.readouterr()
    assert "2 other session(s)" in out.out
    assert "WARNING" not in out.err
    assert database.restores == [DUMP_KEY]
    # The look counts this login's sessions on this database, apart from its own.
    sql = next(sql for _, _, sql in database.psql if "pg_stat_activity" in sql)
    for term in ("datname = current_database()", "session_user", "pg_backend_pid()"):
        assert term in sql


def test_sessions_that_stay_past_the_wait_are_warned_of_and_the_restore_goes_on(
    database, clock, capsys
):
    # A connection pooler or a pg_dump under the same login must not make a
    # restore impossible.
    database.other_sessions = [1] * 1000
    restore_mod.restore()
    # Longer than a pod's termination grace period (60 s), and bounded.
    assert 60 < sum(clock) <= restore_mod.SESSION_WAIT_SECONDS + max(clock)
    out = capsys.readouterr()
    assert "WARNING" in out.err and "1 other session(s)" in out.err
    assert database.restores == [DUMP_KEY]
    for text in (out.out, out.err):
        assert PASSWORD not in text and "://" not in text.replace("s3://", "")


def test_the_record_reaches_psql_through_the_environment(database):
    restore_mod.restore()
    ((argv, env, sql),) = database.loads
    assert env["LLMOXIE_RESTORE_DUMP_KEY"] == DUMP_KEY
    assert env["LLMOXIE_RESTORE_DESTINATION"] == DESTINATION
    # Read only after the dump's SQL, which cannot refer to them.
    assert sql.index("\\getenv dump_key LLMOXIE_RESTORE_DUMP_KEY") > sql.index(
        "-- the dump, as SQL"
    )
    assert DUMP_KEY not in sql and DESTINATION not in sql
    assert not any(DUMP_KEY in arg for arg in argv)


# --- Restore record: a re-run does not restore the same dump again -------------------


def test_a_first_restore_records_its_dump_key(database):
    restore_mod.restore()
    assert len(database.pg_restores) == 1
    assert database.restores == [DUMP_KEY]
    # The record is written as the restoring login, to the restored database.
    for argv, env, _ in [*database.psql, *database.loads]:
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
    # The dump holds no record, so its row is the only one.
    assert database.restores == [LATER_DUMP_KEY]


def test_force_restores_the_same_dump_again(database, monkeypatch):
    restore_mod.restore()
    monkeypatch.setenv("RESTORE_FORCE", "true")
    restore_mod.restore()
    assert len(database.pg_restores) == 2
    assert database.restores == [DUMP_KEY]


def test_the_record_survives_restoring_a_dump_that_holds_an_older_record(
    database, monkeypatch
):
    # A dump taken after an earlier restore holds the record table with that
    # restore's row; the load puts it back, and then this restore's own row is
    # the newest.
    database.restores = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    database.destinations = [DESTINATION]
    database.dumped = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    monkeypatch.setenv("RESTORE_DUMP_KEY", LATER_DUMP_KEY)
    restore_mod.restore()
    assert database.restores[-1] == LATER_DUMP_KEY
    restore_mod.restore()  # and a re-run of it is skipped
    assert len(database.pg_restores) == 1


def test_a_dump_without_the_record_leaves_only_this_restore(database):
    # The database equals the dump, plus this restore's row: rows the
    # database held before, and the dump did not, are gone with it.
    database.restores = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    database.destinations = [DESTINATION]
    restore_mod.restore()
    assert database.restores == [DUMP_KEY]
    assert database.destinations == [DESTINATION]
    restore_mod.restore()  # and a re-run of it is skipped
    assert len(database.pg_restores) == 1


def test_the_record_is_kept_in_its_own_schema(database):
    # Not in public, which Prisma and Alembic manage for the services.
    restore_mod.restore()
    (insert,) = [sql for _, _, sql in database.loads if "INSERT INTO" in sql]
    assert "INSERT INTO llmoxie.restores" in insert
    assert "CREATE SCHEMA IF NOT EXISTS llmoxie" in insert
    # The key reaches psql as a variable, never spliced into the SQL.
    assert DUMP_KEY not in insert and ":'dump_key'" in insert


def test_the_record_holds_the_destination_with_the_key(database):
    restore_mod.restore()
    assert database.destinations == [DESTINATION]
    # Both reach psql as variables, never spliced into the SQL.
    (insert,) = [sql for _, _, sql in database.loads if "INSERT INTO" in sql]
    assert DESTINATION not in insert and ":'destination'" in insert


def test_the_same_key_at_another_destination_is_restored(database, monkeypatch):
    restore_mod.restore()
    assert database.destinations == [DESTINATION]
    monkeypatch.setenv("BACKUP_DESTINATION", OTHER_DESTINATION)
    restore_mod.restore()
    assert [dump for _, dump in database.pg_restores] == [b"PGDMP x", b"PGDMP y"]
    assert database.destinations == [OTHER_DESTINATION]
    restore_mod.restore()  # and a re-run of that one is skipped
    assert len(database.pg_restores) == 2


def test_an_older_record_without_a_destination_does_not_skip(database):
    # A record written before it held a destination: its table lacks the
    # column, and its newest row has this key.
    database.restores = [DUMP_KEY]
    database.destinations = [None]
    database.older_table = True
    restore_mod.restore()
    assert len(database.pg_restores) == 1
    # The dump holds no record, so the cleared database holds only this
    # restore's row, which names its destination.
    assert not database.older_table
    assert database.destinations == [DESTINATION]
    restore_mod.restore()
    assert len(database.pg_restores) == 1


def test_a_row_without_a_destination_does_not_skip(database):
    # The column exists, but the newest row was written without one.
    database.restores = [DUMP_KEY]
    database.destinations = [None]
    restore_mod.restore()
    assert len(database.pg_restores) == 1


def test_a_dump_holding_the_older_record_table_is_brought_forward(
    database, monkeypatch
):
    database.dumped = ["litellm_db/2026-11-01T02-00-00Z.dump"]
    database.dumped_destinations = [None]
    database.dumped_older_table = True
    restore_mod.restore()
    assert not database.older_table
    assert database.restores[-1] == DUMP_KEY
    assert database.destinations[-1] == DESTINATION


def test_the_same_bucket_on_another_s3_server_is_restored(database, monkeypatch):
    # A bucket name says nothing about the server it is on: the record keeps
    # the endpoint too, with no user info, query or credential.
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://s3.one.example")
    restore_mod.restore()
    assert database.destinations == [f"{DESTINATION} at https://s3.one.example"]
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://user:pw@s3.two.example:9000/?x=1")
    restore_mod.restore()
    assert len(database.pg_restores) == 2
    assert database.destinations == [f"{DESTINATION} at https://s3.two.example:9000"]


AZURE_ACCOUNT_KEY = "c2VjcmV0LWFjY291bnQta2V5"


def azure_connection(account: str, **extra: str) -> str:
    fields = {
        "DefaultEndpointsProtocol": "https",
        "AccountName": account,
        "AccountKey": AZURE_ACCOUNT_KEY,
        **extra,
    }
    return ";".join(f"{k}={v}" for k, v in fields.items())


def test_the_same_container_in_another_azure_account_is_restored(
    database, fake_fs, monkeypatch
):
    monkeypatch.setenv("BACKUP_DESTINATION", "az://backups/llmoxie/")
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", azure_connection("one"))
    restore_mod.restore()
    first = database.destinations
    assert first == ["az://backups/llmoxie/ at https://one.blob.core.windows.net"]
    monkeypatch.setenv(
        "AZURE_STORAGE_CONNECTION_STRING",
        azure_connection(
            "devstoreaccount1",
            BlobEndpoint="http://offsite.example:10000/devstoreaccount1",
        ),
    )
    restore_mod.restore()
    assert len(database.pg_restores) == 2
    assert database.destinations == [
        "az://backups/llmoxie/ at http://offsite.example:10000/devstoreaccount1",
    ]
    assert not any(AZURE_ACCOUNT_KEY in d for d in first + database.destinations)
    sessions = [*database.psql, *database.loads]
    assert not any(AZURE_ACCOUNT_KEY in arg for argv, _, _ in sessions for arg in argv)
