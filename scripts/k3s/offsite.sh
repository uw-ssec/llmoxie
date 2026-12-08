# The off-site stand-ins in the llmoxie-offsite cluster, and the Secrets the
# release reads to reach them. Sourced by scripts/k3s/up.sh once both clusters
# are up; it uses up.sh's root, here, NAMESPACE, OFFSITE_NAMESPACE,
# OFFSITE_HOST, offsite_kubeconfig and values_file.
#
#   offsite_bundled  the backup store: RustFS on NodePort 30900
#   offsite_site     what a site runs itself: PostgreSQL 16 with TLS on 30432,
#                    Azure Blob (Azurite) on 31000 and Valkey on 30379
#
# Every password is generated once, kept only in Secrets, and reaches a
# command through stdin (printf is a builtin), never a command line or a log.
# shellcheck shell=bash

# The off-site NodePorts the Secrets name; each matches its manifest in offsite/.
SITE_POSTGRES_PORT=30432
AZURITE_PORT=31000
# Azurite's one account and its key: published development constants, the
# same in every Azurite (https://learn.microsoft.com/azure/storage/common/storage-use-azurite),
# so not a secret.
AZURITE_ACCOUNT="devstoreaccount1"
AZURITE_KEY="Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw=="
# The private CA and the server certificate of the site's PostgreSQL. .kube/ is
# never committed.
pg_tls_dir="${root}/.kube/offsite-pg"

offsite_kubectl() { KUBECONFIG="$offsite_kubeconfig" kubectl --namespace "$OFFSITE_NAMESPACE" "$@"; }
main_kubectl() { kubectl --namespace "$NAMESPACE" "$@"; }

# One value of the configuration's values file, by its dotted path.
values_get() {
    python -c 'import sys, yaml
value = yaml.safe_load(open(sys.argv[1]))
for key in sys.argv[2].split("."):
    value = value[key]
print(value)' "$values_file" "$1"
}

# One key of an off-site Secret, decoded; fails when the Secret or key is missing.
offsite_secret_key() {
    local value
    value="$(offsite_kubectl get secret "$1" --output "jsonpath={.data.$2}" | base64 --decode)" || return 1
    if [[ -z "$value" ]]; then
        echo "the off-site Secret $1 has no key $2" >&2
        return 1
    fi
    printf '%s' "$value"
}

# Apply Secret <name> through the kubectl function <kubectl>, from <key> <value>
# pairs. The values travel only through printf and stdin.
apply_secret() {
    local kubectl_fn="$1" name="$2" manifest encoded
    shift 2
    manifest="apiVersion: v1
kind: Secret
metadata:
  name: ${name}
type: Opaque
data:"
    while (($# >= 2)); do
        if [[ -z "$2" ]]; then
            echo "refusing to write an empty $1 into Secret ${name}" >&2
            return 1
        fi
        encoded="$(printf '%s' "$2" | base64 | tr -d '\n')" || return 1
        manifest+=$'\n'"  $1: ${encoded}"
        shift 2
    done
    printf '%s\n' "$manifest" | "$kubectl_fn" apply --filename - >/dev/null
}

# Create off-site Secret <name> unless it exists, with a random password (32
# hex digits, URL-safe as the chart needs) for each <key>.
generate_offsite_secret() {
    local name="$1" key value pairs=()
    shift
    offsite_kubectl get secret "$name" >/dev/null 2>&1 && return 0
    for key in "$@"; do
        value="$(openssl rand -hex 16)" || return 1
        pairs+=("$key" "$value")
    done
    apply_secret offsite_kubectl "$name" "${pairs[@]}"
}

offsite_namespace() {
    kubectl create namespace "$OFFSITE_NAMESPACE" --dry-run=client --output yaml |
        KUBECONFIG="$offsite_kubeconfig" kubectl apply --filename - >/dev/null
}

# --- bundled: the backup store -------------------------------------------------

offsite_bundled() {
    local access_key secret_key bucket
    offsite_namespace
    # Generated once. Each key is assigned before use: a failing substitution
    # inside printf's arguments would not stop the script.
    if ! offsite_kubectl get secret backup-store-keys >/dev/null 2>&1; then
        access_key="llmoxie$(openssl rand -hex 6)"
        secret_key="$(openssl rand -hex 20)"
        apply_secret offsite_kubectl backup-store-keys access-key "$access_key" secret-key "$secret_key"
    fi
    offsite_kubectl apply --filename "${here}/offsite/backup-store.yaml"
    offsite_kubectl rollout status statefulset backup-store --timeout=300s
    # The bucket the release backs up to, made if missing: CloudNativePG's WAL
    # archiving does not create it. The store's own curl signs the requests;
    # the keys stay in the pod's environment and reach curl on stdin.
    bucket="$(values_get backup.destination.s3.bucket)"
    offsite_kubectl exec --stdin backup-store-0 -- env BUCKET="$bucket" sh -s <<'EOF'
set -eu
url="http://127.0.0.1:9000/${BUCKET}"
auth() { printf 'user = "%s:%s"\n' "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY"; }
code="$(auth | curl --silent --config - --aws-sigv4 aws:amz:us-east-1:s3 \
    --head --output /dev/null --write-out '%{http_code}' "$url")"
case "$code" in
200) ;;
404) auth | curl --silent --show-error --fail --config - --aws-sigv4 aws:amz:us-east-1:s3 \
    --request PUT "$url" && echo "bucket ${BUCKET} created" ;;
*) echo "bucket ${BUCKET}: HTTP ${code}" >&2 && exit 1 ;;
esac
EOF
    access_key="$(offsite_secret_key backup-store-keys access-key)"
    secret_key="$(offsite_secret_key backup-store-keys secret-key)"
    apply_secret main_kubectl llmoxie-backup-destination access-key "$access_key" secret-key "$secret_key"
}

# --- site: PostgreSQL, Azure Blob and Redis ---------------------------------------

# True when the server certificate exists, is signed by the CA, matches its
# key, names the host, and is good for 30 more days.
pg_certificate_valid() {
    local dir="$pg_tls_dir"
    [[ -f "${dir}/ca.crt" && -f "${dir}/server.crt" && -f "${dir}/server.key" ]] &&
        openssl verify -CAfile "${dir}/ca.crt" "${dir}/server.crt" >/dev/null 2>&1 &&
        openssl x509 -in "${dir}/server.crt" -noout -checkend 2592000 >/dev/null &&
        openssl x509 -in "${dir}/server.crt" -noout -checkhost "$OFFSITE_HOST" >/dev/null &&
        [[ "$(openssl x509 -in "${dir}/server.crt" -noout -pubkey)" == "$(openssl pkey -in "${dir}/server.key" -pubout)" ]]
}

# Make the private CA (when it is missing or within 30 days of expiry) and a
# server certificate for OFFSITE_HOST (when it is not valid), under .kube/.
ensure_pg_certificate() {
    local dir="$pg_tls_dir"
    mkdir -p "$dir"
    chmod 700 "$dir"
    if ! [[ -f "${dir}/ca.crt" && -f "${dir}/ca.key" ]] ||
        ! openssl x509 -in "${dir}/ca.crt" -noout -checkend 2592000 >/dev/null; then
        (umask 077 && openssl req -x509 -new -noenc -newkey rsa:2048 -days 825 \
            -subj "/CN=llmoxie local site CA" \
            -addext "basicConstraints=critical,CA:TRUE" \
            -addext "keyUsage=critical,keyCertSign,cRLSign" \
            -keyout "${dir}/ca.key" -out "${dir}/ca.crt" 2>/dev/null)
        rm -f "${dir}/server.crt"
        echo "made a private CA in ${dir}"
    fi
    pg_certificate_valid && return 0
    (umask 077 && openssl req -new -noenc -newkey rsa:2048 -subj "/CN=${OFFSITE_HOST}" \
        -keyout "${dir}/server.key" -out "${dir}/server.csr" 2>/dev/null)
    printf '%s\n' "basicConstraints=critical,CA:FALSE" \
        "keyUsage=critical,digitalSignature,keyEncipherment" \
        "extendedKeyUsage=serverAuth" "subjectAltName=DNS:${OFFSITE_HOST}" \
        "authorityKeyIdentifier=keyid" >"${dir}/server.ext"
    (umask 077 && openssl x509 -req -days 365 -in "${dir}/server.csr" \
        -CA "${dir}/ca.crt" -CAkey "${dir}/ca.key" -CAcreateserial \
        -extfile "${dir}/server.ext" -out "${dir}/server.crt" 2>/dev/null)
    rm -f "${dir}/server.csr" "${dir}/server.ext"
    if ! pg_certificate_valid; then
        echo "the new server certificate in ${dir} does not verify" >&2
        return 1
    fi
    echo "made a server certificate for ${OFFSITE_HOST} in ${dir}"
}

offsite_site() {
    local ca cert key current admin_password redis_password connection_string
    offsite_namespace
    ensure_pg_certificate
    # Read apart from their use, so a failed read stops the script.
    ca="$(<"${pg_tls_dir}/ca.crt")"
    cert="$(<"${pg_tls_dir}/server.crt")"
    key="$(<"${pg_tls_dir}/server.key")"

    # PostgreSQL. A new certificate reaches a running server only on a restart.
    generate_offsite_secret postgres-keys superuser-password admin-password
    current="$(offsite_kubectl get secret postgres-tls --output 'jsonpath={.data.tls\.crt}' 2>/dev/null |
        base64 --decode || true)"
    apply_secret offsite_kubectl postgres-tls tls.crt "${cert}"$'\n' tls.key "${key}"$'\n'
    offsite_kubectl apply --filename "${here}/offsite/postgres.yaml"
    if [[ -n "$current" && "$current" != "$cert" ]]; then
        offsite_kubectl rollout restart statefulset postgres
    fi

    # Azure Blob and Redis.
    offsite_kubectl apply --filename "${here}/offsite/azurite.yaml"
    generate_offsite_secret redis-keys redis-password
    offsite_kubectl apply --filename "${here}/offsite/redis.yaml"

    offsite_kubectl rollout status statefulset postgres --timeout=300s
    offsite_kubectl rollout status statefulset azurite --timeout=300s
    offsite_kubectl rollout status deployment redis --timeout=300s

    # The Secrets a site would bring, in the release's namespace.
    admin_password="$(offsite_secret_key postgres-keys admin-password)"
    apply_secret main_kubectl site-postgres \
        host "$OFFSITE_HOST" port "$SITE_POSTGRES_PORT" \
        username siteadmin password "$admin_password" \
        sslmode verify-full ca.crt "${ca}"$'\n'
    connection_string="DefaultEndpointsProtocol=http;AccountName=${AZURITE_ACCOUNT};AccountKey=${AZURITE_KEY};BlobEndpoint=http://${OFFSITE_HOST}:${AZURITE_PORT}/${AZURITE_ACCOUNT};"
    apply_secret main_kubectl site-storage connection-string "$connection_string"
    apply_secret main_kubectl site-backup connection-string "$connection_string"
    redis_password="$(offsite_secret_key redis-keys redis-password)"
    apply_secret main_kubectl site-redis redis-password "$redis_password"
}
