"""Restore a PostgreSQL database from a dump written by backup_postgres.py.

Environment:
  DATABASE_URL        the database to restore into; its name must be in the URL
  BACKUP_DESTINATION  where the dumps live, as backup_postgres.py reads it
  RESTORE_DUMP_KEY    the dump, relative to BACKUP_DESTINATION, such as
                      litellm_db/2026-12-03T02-00-00Z.dump
  plus the storage credentials backup_postgres.py reads for the destination.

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

import fsspec

import backup_postgres


def _require(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"{name} is not set")
    return value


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

    source = destination + dump_key.lstrip("/")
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
    print("Restore complete.")


def main() -> None:
    try:
        restore()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
