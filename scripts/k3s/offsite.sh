# The off-site stand-ins in the llmoxie-offsite cluster, and the Secrets the
# release reads to reach them. Sourced by scripts/k3s/up.sh once both clusters
# are up; it uses up.sh's root, here, NAMESPACE, OFFSITE_NAMESPACE,
# OFFSITE_HOST, offsite_kubeconfig and values_file.
#
#   offsite_bundled  the backup store: RustFS on NodePort 30900
#
# Every password is generated once, kept only in Secrets, and reaches a
# command through stdin (printf is a builtin), never a command line or a log.
# shellcheck shell=bash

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
