#!/usr/bin/env bash
# Create each service's database and login on a PostgreSQL server; the chart's
# setup Job runs it in the backup image, in both PostgreSQL modes.
#
# Environment:
#   PGHOST PGPORT PGUSER PGPASSWORD PGSSLMODE [PGSSLROOTCERT]  the admin login
#   ADMIN_SECRET        the Secret holding it, for messages
#   SERVICES            space-separated services, such as "litellm mlflow"
#   CREATE_LOGINS       true: each service has its own login; false: every
#                       service uses the admin login
#   per service S, in upper case:
#     DB_<S>_NAME         its database
#     LOGIN_<S>_USERNAME  its login (CREATE_LOGINS=true)
#     LOGIN_<S>_PASSWORD
#     LOGIN_<S>_SECRET    the Secret holding them, for messages
#   WAIT_SECONDS        how long to wait for the server (default 600)
#
# For each service it creates the login if missing and sets its password every
# run, so a password rotated in its Secret takes effect the next time the Job
# runs; creates the database if missing, owned by that login; and revokes
# CONNECT from PUBLIC, so other logins cannot reach it. Safe to re-run. A
# database that already exists under another owner is refused, before anything
# changes, since revoking CONNECT would lock its service's login out.
#
# A changed Secret alone does not run the Job again: its name hashes its pod
# and this script, not the Secret's contents. Delete the Job, then upgrade.
#
# The chart composes database URLs from login Secrets and cannot percent-encode,
# so every login that goes into a URL must use only A-Z a-z 0-9 . _ ~ -. This
# script refuses anything else before it reaches the server.
#
# Passwords reach the server only as SCRAM verifiers, through the environment;
# none is on a command line, in a statement, or printed. Names reach psql as
# variables and are quoted there, so none can change a statement.
set -euo pipefail

fail() {
    echo "db_setup: $*" >&2
    exit 1
}

# True when a login's name and password can go into a URL unencoded.
url_safe() { [[ "$1" =~ ^[A-Za-z0-9._~-]+$ ]]; }

# check_login <secret> <username> <password>: never prints a value.
check_login() {
    local secret="$1" key value
    for key in username password; do
        if [[ "$key" == username ]]; then value="$2"; else value="$3"; fi
        [[ -n "$value" ]] || fail "Secret ${secret} has no ${key}"
        url_safe "$value" ||
            fail "the ${key} in Secret ${secret} has a character a database URL cannot carry;" \
                "logins may use only A-Z a-z 0-9 . _ ~ -. Change it there, then run the Job again."
    done
}

# A SCRAM-SHA-256 verifier of the password in LOGIN_PASSWORD, as libpq makes
# one. SASLprep leaves a URL-safe password as it is.
scram_verifier() {
    python3 -c '
import base64, hashlib, hmac, os
password = os.environ["LOGIN_PASSWORD"].encode()
salt, iterations = os.urandom(16), 4096
salted = hashlib.pbkdf2_hmac("sha256", password, salt, iterations)
client_key = hmac.new(salted, b"Client Key", "sha256").digest()
server_key = hmac.new(salted, b"Server Key", "sha256").digest()
b64 = lambda b: base64.b64encode(b).decode()
print(f"SCRAM-SHA-256${iterations}:{b64(salt)}${b64(hashlib.sha256(client_key).digest())}:{b64(server_key)}")
'
}

upper() { printf '%s' "$1" | tr '[:lower:]' '[:upper:]'; }

# --- Check everything before reaching the server --------------------------------

read -r -a services <<<"${SERVICES:-}"
((${#services[@]})) || fail "SERVICES is empty"
case "${CREATE_LOGINS:-}" in
true | false) ;;
*) fail "CREATE_LOGINS must be true or false" ;;
esac

for service in "${services[@]}"; do
    s="$(upper "$service")"
    name_var="DB_${s}_NAME"
    [[ -n "${!name_var:-}" ]] || fail "${name_var} is not set for service ${service}"
    if [[ "$CREATE_LOGINS" == true ]]; then
        secret_var="LOGIN_${s}_SECRET" user_var="LOGIN_${s}_USERNAME" password_var="LOGIN_${s}_PASSWORD"
        check_login "${!secret_var:-the login of ${service}}" "${!user_var:-}" "${!password_var:-}"
    fi
done
if [[ "$CREATE_LOGINS" == false ]]; then
    # Every service's URL carries the admin login.
    check_login "${ADMIN_SECRET:-the admin login}" "${PGUSER:-}" "${PGPASSWORD:-}"
fi

# --- Wait for the server ------------------------------------------------------------

server="${PGHOST:-}:${PGPORT:-5432}"
deadline=$((SECONDS + ${WAIT_SECONDS:-600}))
until psql -X -q -t -c 'SELECT 1' >/dev/null 2>&1; do
    if ((SECONDS >= deadline)); then
        psql -X -q -t -c 'SELECT 1' >/dev/null || true # its error says why
        fail "PostgreSQL at ${server} did not accept the admin login from ${ADMIN_SECRET:-its Secret}"
    fi
    echo "waiting for PostgreSQL at ${server}"
    sleep 3
done

# --- Refuse a server older than the SQL below works on ------------------------------

# GRANT ... WITH SET TRUE is PostgreSQL 16's. A newer major is not refused.
MIN_MAJOR=16
version_num="$(psql -X -q -t -A -v ON_ERROR_STOP=1 <<<"SHOW server_version_num;")" ||
    fail "could not read the version of PostgreSQL at ${server}"
[[ "$version_num" =~ ^[0-9]+$ ]] ||
    fail "PostgreSQL at ${server} reported server_version_num '${version_num}'"
major=$((version_num / 10000))
((major >= MIN_MAJOR)) ||
    fail "the server at ${server} runs PostgreSQL ${major}; the setup Job needs" \
        "PostgreSQL ${MIN_MAJOR} or newer. Nothing was changed."

# --- Refuse a database another login owns, before changing anything -----------------

if [[ "$CREATE_LOGINS" == true ]]; then
    for service in "${services[@]}"; do
        s="$(upper "$service")"
        name_var="DB_${s}_NAME" user_var="LOGIN_${s}_USERNAME"
        db="${!name_var}" role="${!user_var}"
        owner="$(psql -X -q -t -A -v ON_ERROR_STOP=1 -v db="$db" <<<"
SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = :'db';")" ||
            fail "could not read the owner of database ${db}"
        if [[ -n "$owner" && "$owner" != "$role" ]]; then
            fail "database ${db} already exists, owned by ${owner}, but ${service}'s login is ${role};" \
                "nothing was changed. Give it to ${role} (ALTER DATABASE ... OWNER TO ...)," \
                "or name another database in postgres.databases.${service}."
        fi
    done
fi

# --- Each service ---------------------------------------------------------------------

for service in "${services[@]}"; do
    s="$(upper "$service")"
    name_var="DB_${s}_NAME"
    db="${!name_var}"
    sql=""
    if [[ "$CREATE_LOGINS" == true ]]; then
        user_var="LOGIN_${s}_USERNAME" password_var="LOGIN_${s}_PASSWORD"
        role="${!user_var}"
        verifier="$(LOGIN_PASSWORD="${!password_var}" scram_verifier)"
        # A non-superuser admin (a site's server) holds ADMIN OPTION on a role
        # it created, but PostgreSQL 16 also wants SET to hand it a database.
        sql+="
\\getenv verifier LOGIN_VERIFIER
SELECT format('CREATE ROLE %I LOGIN', :'role')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role') \\gexec
ALTER ROLE :\"role\" WITH LOGIN PASSWORD :'verifier';
SELECT format('GRANT %I TO %I WITH SET TRUE', :'role', current_user)
WHERE NOT pg_has_role(current_user, :'role', 'SET') \\gexec"
    else
        role="$PGUSER"
        verifier=""
    fi
    # The ACL is changed as its owner: an admin that does not inherit the
    # owner's privileges would get only a warning and change nothing.
    sql+="
SELECT format('CREATE DATABASE %I OWNER %I', :'db', :'role')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db') \\gexec
SET ROLE :\"role\";
GRANT CONNECT ON DATABASE :\"db\" TO SESSION_USER;
REVOKE CONNECT ON DATABASE :\"db\" FROM PUBLIC;
RESET ROLE;"
    LOGIN_VERIFIER="$verifier" psql -X -q -v ON_ERROR_STOP=1 \
        -v role="$role" -v db="$db" <<<"$sql" ||
        fail "could not set up database ${db} for ${service}"
    echo "${service}: database ${db}, owned by ${role}"
done
echo "databases ready"
