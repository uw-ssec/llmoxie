FROM python:3.12-slim-trixie

# pg_dump must match the server's major version (the Azure server is 16, the
# chart's bundled PostgreSQL 17), so both clients come from the PostgreSQL
# project's apt repository (PGDG). Its signing key is the one Debian's own
# postgresql-common package ships, so trust flows from Debian's archive key and
# nothing is downloaded outside apt.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates postgresql-common \
    && printf '%s\n' \
        'Types: deb' \
        'URIs: https://apt.postgresql.org/pub/repos/apt' \
        'Suites: trixie-pgdg' \
        'Components: main' \
        'Signed-By: /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc' \
        > /etc/apt/sources.list.d/pgdg.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends postgresql-client-16 postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*

# s3fs is pinned; it requires the fsspec of the same version, which adlfs accepts.
RUN pip install --no-cache-dir fsspec adlfs pyyaml "s3fs==2026.9.0"

WORKDIR /app
COPY scripts/backup_postgres.py scripts/restore_postgres.py ./

USER 10001

ENTRYPOINT ["python", "backup_postgres.py"]
