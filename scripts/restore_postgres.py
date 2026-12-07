"""Restore a PostgreSQL database from a dump written by backup_postgres.py.

Environment:
  DATABASE_URL        the database to restore into; its name must be in the URL
  BACKUP_DESTINATION  where the dumps live, as backup_postgres.py reads it
  RESTORE_DUMP_KEY    the dump, relative to BACKUP_DESTINATION, such as
                      litellm_db/2026-12-03T02-00-00Z.dump; it must lie under
                      the name of the database it is restored into
  RESTORE_FORCE       "true" restores the dump even when it was the last one
                      restored into this database
  plus the storage credentials backup_postgres.py reads for the destination.

Each restore is recorded in the restored database, in the table
llmoxie.restores (its own schema, apart from what Prisma and Alembic manage
in public), with the destination, the dump key and the time. The destination
is BACKUP_DESTINATION, a bucket or container URL such as s3://pg-backups/,
and the store it is on: the S3 endpoint, or the Azure Blob endpoint the
connection string names, as a bare URL (no user info, query, key or SAS).
A run whose destination and dump key are those of the most recent restore
recorded there prints so and exits 0 without touching the database, so a
re-run of a finished Job (deleted by a person, a cleanup policy or a GitOps
controller) does not wipe what was written since. A dump
taken after an earlier restore carries that record with it; this restore's
row is added after the dump is loaded, so it is the newest. A row written
before the record held a destination never matches, so that restore runs;
recording it adds the column to an older table that came back with the dump.

The dump is downloaded in full to a temporary file (under TMPDIR, else /tmp),
and its table of contents read, before the database is touched. A dump that
holds large objects is refused there: pg_restore writes them in transactions
of their own. The restore then waits up to SESSION_WAIT_SECONDS for the other
sessions of its login on the database (the service's pods still stopping) to
close; any still open then are warned of and left. The pg_restore whose major
version equals the server's then
writes the dump as SQL (--no-owner --no-privileges), and one psql session,
logged in as DATABASE_URL's login, runs in one transaction: it removes every
schema, table, sequence, view, type and function in the database apart from
PostgreSQL's own and what an extension owns (public itself stays, emptied, as
does a schema an extension is in, whose creation the load leaves out of the
dump; the extensions stay too, an administrator's as well, and the load leaves
out the dump's comment on each, which only the extension's owner may set),
loads the dump, records the restore and
commits. So the database then holds what the dump holds and nothing else, and
a restore that fails part-way, or whose pod is killed, leaves it as it was.
An extension the dump has and the database lacks, the load creates, and a
login that is not a superuser can create only a trusted one.
The session first asks the server to notice a lost client within two
minutes, so a pod lost with its node does not keep the locks for hours.
The database, its owner and grants, and the logins are not touched.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit, urlunsplit

import fsspec

import backup_postgres

RECORD = "llmoxie.restores"
# Run by psql first in the load's session: everything a dump could hold goes,
# in the transaction the load commits. Each statement is written before any
# runs, so CASCADE dropping an object first only makes a later IF EXISTS skip.
# Serial sequences go with their tables, so sequences come last.
# First, for the whole session: if the pod is lost with its node, the server
# finds the client gone within two minutes (60 s idle, then 6 probes 10 s
# apart) and rolls back, rather than holding the locks for TCP's two hours.
# Nothing here limits how long the restore waits for another session's locks.
_CLEAR_SQL = r"""
SET tcp_keepalives_idle = 60;
SET tcp_keepalives_interval = 10;
SET tcp_keepalives_count = 6;
BEGIN;
SET LOCAL search_path = '';
SET LOCAL client_min_messages = warning;
DO $clear$
DECLARE
    statements text[];
    statement text;
BEGIN
    WITH own AS (
        -- Every schema but PostgreSQL's own.
        SELECT n.oid, n.nspname FROM pg_catalog.pg_namespace n
        WHERE n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema'
    ), kept AS (
        -- public, emptied but kept, and any schema an extension is in.
        SELECT o.oid, o.nspname FROM own o
        WHERE o.nspname = 'public'
            OR EXISTS (SELECT FROM pg_catalog.pg_extension e WHERE e.extnamespace = o.oid)
    ), member AS (
        -- What an extension owns ('e'), and what goes with another object it
        -- is part of ('i': a range type's constructors, an identity sequence;
        -- a partitioned table's 'i' on its own key columns does not count).
        SELECT d.classid, d.objid FROM pg_catalog.pg_depend d
        WHERE d.deptype IN ('e', 'i')
            AND (d.refclassid, d.refobjid) <> (d.classid, d.objid)
    ), drops (rank, sql) AS (
        SELECT 1, format('DROP SCHEMA %I CASCADE', o.nspname)
        FROM own o WHERE o.oid NOT IN (SELECT oid FROM kept)
        UNION ALL
        SELECT CASE c.relkind WHEN 'S' THEN 3 ELSE 2 END,
            format('DROP %s IF EXISTS %I.%I CASCADE',
                CASE c.relkind WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW'
                    WHEN 'S' THEN 'SEQUENCE' WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END,
                k.nspname, c.relname)
        FROM pg_catalog.pg_class c JOIN kept k ON k.oid = c.relnamespace
        WHERE c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f')
            AND (c.tableoid, c.oid) NOT IN (SELECT classid, objid FROM member)
        UNION ALL
        SELECT 4, format('DROP %s IF EXISTS %s CASCADE',
                CASE p.prokind WHEN 'a' THEN 'AGGREGATE' WHEN 'p' THEN 'PROCEDURE'
                    ELSE 'FUNCTION' END,
                p.oid::pg_catalog.regprocedure)
        FROM pg_catalog.pg_proc p JOIN kept k ON k.oid = p.pronamespace
        WHERE (p.tableoid, p.oid) NOT IN (SELECT classid, objid FROM member)
        UNION ALL
        SELECT 5, format('DROP %s IF EXISTS %I.%I CASCADE',
                CASE t.typtype WHEN 'd' THEN 'DOMAIN' ELSE 'TYPE' END, k.nspname, t.typname)
        FROM pg_catalog.pg_type t JOIN kept k ON k.oid = t.typnamespace
        WHERE (t.typtype IN ('e', 'r', 'd')
                OR (t.typtype = 'c' AND EXISTS (SELECT FROM pg_catalog.pg_class c
                    WHERE c.oid = t.typrelid AND c.relkind = 'c')))
            AND (t.tableoid, t.oid) NOT IN (SELECT classid, objid FROM member)
    )
    SELECT array_agg(sql ORDER BY rank) INTO statements FROM drops;
    FOREACH statement IN ARRAY coalesce(statements, '{}') LOOP
        EXECUTE statement;
    END LOOP;
END
$clear$;
"""

# Run by psql last, only once the whole dump has reached it. The values are
# read from the environment here, after the dump's SQL, which cannot use them.
_RECORD_SQL = """\
\\getenv destination LLMOXIE_RESTORE_DESTINATION
\\getenv dump_key LLMOXIE_RESTORE_DUMP_KEY
CREATE SCHEMA IF NOT EXISTS llmoxie;
CREATE TABLE IF NOT EXISTS llmoxie.restores (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dump_key text NOT NULL,
    restored_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE llmoxie.restores ADD COLUMN IF NOT EXISTS destination text;
INSERT INTO llmoxie.restores (destination, dump_key)
    VALUES (:'destination', :'dump_key');
COMMIT;
"""


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} is not set")
    return value


def _psql(db_url: str, major: int, sql: str, **variables: str) -> str:
    """Run `sql` (read from stdin, so psql fills in :'variables') and return
    its unaligned output."""
    argv = [
        backup_postgres.pg_bin("psql", major),
        "--no-psqlrc",
        "--no-password",
        "--tuples-only",
        "--no-align",
        "--set=ON_ERROR_STOP=1",
        *(f"--set={name}={value}" for name, value in variables.items()),
    ]
    result = subprocess.run(
        argv,
        input=sql,
        env=backup_postgres._pg_env(db_url),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"psql exited {result.returncode} on the restore record:\n{result.stderr}"
        )
    return result.stdout.strip()


def _bare_url(url: str) -> str:
    """scheme://host[:port]/path of `url`: no user info, query or fragment."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path.rstrip("/"), "", ""))


def source_location(destination: str) -> str:
    """`destination` and the store it is on, as the record keeps it.

    A bucket or container name alone does not say which server or storage
    account holds it. Only the endpoint is read from the Azure connection
    string, never its AccountKey or SharedAccessSignature.
    """
    if destination.startswith("s3://"):
        store = os.getenv("AWS_ENDPOINT_URL", "")
    else:
        fields = {}
        for part in os.getenv("AZURE_STORAGE_CONNECTION_STRING", "").split(";"):
            name, _, value = part.partition("=")
            fields[name.strip().lower()] = value.strip()
        account = fields.get("accountname") or os.getenv(
            "AZURE_STORAGE_ACCOUNT_NAME", ""
        )
        suffix = fields.get("endpointsuffix") or "core.windows.net"
        store = fields.get("blobendpoint") or (
            f"https://{account}.blob.{suffix}" if account else ""
        )
    return f"{destination} at {_bare_url(store)}" if store else destination


def last_restore(db_url: str, major: int) -> tuple[str, str, str] | None:
    """(destination, dump key, time) of the most recent restore recorded, or
    None. The destination is "" for a row written before the record held one."""
    if _psql(db_url, major, f"SELECT to_regclass('{RECORD}') IS NOT NULL;") != "t":
        return None
    # Read through to_jsonb, which yields NULL rather than an error when an
    # older table has no destination column.
    row = _psql(
        db_url,
        major,
        "SELECT restored_at, to_jsonb(r) ->> 'destination', dump_key"
        f" FROM {RECORD} r ORDER BY id DESC LIMIT 1;",
    )
    if not row:
        return None
    restored_at, destination, dump_key = row.split("|", 2)
    return destination, dump_key, restored_at


def _refuse_large_objects(pg_restore: str, dump: str) -> str:
    """Read the dump's table of contents, which also checks it is a dump, and
    refuse one that holds large objects: pg_restore writes those between a
    BEGIN and a COMMIT of their own, which would commit the load part-way.
    Returns the table of contents."""
    result = subprocess.run(
        [pg_restore, "--list", dump], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"pg_restore exited {result.returncode} reading the dump's contents;"
            f" the database was not touched:\n{result.stderr}"
        )
    if re.search(r"^\d+; \d+ \d+ (BLOB|LARGE OBJECT)", result.stdout, re.MULTILINE):
        raise RuntimeError(
            "the dump holds large objects, which this restore does not load;"
            " the database was not touched"
        )
    return result.stdout


# How long the restore waits for the login's other sessions on the database
# to close: longer than a pod's termination grace period (60 s).
SESSION_WAIT_SECONDS = 90
_SESSION_POLL_SECONDS = 2
_OTHER_SESSIONS_SQL = """\
SELECT count(*) FROM pg_catalog.pg_stat_activity
WHERE datname = current_database() AND usename = session_user
    AND pid <> pg_backend_pid();
"""


def wait_for_other_sessions(db_url: str, major: int, db_name: str) -> None:
    """Wait, up to SESSION_WAIT_SECONDS, for the other sessions of this login
    on the database (the service's pods that are still stopping) to close.
    One query when there are none. Sessions still open then are warned of and
    the restore goes on: a pooler or a dump under the same login may stay."""
    deadline = time.monotonic() + SESSION_WAIT_SECONDS
    others = int(_psql(db_url, major, _OTHER_SESSIONS_SQL))
    if others:
        print(
            f"Waiting up to {SESSION_WAIT_SECONDS} s for {others} other session(s)"
            f" of this login on '{db_name}' to close."
        )
    while others and time.monotonic() < deadline:
        time.sleep(_SESSION_POLL_SECONDS)
        others = int(_psql(db_url, major, _OTHER_SESSIONS_SQL))
    if others:
        print(
            f"WARNING: {others} other session(s) of this login on '{db_name}' are"
            f" still open after {SESSION_WAIT_SECONDS} s; restoring anyway.",
            file=sys.stderr,
        )


# The schemas apart from public that the clearing keeps: those an extension is in.
_KEPT_SCHEMAS_SQL = """\
SELECT n.nspname FROM pg_catalog.pg_namespace n
WHERE n.nspname <> 'public'
    AND EXISTS (SELECT FROM pg_catalog.pg_extension e WHERE e.extnamespace = n.oid);
"""
# The extensions already in the database, which the clearing keeps, named as
# pg_dump names them in a comment's entry (quoted where needed).
_KEPT_EXTENSIONS_SQL = """\
SELECT quote_ident(e.extname) FROM pg_catalog.pg_extension e;
"""


def _list_without_kept_objects(
    db_url: str, major: int, toc: str, workdir: str
) -> str | None:
    """A pg_restore --use-list file that leaves out the dump's CREATE SCHEMA of
    each schema the clearing keeps, which would fail as already there, and its
    COMMENT ON EXTENSION of each extension already in the database, which fails
    unless the login owns the extension; None when the dump has none of them.
    Should the kept objects change before the load, it fails on them and rolls
    back."""
    kept = _psql(db_url, major, _KEPT_SCHEMAS_SQL).splitlines()
    extensions = _psql(db_url, major, _KEPT_EXTENSIONS_SQL).splitlines()
    entries = [f"SCHEMA - {re.escape(name)}" for name in kept] + [
        f"COMMENT - EXTENSION {re.escape(name)}" for name in extensions
    ]
    pattern = re.compile(r"^\d+; \d+ \d+ (?:%s) \S*$" % "|".join(entries))
    lines = toc.splitlines(keepends=True)
    listed = [
        line for line in lines if not (entries and pattern.match(line.rstrip("\n")))
    ]
    if len(listed) == len(lines):
        return None
    path = os.path.join(workdir, "restore.list")
    with open(path, "w") as f:
        f.writelines(listed)
    return path


def load(
    db_url: str,
    major: int,
    pg_restore: str,
    dump: str,
    location: str,
    dump_key: str,
    use_list: str | None = None,
) -> None:
    """Replace the database with the dump and record the restore, all in one
    transaction of one psql session (see the module's docstring).

    pg_restore's SQL streams through this process into psql, and the record
    and COMMIT follow only once pg_restore has exited 0. A pg_restore that
    fails part-way leaves psql at the end of its input inside the transaction,
    which the server rolls back when psql disconnects.
    """
    env = {
        **backup_postgres._pg_env(db_url),
        "LLMOXIE_RESTORE_DESTINATION": location,
        "LLMOXIE_RESTORE_DUMP_KEY": dump_key,
    }
    psql = subprocess.Popen(
        [
            backup_postgres.pg_bin("psql", major),
            "--no-psqlrc",
            "--no-password",
            "--quiet",
            "--set=ON_ERROR_STOP=1",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        env=env,
    )
    selected = [f"--use-list={use_list}"] if use_list else []
    script = subprocess.Popen(
        [pg_restore, "--no-owner", "--no-privileges", *selected, "--file=-", dump],
        stdout=subprocess.PIPE,
    )
    try:
        psql.stdin.write(_CLEAR_SQL.encode())
        shutil.copyfileobj(script.stdout, psql.stdin)
        if script.wait() == 0:
            psql.stdin.write(b"\n" + _RECORD_SQL.encode())
        psql.stdin.close()
    except BrokenPipeError:
        pass  # psql stopped on an error, which it has printed
    finally:
        script.kill()
        script.stdout.close()
    script_exit, psql_exit = script.wait(), psql.wait()
    if psql_exit != 0:
        raise RuntimeError(
            f"psql exited {psql_exit} loading the dump; the database is as it was"
        )
    if script_exit != 0:
        raise RuntimeError(
            f"pg_restore exited {script_exit}; the database is as it was"
        )


def restore() -> None:
    db_url = _require("DATABASE_URL")
    destination = _require("BACKUP_DESTINATION").rstrip("/") + "/"
    dump_key = os.getenv("RESTORE_DUMP_KEY")
    if not dump_key:
        raise ValueError(
            "RESTORE_DUMP_KEY is not set: name the dump to restore, relative to "
            f"{destination}, such as <database>/<timestamp>.dump"
        )

    # pg_restore gets the name, never a connection string: refuse one that
    # libpq would read as connection parameters instead of a database.
    db_name = backup_postgres._libpq_env(db_url).get("PGDATABASE", "")
    if not db_name:
        raise ValueError("DATABASE_URL names no database to restore into")
    if "=" in db_name or "://" in db_name:
        raise ValueError("DATABASE_URL's database name is not a plain name")
    dump_key = dump_key.lstrip("/")
    # A restore replaces the whole database, so a dump of another one would
    # empty the service. Dumps live under <database>/; to restore one into a
    # database of another name, copy it under that name first. The prefix is
    # the one backup_postgres.py writes: the URL's name as written, undecoded.
    prefix = backup_postgres._parse_db_name(db_url)
    if dump_key.split("/", 1)[0] != prefix or "/" not in dump_key:
        raise ValueError(
            f"the dump {dump_key} is not under '{prefix}/', so it is not a dump"
            f" of '{db_name}', the database it would replace; nothing was touched"
        )
    storage_opts = backup_postgres._storage_options(destination)
    # Checked before the download, so an unsupported server costs nothing.
    major = backup_postgres.server_major(db_url)
    pg_restore = backup_postgres.pg_bin("pg_restore", major)

    force = os.getenv("RESTORE_FORCE", "").lower() == "true"
    location = source_location(destination)
    last = last_restore(db_url, major)
    if last and last[:2] == (location, dump_key):
        if not force:
            print(
                f"{dump_key} was already restored into '{db_name}' from"
                f" {location} on {last[2]}; nothing to do"
                " (RESTORE_FORCE=true restores it again)."
            )
            return
        print(f"RESTORE_FORCE is set: restoring {dump_key} again.")

    source = destination + dump_key
    with tempfile.TemporaryDirectory() as workdir:
        local = os.path.join(workdir, "restore.dump")
        print(f"Downloading {source}")
        with fsspec.open(source, "rb", **storage_opts) as src, open(local, "wb") as dst:
            shutil.copyfileobj(src, dst)

        toc = _refuse_large_objects(pg_restore, local)
        wait_for_other_sessions(db_url, major, db_name)
        use_list = _list_without_kept_objects(db_url, major, toc, workdir)

        print(f"Restoring into '{db_name}' (PostgreSQL {major})")
        load(db_url, major, pg_restore, local, location, dump_key, use_list)
    print(f"Restore complete; recorded {dump_key} in {RECORD}.")


def main() -> None:
    try:
        restore()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
