"""Backup a PostgreSQL database to Azure Blob Storage or S3 via fsspec.

Streams pg_dump stdout directly to the destination — no local disk writes.
Each run writes <destination><database>/<UTC timestamp>.dump and then deletes
all but the newest keep_last_n dumps under that prefix.

Destination URL format:
  az://container/prefix/     → Azure Blob (adlfs)
  abfs://container/prefix/   → Azure Blob (adlfs)
  s3://bucket/prefix/        → S3 (s3fs; AWS_ENDPOINT_URL for a non-AWS store)

Modes:
  --config FILE   read pg_backup.destination, pg_backup.keep_last_n (default 7)
                  and pg_backup.database_url_env (the name of the variable that
                  holds the connection string, default DATABASE_URL) from YAML.
  no --config     read DATABASE_URL, BACKUP_DESTINATION and BACKUP_KEEP_LAST_N
                  (default 7) from the environment; the Container Apps Job and
                  the Helm chart's pg_dump CronJob use this mode.

Azure auth comes from AZURE_STORAGE_CONNECTION_STRING, or else
AZURE_STORAGE_ACCOUNT_NAME and AZURE_STORAGE_ACCOUNT_KEY. S3 auth comes from
AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION.

The pg_dump used is the one whose major version equals the server's; the
backup image ships the clients for SUPPORTED_MAJORS. The connection reaches
libpq through PG* environment variables, never a command line.
"""

import argparse
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from urllib.parse import unquote, urlparse

import fsspec
import yaml

SUPPORTED_MAJORS = (16, 17)
# Where Debian's postgresql-client-<major> packages install their binaries.
PG_ROOT = "/usr/lib/postgresql"

# libpq's URI query parameters and the environment variables that carry them.
_LIBPQ_PARAM_ENV = {
    "host": "PGHOST",
    "hostaddr": "PGHOSTADDR",
    "port": "PGPORT",
    "dbname": "PGDATABASE",
    "user": "PGUSER",
    "password": "PGPASSWORD",
    "passfile": "PGPASSFILE",
    "service": "PGSERVICE",
    "options": "PGOPTIONS",
    "application_name": "PGAPPNAME",
    "connect_timeout": "PGCONNECT_TIMEOUT",
    "client_encoding": "PGCLIENTENCODING",
    "channel_binding": "PGCHANNELBINDING",
    "sslmode": "PGSSLMODE",
    "sslrootcert": "PGSSLROOTCERT",
    "sslcert": "PGSSLCERT",
    "sslkey": "PGSSLKEY",
    "sslcrl": "PGSSLCRL",
    "gssencmode": "PGGSSENCMODE",
    "target_session_attrs": "PGTARGETSESSIONATTRS",
}


def _load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def _parse_db_name(db_url: str) -> str:
    name = urlparse(db_url).path.lstrip("/")
    if not name:
        raise ValueError("Could not parse database name from connection string")
    return name


def _libpq_env(db_url: str) -> dict:
    """Split a postgresql:// URL into the PG* variables libpq reads.

    Follows libpq's URI rules: credentials end at the first '@' before any '/',
    hosts may be a comma-separated list, and every part is percent-decoded.
    Error messages name parts, never values, so no secret reaches a log.
    """
    for prefix in ("postgresql://", "postgres://"):
        if db_url.startswith(prefix):
            rest = db_url[len(prefix) :]
            break
    else:
        raise ValueError("Database URL must start with postgresql:// or postgres://")

    env = {}
    cut = next((i for i, ch in enumerate(rest) if ch in "@/"), None)
    if cut is not None and rest[cut] == "@":
        user, has_password, password = rest[:cut].partition(":")
        if user:
            env["PGUSER"] = unquote(user)
        if has_password:
            env["PGPASSWORD"] = unquote(password)
        rest = rest[cut + 1 :]

    end = next((i for i, ch in enumerate(rest) if ch in "/?"), len(rest))
    hostspec, rest = rest[:end], rest[end:]
    hosts, ports = [], []
    for spec in hostspec.split(",") if hostspec else []:
        if spec.startswith("["):
            host, _, after = spec[1:].partition("]")
            port = after[1:] if after.startswith(":") else ""
        else:
            host, _, port = spec.partition(":")
        hosts.append(unquote(host))
        ports.append(unquote(port))
    if any(hosts):
        env["PGHOST"] = ",".join(hosts)
    if any(ports):
        env["PGPORT"] = ",".join(ports)

    path, _, query = rest.partition("?")
    if path.lstrip("/"):
        env["PGDATABASE"] = unquote(path.lstrip("/"))
    for pair in query.split("&") if query else []:
        key, has_value, value = pair.partition("=")
        key = unquote(key)
        if key not in _LIBPQ_PARAM_ENV:
            raise ValueError(f"Database URL parameter {key!r} is not supported")
        if not has_value:
            raise ValueError(f"Database URL parameter {key!r} has no value")
        env[_LIBPQ_PARAM_ENV[key]] = unquote(value)
    return env


def _pg_env(db_url: str) -> dict:
    """The environment for a PostgreSQL client connecting to db_url."""
    return {**os.environ, **_libpq_env(db_url)}


def pg_bin(tool: str, major: int) -> str:
    """The path of a PostgreSQL client tool of the given major version.

    Falls back to the tool on PATH when PG_ROOT is absent (a host without
    Debian's layout, as scripts/backup_postgres_dev.sh uses).
    """
    if not os.path.isdir(PG_ROOT):
        return tool
    path = os.path.join(PG_ROOT, str(major), "bin", tool)
    if not os.path.isfile(path):
        supported = ", ".join(str(m) for m in SUPPORTED_MAJORS)
        raise RuntimeError(
            f"PostgreSQL {major} is not supported by this image; supported: {supported}"
        )
    return path


def _any_psql() -> str:
    """The newest psql installed; any major can read the server's version."""
    for major in sorted(SUPPORTED_MAJORS, reverse=True):
        try:
            return pg_bin("psql", major)
        except RuntimeError:
            continue
    return "psql"


def server_major(db_url: str) -> int:
    """The server's major version, from SHOW server_version_num."""
    result = subprocess.run(
        [
            _any_psql(),
            "--no-psqlrc",
            "--no-password",
            "--tuples-only",
            "--no-align",
            "--command=SHOW server_version_num",
        ],
        env=_pg_env(db_url),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"psql exited {result.returncode} reading the server version:\n"
            f"{result.stderr}"
        )
    return int(result.stdout.strip()) // 10000


def _storage_options(destination: str) -> dict:
    """Build fsspec storage_options from env vars for Azure Blob or S3."""
    scheme = destination.split("://")[0]
    if scheme == "s3":
        # Credentials and region come from AWS_ACCESS_KEY_ID,
        # AWS_SECRET_ACCESS_KEY and AWS_DEFAULT_REGION, read by botocore.
        endpoint = os.getenv("AWS_ENDPOINT_URL")
        return {"client_kwargs": {"endpoint_url": endpoint}} if endpoint else {}
    if scheme not in ("az", "abfs"):
        raise ValueError(
            f"Unsupported destination scheme: {scheme}. "
            "Only az://, abfs:// or s3:// are supported."
        )

    # AZURE_STORAGE_CONNECTION_STRING takes priority — used for Azurite and
    # other non-cloud endpoints where the endpoint URL differs from the default.
    conn_str = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if conn_str:
        return {"connection_string": conn_str}
    opts = {}
    account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
    account_key = os.getenv("AZURE_STORAGE_ACCOUNT_KEY")
    if account_name:
        opts["account_name"] = account_name
    if account_key:
        opts["account_key"] = account_key
    return opts


def ensure_destination(destination: str, storage_opts: dict) -> None:
    """Create the destination's bucket or container only when it is missing."""
    fs, root = fsspec.core.url_to_fs(destination, **storage_opts)
    bucket = root.strip("/").split("/")[0]
    if not fs.exists(bucket):
        fs.mkdir(bucket)
        print(f"Created '{bucket}' at the backup destination.")


def backup(config_path: str | None = None) -> None:
    if config_path:
        config = _load_config(config_path)
        pg_cfg = config["pg_backup"]
        db_url_env = pg_cfg.get("database_url_env", "DATABASE_URL")
        db_url = os.environ[db_url_env]
        destination = pg_cfg["destination"].rstrip("/") + "/"
        keep_last_n = int(pg_cfg.get("keep_last_n", 7))
    else:
        # Env-var mode — used by the Container Apps Job
        db_url = os.environ["DATABASE_URL"]
        destination = os.environ["BACKUP_DESTINATION"].rstrip("/") + "/"
        keep_last_n = int(os.getenv("BACKUP_KEEP_LAST_N", "7"))

    db_name = _parse_db_name(db_url)
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    dest_key = f"{destination}{db_name}/{timestamp}.dump"

    storage_opts = _storage_options(destination)

    # Both checks run before anything is written, so an unsupported server
    # leaves the destination as it was.
    major = server_major(db_url)
    pg_dump = pg_bin("pg_dump", major)
    ensure_destination(destination, storage_opts)

    print(f"Backing up '{db_name}' (PostgreSQL {major}, {pg_dump}) → {dest_key}")

    proc = subprocess.Popen(
        [pg_dump, "--format=custom", "--no-password"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=_pg_env(db_url),
    )
    try:
        with fsspec.open(dest_key, "wb", **storage_opts) as f:
            shutil.copyfileobj(proc.stdout, f)
    finally:
        proc.stdout.close()

    stderr_out = proc.stderr.read()
    proc.stderr.close()
    proc.wait()

    if proc.returncode != 0:
        raise RuntimeError(
            f"pg_dump exited {proc.returncode}:\n{stderr_out.decode(errors='replace')}"
        )

    print("Upload complete.")

    # Prune backups beyond keep_last_n
    fs, root = fsspec.core.url_to_fs(destination, **storage_opts)
    prefix = root.rstrip("/") + f"/{db_name}/"

    try:
        entries = sorted(fs.ls(prefix, detail=False))
    except FileNotFoundError:
        entries = []

    if len(entries) > keep_last_n:
        for old in entries[:-keep_last_n]:
            fs.rm(old)
            print(f"Deleted old backup: {old}")

    retained = min(len(entries), keep_last_n)
    print(f"Done. Retained {retained} backup(s) under {destination}{db_name}/")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stream a pg_dump backup to Azure Blob Storage or S3"
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to YAML config file. Omit to read all settings from env vars "
        "(DATABASE_URL, BACKUP_DESTINATION, BACKUP_KEEP_LAST_N).",
    )
    args = parser.parse_args()

    try:
        backup(args.config)
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
