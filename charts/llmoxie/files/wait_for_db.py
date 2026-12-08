"""Wait until a service's login reaches its database, then exit 0.

An init container runs it in the service's own image, with the libpq variables
(PGHOST PGPORT PGUSER PGPASSWORD PGSSLMODE PGDATABASE, optionally
PGSSLROOTCERT) set for that service, so it waits on exactly what the service is
about to do: the server is up, the setup Job has made the login and the
database, and the login may connect. libpq reads the variables itself; nothing
here prints a value. Gives up after WAIT_SECONDS (default 600).
"""

from __future__ import annotations

import os
import sys
import time

try:
    import psycopg as driver
except ImportError:
    import psycopg2 as driver


def main() -> int:
    target = (
        f"database {os.environ.get('PGDATABASE', '')} at {os.environ.get('PGHOST', '')}"
    )
    deadline = time.monotonic() + int(os.environ.get("WAIT_SECONDS", "600"))
    while True:
        try:
            driver.connect("", connect_timeout=5).close()
        except driver.OperationalError as exc:
            # libpq's messages name the server and the login, never a password.
            reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
            if time.monotonic() >= deadline:
                print(f"gave up waiting for {target}: {reason}", file=sys.stderr)
                return 1
            print(f"waiting for {target}: {reason}", flush=True)
            time.sleep(3)
        else:
            print(f"{target} is ready")
            return 0


if __name__ == "__main__":
    sys.exit(main())
