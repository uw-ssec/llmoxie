"""Wait until the database has every migration this LiteLLM image ships, then exit 0.

A LiteLLM replica's init container runs it in the replica's own image, after
wait_for_db.py, with the libpq variables (PGHOST PGPORT PGUSER PGPASSWORD
PGSSLMODE PGDATABASE, optionally PGSSLROOTCERT) of LiteLLM's login. The
replicas run with DISABLE_SCHEMA_UPDATE=true and never migrate; the migration
Job does, once per image. So a replica of a new image waits here until that
Job has finished, and one whose Job failed never starts serving, which leaves
the replicas of the old image in place.

Shipped migrations are the directories under `migrations/` in the installed
litellm_proxy_extras package; finished ones are the rows of Prisma's ledger,
`_prisma_migrations`, with `finished_at` set and `rolled_back_at` null. A
database ahead of the image (an older image after a newer one migrated) does
not block. Nothing here prints a value of the environment. Gives up after
WAIT_SECONDS (default 600), and the kubelet runs it again.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import time
from pathlib import Path

# Prisma keeps its ledger in the schema the database URL names, and the
# chart's URLs name none, so Prisma's default.
LEDGER = (
    'SELECT migration_name FROM public."_prisma_migrations" '
    "WHERE finished_at IS NOT NULL AND rolled_back_at IS NULL"
)


def migrations_folder() -> Path:
    spec = importlib.util.find_spec("litellm_proxy_extras")
    if spec is None or spec.origin is None:
        return Path("/nonexistent")
    return Path(spec.origin).parent / "migrations"


def shipped(folder: Path) -> set[str]:
    """The migrations the image ships: one directory each."""
    if not folder.is_dir():
        return set()
    return {entry.name for entry in folder.iterdir() if entry.is_dir()}


def finished() -> set[str]:
    """The migrations the database records as applied; none before Prisma's
    first run has made the ledger."""
    import psycopg

    # libpq reads the login from the PG* variables.
    with psycopg.connect("", connect_timeout=10, autocommit=True) as conn:
        try:
            rows = conn.execute(LEDGER).fetchall()
        except psycopg.errors.UndefinedTable:
            return set()
    return {row[0] for row in rows}


def pending(shipped: set[str], finished: set[str]) -> set[str]:
    return shipped - finished


def main() -> int:
    import psycopg

    names = shipped(migrations_folder())
    if not names:
        print(
            f"this image ships no migrations at {migrations_folder()}; "
            "is it a LiteLLM image?",
            file=sys.stderr,
        )
        return 1
    target = f"database {os.environ.get('PGDATABASE', '')}"
    deadline = time.monotonic() + int(os.environ.get("WAIT_SECONDS", "600"))
    while True:
        try:
            left = pending(names, finished())
            reason = f"{len(names) - len(left)} of {len(names)} migrations applied"
        except psycopg.OperationalError as exc:
            # libpq's messages name the server and the login, never a password.
            left = names
            reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        if not left:
            print(f"{target} has all {len(names)} migrations of this image")
            return 0
        if time.monotonic() >= deadline:
            print(
                f"gave up waiting for the migration Job on {target}: {reason}; "
                f"first missing: {min(left)}",
                file=sys.stderr,
            )
            return 1
        print(f"waiting for the migration Job on {target}: {reason}", flush=True)
        time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
