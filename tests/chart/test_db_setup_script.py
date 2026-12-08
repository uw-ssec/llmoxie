"""db_setup.sh, the setup Job's script, run under bash with a stub `psql` that
records each call instead of reaching a server."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from .helm import CHART

SCRIPT = CHART / "files" / "db_setup.sh"
SAFE_PASSWORD = "Safe-pass_1.~"
CALL_END = "--- end of call ---"

# The Job's environment for one service with its own login.
BASE_ENV = {
    "SERVICES": "litellm",
    "DB_LITELLM_NAME": "litellm_db",
    "LOGIN_LITELLM_USERNAME": "litellm",
    "LOGIN_LITELLM_PASSWORD": SAFE_PASSWORD,
    "LOGIN_LITELLM_SECRET": "llmoxie-db-litellm",
    "CREATE_LOGINS": "true",
    "ADMIN_SECRET": "llmoxie-postgres-superuser",
    "PGHOST": "db.example",
    "PGPORT": "5432",
    "PGUSER": "postgres",
    "PGPASSWORD": "admin-password",
    "PGDATABASE": "postgres",
    "PGSSLMODE": "require",
}

# Records its arguments and stdin, then succeeds as a server that answers would.
# A query for a database's owner is answered with STUB_DB_OWNER (empty: no
# such database), and one for the server's version with STUB_SERVER_VERSION_NUM
# (default PostgreSQL 17).
STUB = f"""#!/bin/sh
input="$(cat)"
{{
    printf '%s\\n' "$*"
    printf '%s\\n' "$input"
    printf '\\n{CALL_END}\\n'
}} >>"$PSQL_CALLS"
case "$input" in
*datdba*) [ -z "${{STUB_DB_OWNER:-}}" ] || printf '%s\\n' "$STUB_DB_OWNER" ;;
*server_version_num*) printf '%s\\n' "${{STUB_SERVER_VERSION_NUM:-170004}}" ;;
esac
"""


class StubPsql:
    def __init__(self, log: Path) -> None:
        self.log = log

    @property
    def calls(self) -> list[str]:
        """Each call's arguments (first line) and stdin."""
        if not self.log.exists():
            return []
        return [c for c in self.log.read_text().split(CALL_END + "\n") if c.strip()]


@pytest.fixture
def stub_psql(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> StubPsql:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    psql = bin_dir / "psql"
    psql.write_text(STUB)
    psql.chmod(0o755)
    log = tmp_path / "psql-calls"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PSQL_CALLS", str(log))
    return StubPsql(log)


def run_setup(
    drop: tuple[str, ...] = (), **env: str
) -> subprocess.CompletedProcess[str]:
    full = {**os.environ, **BASE_ENV, **env}
    for name in drop:
        full.pop(name, None)
    return subprocess.run(
        [shutil.which("bash") or "bash", str(SCRIPT)],
        env=full,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize("password", ["p@ss", "a/b", "a:b", "100%", "sp ace"])
def test_a_password_that_breaks_a_url_stops_the_job(password, stub_psql):
    r = run_setup(
        LOGIN_LITELLM_PASSWORD=password, LOGIN_LITELLM_SECRET="llmoxie-db-litellm"
    )
    assert r.returncode == 1
    assert "llmoxie-db-litellm" in r.stderr and "A-Z a-z 0-9 . _ ~ -" in r.stderr
    assert password not in r.stdout + r.stderr
    assert not stub_psql.calls


def test_a_username_that_breaks_a_url_stops_the_job(stub_psql):
    r = run_setup(LOGIN_LITELLM_USERNAME="lite@llm")
    assert r.returncode == 1 and "llmoxie-db-litellm" in r.stderr
    assert not stub_psql.calls


def test_a_missing_login_stops_the_job(stub_psql):
    r = run_setup(drop=("LOGIN_LITELLM_PASSWORD",))
    assert r.returncode == 1 and "llmoxie-db-litellm" in r.stderr
    assert not stub_psql.calls


def test_a_shared_admin_password_that_breaks_a_url_stops_the_job(stub_psql):
    # With a shared login every service's URL carries the admin password.
    r = run_setup(CREATE_LOGINS="false", PGPASSWORD="p@ss", ADMIN_SECRET="site-pg")
    assert r.returncode == 1
    assert "site-pg" in r.stderr and "A-Z a-z 0-9 . _ ~ -" in r.stderr
    assert not stub_psql.calls


def test_shared_login_creates_no_roles(stub_psql):
    r = run_setup(
        CREATE_LOGINS="false",
        drop=(
            "LOGIN_LITELLM_USERNAME",
            "LOGIN_LITELLM_PASSWORD",
            "LOGIN_LITELLM_SECRET",
        ),
    )
    assert r.returncode == 0, r.stderr
    assert stub_psql.calls
    for call in stub_psql.calls:
        assert "CREATE ROLE" not in call and "ALTER ROLE" not in call
    assert any("CREATE DATABASE" in call for call in stub_psql.calls)


def test_each_service_gets_its_role_and_database(stub_psql):
    r = run_setup(
        SERVICES="litellm mlflow",
        DB_MLFLOW_NAME="mlflow_db",
        LOGIN_MLFLOW_USERNAME="mlflow",
        LOGIN_MLFLOW_PASSWORD="other-Safe-1",
        LOGIN_MLFLOW_SECRET="llmoxie-db-mlflow",
    )
    assert r.returncode == 0, r.stderr
    sql = "\n".join(stub_psql.calls)
    for statement in ("CREATE ROLE", "ALTER ROLE", "CREATE DATABASE", "REVOKE CONNECT"):
        assert statement in sql
    for name in ("role=litellm", "db=litellm_db", "role=mlflow", "db=mlflow_db"):
        assert name in sql


def test_no_password_reaches_psql_arguments_sql_or_the_log(stub_psql):
    r = run_setup()
    assert r.returncode == 0, r.stderr
    everything = "\n".join([*stub_psql.calls, r.stdout, r.stderr])
    assert SAFE_PASSWORD not in everything
    assert BASE_ENV["PGPASSWORD"] not in everything


def test_names_are_passed_as_psql_variables_never_spliced_into_sql(stub_psql):
    hostile = 'x"; DROP DATABASE postgres; --'
    r = run_setup(DB_LITELLM_NAME=hostile)
    assert r.returncode == 0, r.stderr
    for call in stub_psql.calls:
        _args, _, sql = call.partition("\n")
        assert "DROP DATABASE" not in sql


def test_running_twice_does_the_same(stub_psql):
    first = run_setup()
    calls = stub_psql.calls
    stub_psql.log.unlink()
    second = run_setup()
    assert first.returncode == second.returncode == 0
    assert stub_psql.calls == calls


@pytest.mark.parametrize("create_logins", ["true", "false"])
def test_connect_is_granted_and_revoked_as_the_owner(create_logins, stub_psql):
    # An admin that does not inherit the owner's privileges (NOINHERIT, or
    # createrole_self_grant = 'set') gets only a warning and changes nothing,
    # leaving the database open to PUBLIC.
    r = run_setup(CREATE_LOGINS=create_logins)
    assert r.returncode == 0, r.stderr
    sql = next(c for c in stub_psql.calls if "REVOKE CONNECT" in c)
    as_owner = sql[sql.index('SET ROLE :"role";') : sql.index("RESET ROLE;")]
    assert 'GRANT CONNECT ON DATABASE :"db" TO SESSION_USER;' in as_owner
    assert 'REVOKE CONNECT ON DATABASE :"db" FROM PUBLIC;' in as_owner
    assert sql.index("CREATE DATABASE") < sql.index('SET ROLE :"role";')


# --- A database that already exists -----------------------------------------------


CHANGES = ("CREATE ROLE", "ALTER ROLE", "GRANT", "CREATE DATABASE", "REVOKE")


def test_a_database_owned_by_another_login_stops_the_job(stub_psql):
    # Revoking CONNECT from PUBLIC on it would lock out the service's login,
    # and the pods would wait for a database they can never reach.
    r = run_setup(STUB_DB_OWNER="someone_else")
    assert r.returncode == 1
    for name in ("litellm_db", "someone_else", "litellm"):
        assert name in r.stderr, r.stderr
    assert "databases ready" not in r.stdout
    for call in stub_psql.calls:
        assert not any(change in call for change in CHANGES), call


def test_no_database_is_changed_when_any_belongs_to_another_login(stub_psql):
    r = run_setup(
        SERVICES="litellm mlflow",
        DB_MLFLOW_NAME="mlflow_db",
        LOGIN_MLFLOW_USERNAME="mlflow",
        LOGIN_MLFLOW_PASSWORD="other-Safe-1",
        LOGIN_MLFLOW_SECRET="llmoxie-db-mlflow",
        STUB_DB_OWNER="litellm",  # right for litellm_db, wrong for mlflow_db
    )
    assert r.returncode == 1
    assert "mlflow_db" in r.stderr and "mlflow" in r.stderr
    for call in stub_psql.calls:
        assert not any(change in call for change in CHANGES), call


def test_a_database_owned_by_its_login_is_set_up_as_before(stub_psql):
    # A re-run, or a database restored by recovery or a rebuilt cluster.
    r = run_setup(STUB_DB_OWNER="litellm")
    assert r.returncode == 0, r.stderr
    sql = "\n".join(stub_psql.calls)
    for statement in ("ALTER ROLE", "GRANT CONNECT", "REVOKE CONNECT"):
        assert statement in sql
    assert "databases ready" in r.stdout


def test_a_shared_login_takes_a_database_whoever_owns_it(stub_psql):
    r = run_setup(
        CREATE_LOGINS="false",
        STUB_DB_OWNER="someone_else",
        drop=(
            "LOGIN_LITELLM_USERNAME",
            "LOGIN_LITELLM_PASSWORD",
            "LOGIN_LITELLM_SECRET",
        ),
    )
    assert r.returncode == 0, r.stderr


# --- The server's version ---------------------------------------------------------


def test_a_server_older_than_16_stops_the_job_before_any_change(stub_psql):
    r = run_setup(STUB_SERVER_VERSION_NUM="150012")
    assert r.returncode == 1
    assert "PostgreSQL 15" in r.stderr and "16" in r.stderr, r.stderr
    for call in stub_psql.calls:
        assert not any(change in call for change in CHANGES), call


@pytest.mark.parametrize("version", ["160000", "170004", "180001"])
def test_16_and_newer_are_set_up(version, stub_psql):
    r = run_setup(STUB_SERVER_VERSION_NUM=version)
    assert r.returncode == 0, r.stderr
    assert "databases ready" in r.stdout
