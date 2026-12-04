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
    local access_key secret_key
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
}
