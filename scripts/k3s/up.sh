#!/usr/bin/env bash
# Create (or start) the local k3d stack and install the llmoxie chart into it.
#
#   up.sh [bundled|site]    the configuration, default bundled; values from
#                           charts/llmoxie/ci/<configuration>-values.yaml
#
# Two clusters run in Docker through k3d, on one Docker network:
#   llmoxie          the llmoxie release
#   llmoxie-offsite  stands in for what a site keeps outside the release; pods
#                    in the main cluster reach it as offsite.llmoxie.internal
# Both pull this repository's images from the registry k3d-llmoxie-registry.
# Kubeconfigs are written under .kube/ and never merged into ~/.kube/config.
#
# Environment:
#   LLMOXIE_EXTRA_VALUES          a values file added after the configuration's
#   LLMOXIE_PRE_INSTALL_MANIFEST  a manifest applied to the namespace first
#   LLMOXIE_REGISTRY_PORT         the registry's port on 127.0.0.1 (default
#                                 5001; macOS holds 5000 for AirPlay)
#   LLMOXIE_LITELLM_IMAGE         on arm64, the LiteLLM image used instead of a
#                                 local build (default ghcr.io/uw-ssec/llmoxie-litellm:main)
#   DOCKER_HOST, DOCKER_CONFIG    honoured as usual by docker and k3d
#
# Safe to re-run: it starts what is stopped, skips what is in place, and
# rewrites what changes on a restart.
set -euo pipefail

configuration="${1:-bundled}"
case "$configuration" in
bundled | site) ;;
*)
    echo "usage: $0 [bundled|site]" >&2
    exit 2
    ;;
esac

CLUSTER="llmoxie"
OFFSITE_CLUSTER="llmoxie-offsite"
NETWORK="llmoxie-local"
REGISTRY="k3d-llmoxie-registry" # k3d prefixes the name it is given with k3d-
NAMESPACE="llmoxie"
OFFSITE_NAMESPACE="offsite"
OFFSITE_HOST="offsite.llmoxie.internal"
registry_port="${LLMOXIE_REGISTRY_PORT:-5001}"

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
here="${root}/scripts/k3s"
# shellcheck source=versions.env
source "${here}/versions.env"
export KUBECONFIG="${root}/.kube/llmoxie-k3s.yaml"
offsite_kubeconfig="${root}/.kube/llmoxie-offsite-k3s.yaml"
values_file="${root}/charts/llmoxie/ci/${configuration}-values.yaml"
if [[ ! -f "$values_file" ]]; then
    echo "no values for configuration ${configuration}: ${values_file}" >&2
    exit 2
fi

offsite_kubectl() { KUBECONFIG="$offsite_kubeconfig" kubectl --namespace "$OFFSITE_NAMESPACE" "$@"; }

# --- 1. Network and registry ---------------------------------------------------

docker network inspect "$NETWORK" >/dev/null 2>&1 || docker network create "$NETWORK" >/dev/null
if ! docker container inspect "$REGISTRY" >/dev/null 2>&1; then
    k3d registry create "${REGISTRY#k3d-}" \
        --image "$REGISTRY_IMAGE" \
        --port "127.0.0.1:${registry_port}" \
        --default-network "$NETWORK"
elif [[ "$(docker container inspect --format '{{.State.Running}}' "$REGISTRY")" != true ]]; then
    docker start "$REGISTRY" >/dev/null
fi

# Every k3s node in the Docker host (or VM) runs as root and opens inotify
# instances against one per-user limit, often 128. When it runs out, k3s dies at
# kubelet start with "inotify_init: too many open files". Read the limit from a
# container, which sees the Docker host's kernel; never change it here.
INOTIFY_WANTED=512
inotify_limit="$(docker exec "$REGISTRY" cat /proc/sys/fs/inotify/max_user_instances 2>/dev/null || echo unknown)"
inotify_hint() {
    echo "  fs.inotify.max_user_instances on the Docker host is ${inotify_limit}; k3s nodes share it with" \
        "every other cluster running there. Raise it (until the next reboot) with" \
        "\`sudo sysctl -w fs.inotify.max_user_instances=${INOTIFY_WANTED}\`; under colima:" \
        "\`colima ssh -- sudo sysctl -w fs.inotify.max_user_instances=${INOTIFY_WANTED}\`." >&2
}
if [[ "$inotify_limit" =~ ^[0-9]+$ ]] && ((inotify_limit < INOTIFY_WANTED)); then
    echo "warning: k3s may fail to start with \"too many open files\":" >&2
    inotify_hint
fi

# --- 2 and 3. Clusters ----------------------------------------------------------

# Every step returns on failure itself: callers test it in an `if`, where
# `set -e` does not apply.
write_kubeconfig() {
    local name="$1" kubeconfig="$2"
    mkdir -p "$(dirname "$kubeconfig")" || return 1
    (umask 077 && k3d kubeconfig get "$name" >"$kubeconfig") || return 1
    chmod 600 "$kubeconfig"
}

# True once the API answers, every node is Ready and CoreDNS and local-path
# have rolled out.
cluster_ready() {
    local kubeconfig="$1" try deployment
    for try in $(seq 1 36); do
        KUBECONFIG="$kubeconfig" kubectl get --raw /readyz >/dev/null 2>&1 && break
        [[ "$try" == 36 ]] && return 1
        sleep 5
    done
    KUBECONFIG="$kubeconfig" kubectl wait --for=condition=Ready node --all --timeout=180s || return 1
    for deployment in coredns local-path-provisioner; do
        # k3s applies its add-on manifests shortly after the API comes up.
        for try in $(seq 1 36); do
            KUBECONFIG="$kubeconfig" kubectl --namespace kube-system get deployment "$deployment" >/dev/null 2>&1 && break
            [[ "$try" == 36 ]] && return 1
            sleep 5
        done
        KUBECONFIG="$kubeconfig" kubectl --namespace kube-system rollout status deployment "$deployment" --timeout=180s || return 1
    done
}

# Name the cause when k3s in a cluster's server died of the inotify limit.
explain_failure() {
    local node="k3d-$1-server-0"
    if docker logs "$node" 2>&1 | grep -q 'too many open files'; then
        echo "k3s in ${node} ran out of inotify instances:" >&2
        docker logs "$node" 2>&1 | grep 'too many open files' | tail -3 >&2
        inotify_hint
    fi
}

# Create a cluster, or start it if it exists, and wait until it is ready.
#
# k3s can lose a first-boot race and then shut down on every start while
# `k3d cluster create --wait` reports success (facts/k3d-local-stack-traps). A
# cluster that was just created holds no data, so it is deleted and created
# once more. An existing cluster is never deleted here.
ensure_cluster() {
    local name="$1" config="$2" kubeconfig="$3" attempt
    if k3d cluster get "$name" >/dev/null 2>&1; then
        if ! k3d cluster start "$name" --wait --timeout 180s ||
            ! write_kubeconfig "$name" "$kubeconfig" || ! cluster_ready "$kubeconfig"; then
            echo "cluster ${name} exists but is not ready; run k3s-delete to start over" >&2
            explain_failure "$name"
            return 1
        fi
        return 0
    fi
    for attempt in 1 2; do
        if k3d cluster create --config "$config" --image "$K3S_IMAGE" &&
            write_kubeconfig "$name" "$kubeconfig" && cluster_ready "$kubeconfig"; then
            return 0
        fi
        echo "cluster ${name} did not become ready (attempt ${attempt}); deleting it" >&2
        explain_failure "$name"
        k3d cluster delete "$name"
    done
    echo "could not create cluster ${name}" >&2
    return 1
}

ensure_cluster "$CLUSTER" "${here}/k3d-llmoxie.yaml" "$KUBECONFIG"
ensure_cluster "$OFFSITE_CLUSTER" "${here}/k3d-offsite.yaml" "$offsite_kubeconfig"

# --- 4. The off-site name in the main cluster's DNS ----------------------------

# Docker's DNS is not visible to pods on colima, so the name is written into
# CoreDNS. The off-site node's IP changes when it restarts.
offsite_ip="$(docker container inspect \
    --format "{{(index .NetworkSettings.Networks \"${NETWORK}\").IPAddress}}" \
    "k3d-${OFFSITE_CLUSTER}-server-0")"
server_block="llmoxie.internal:53 {
    errors
    hosts {
        ${offsite_ip} ${OFFSITE_HOST}
    }
}"
current_block="$(kubectl --namespace kube-system get configmap coredns-custom \
    --output 'jsonpath={.data.llmoxie\.server}' 2>/dev/null || true)"
if [[ "$current_block" != "$server_block" ]]; then
    kubectl --namespace kube-system create configmap coredns-custom \
        --from-literal="llmoxie.server=${server_block}" \
        --dry-run=client --output yaml | kubectl apply --filename -
    # New pods read the ConfigMap at once; a running CoreDNS can take minutes.
    kubectl --namespace kube-system rollout restart deployment coredns
    kubectl --namespace kube-system rollout status deployment coredns --timeout=180s
fi

# --- 5. Prerequisites ------------------------------------------------------------

# Install a chart at its pinned version unless that version is already deployed.
prerequisite() {
    local release="$1" chart="$2" repo="$3" version="$4" namespace="$5"
    shift 5
    if helm list --namespace "$namespace" --filter "^${release}\$" --deployed --output json |
        grep -q "\"chart\":\"${chart}-${version}\""; then
        return 0
    fi
    helm upgrade --install "$release" "$chart" \
        --repo "$repo" --version "$version" \
        --namespace "$namespace" --create-namespace \
        --wait --timeout 10m "$@"
}

prerequisite cert-manager cert-manager https://charts.jetstack.io \
    "$CERT_MANAGER_CHART_VERSION" cert-manager --set crds.enabled=true
prerequisite cnpg cloudnative-pg https://cloudnative-pg.github.io/charts \
    "$CNPG_CHART_VERSION" cnpg-system
prerequisite barman-cloud plugin-barman-cloud https://cloudnative-pg.github.io/charts \
    "$BARMAN_CLOUD_CHART_VERSION" cnpg-system

# --- 6. The off-site backup store ---------------------------------------------

kubectl create namespace "$OFFSITE_NAMESPACE" --dry-run=client --output yaml |
    KUBECONFIG="$offsite_kubeconfig" kubectl apply --filename - >/dev/null
# Generated once; printf is a builtin, so the keys never reach a command line.
# Each key is assigned before use: a failing substitution inside printf's
# arguments would not stop the script, and would leave an empty key.
if ! offsite_kubectl get secret backup-store-keys >/dev/null 2>&1; then
    access_key="llmoxie$(openssl rand -hex 6)"
    secret_key="$(openssl rand -hex 20)"
    printf 'access-key=%s\nsecret-key=%s\n' "$access_key" "$secret_key" |
        offsite_kubectl create secret generic backup-store-keys --from-env-file=/dev/stdin >/dev/null
fi
offsite_kubectl apply --filename "${here}/offsite/backup-store.yaml"
offsite_kubectl rollout status statefulset backup-store --timeout=300s
# The bucket the release backs up to (ci/bundled-values.yaml), made if missing:
# CloudNativePG's WAL archiving does not create it. The store's own curl signs
# the requests; the keys stay in the pod's environment and reach curl on stdin.
offsite_kubectl exec --stdin backup-store-0 -- env BUCKET=pg-backups sh -s <<'EOF'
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

kubectl create namespace "$NAMESPACE" --dry-run=client --output yaml | kubectl apply --filename - >/dev/null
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
access_key="$(offsite_secret_key backup-store-keys access-key)"
secret_key="$(offsite_secret_key backup-store-keys secret-key)"
printf 'access-key=%s\nsecret-key=%s\n' "$access_key" "$secret_key" |
    kubectl --namespace "$NAMESPACE" create secret generic llmoxie-backup-destination \
        --from-env-file=/dev/stdin --dry-run=client --output yaml |
    kubectl apply --filename - >/dev/null

# --- 7. Images ---------------------------------------------------------------------

# Build an image from this repository, tag it with a hash of its inputs, and
# push it unless the registry already holds that tag. Sets built_tag to the tag.
# It runs in this shell, not in $(...), so `set -e` stops the script when a
# build or push fails.
#   build_image <name> <context> <dockerfile> [other inputs...]   (paths from the root)
build_image() {
    local name="$1" context="$2" tag input pushed
    shift 2
    tag="$(cd "$root" && for input in "$@"; do
        printf '%s\0' "$input"
        cat "$input" || exit 1
    done | shasum -a 256 | cut -c1-12)"
    built_tag="$tag"
    pushed="localhost:${registry_port}/llmoxie-local/${name}:${tag}"
    if curl --silent --fail --output /dev/null \
        --header 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.docker.distribution.manifest.list.v2+json' \
        "http://localhost:${registry_port}/v2/llmoxie-local/${name}/manifests/${tag}"; then
        return 0
    fi
    docker build --tag "$pushed" --file "${root}/$1" "${root}/${context}" >&2
    docker push "$pushed" >&2
}

# The image reference as the clusters see it.
cluster_repository() { echo "${REGISTRY}:5000/llmoxie-local/$1"; }

image_sets=()
case "$(uname -m)" in
arm64 | aarch64)
    # The LiteLLM fork is amd64 only; use the published image under emulation.
    litellm_image="${LLMOXIE_LITELLM_IMAGE:-ghcr.io/uw-ssec/llmoxie-litellm:main}"
    litellm_digest=""
    if [[ "$litellm_image" == *@* ]]; then
        litellm_digest="${litellm_image#*@}"
        litellm_image="${litellm_image%@*}"
    fi
    image_sets+=(--set "litellm.image.repository=${litellm_image%:*},litellm.image.tag=${litellm_image##*:},litellm.image.digest=${litellm_digest}")
    ;;
*)
    build_image litellm . docker/dockerfiles/litellm.dockerfile \
        src/llmoxie/infrastructure/resources/adl_logger.py \
        src/llmoxie/infrastructure/resources/spend_logger.py
    image_sets+=(--set "litellm.image.repository=$(cluster_repository litellm),litellm.image.tag=${built_tag}")
    ;;
esac
build_image mlflow docker docker/dockerfiles/mlflow.dockerfile
image_sets+=(--set "mlflow.image.repository=$(cluster_repository mlflow),mlflow.image.tag=${built_tag}")
build_image backup . docker/dockerfiles/backup.dockerfile scripts/backup_postgres.py scripts/restore_postgres.py
image_sets+=(--set "backup.image.repository=$(cluster_repository backup),backup.image.tag=${built_tag}")

# --- 8. The namespace's configuration ----------------------------------------

current="$(kubectl get namespace "$NAMESPACE" --output 'jsonpath={.metadata.labels.llmoxie\.dev/configuration}')"
if [[ -n "$current" && "$current" != "$configuration" ]]; then
    echo "the ${NAMESPACE} namespace holds the ${current} configuration;" \
        "run \`pixi run -e llmoxie k3s-delete\` before bringing up ${configuration}" >&2
    exit 1
fi
kubectl label namespace "$NAMESPACE" "llmoxie.dev/configuration=${configuration}" --overwrite >/dev/null

# --- 9. The release --------------------------------------------------------------

if [[ -n "${LLMOXIE_PRE_INSTALL_MANIFEST:-}" ]]; then
    kubectl --namespace "$NAMESPACE" apply --filename "$LLMOXIE_PRE_INSTALL_MANIFEST"
fi
extra_values=()
if [[ -n "${LLMOXIE_EXTRA_VALUES:-}" ]]; then
    extra_values=(--values "$LLMOXIE_EXTRA_VALUES")
fi
helm upgrade --install llmoxie "${root}/charts/llmoxie" \
    --namespace "$NAMESPACE" --create-namespace \
    --values "$values_file" \
    ${extra_values[@]+"${extra_values[@]}"} \
    "${image_sets[@]}" \
    --wait --timeout 15m

kubectl --namespace "$NAMESPACE" get pods
