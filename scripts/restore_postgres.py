"""Restore a PostgreSQL database from a dump written by backup_postgres.py.

Environment:
  DATABASE_URL        the database to restore into; its name must be in the URL
  BACKUP_DESTINATION  where the dumps live, as backup_postgres.py reads it
  RESTORE_DUMP_KEY    the dump, relative to BACKUP_DESTINATION, such as
                      litellm_db/2026-12-03T02-00-00Z.dump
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
row is added after pg_restore, so it is the newest. A row written before the
record held a destination never matches, so that restore runs; recording it
adds the column to an older table, whether it was there already or came back
with the dump.

The dump is downloaded in full to a temporary file (under TMPDIR, else /tmp)
before pg_restore starts, so a failed download never leaves a half-cleaned
database. pg_restore is the one whose major version equals the server's, and
runs with --clean --if-exists --no-owner --no-privileges into the database
DATABASE_URL names.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit, urlunsplit

import fsspec

import backup_postgres

RECORD = "llmoxie.restores"
_RECORD_SQL = """\
BEGIN;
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
    storage_opts = backup_postgres._storage_options(destination)
    # Checked before the download, so an unsupported server costs nothing.
    major = backup_postgres.server_major(db_url)
    pg_restore = backup_postgres.pg_bin("pg_restore", major)

    dump_key = dump_key.lstrip("/")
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

        print(f"Restoring into '{db_name}' (PostgreSQL {major})")
        result = subprocess.run(
            [
                pg_restore,
                "--clean",
                "--if-exists",
                "--no-owner",
                "--no-privileges",
                f"--dbname={db_name}",
                local,
            ],
            env=backup_postgres._pg_env(db_url),
        )
    if result.returncode != 0:
        raise RuntimeError(f"pg_restore exited {result.returncode}")
    _psql(db_url, major, _RECORD_SQL, destination=location, dump_key=dump_key)
    print(f"Restore complete; recorded {dump_key} in {RECORD}.")


def main() -> None:
    try:
        restore()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
