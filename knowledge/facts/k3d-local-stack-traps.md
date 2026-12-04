---
type: Fact
title: "Traps in the local k3d stack: first boot, image pulls, off-site DNS, inotify, arm64 emulation and Helm's --wait"
description: k3s can fail on first boot while k3d reports success; images go through a local registry on host port 5001; pods reach the off-site cluster by a CoreDNS name; nodes die below fs.inotify.max_user_instances 512; on arm64 LiteLLM with MLflow cannot start; helm --wait returns before Jobs are ready.
tags: [k3d, k3s, local-stack, kubernetes]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T07:44:32Z" }
status: stable
code_refs: ["charts/llmoxie/**", "scripts/k3s/**", "tests/cluster/**"]
---

**Status:** the stack as built in stage 1 of the Helm chart (2026-12-03): `scripts/k3s/up.sh` makes two k3d clusters, `llmoxie` (the release) and `llmoxie-offsite` (what a site keeps outside it), on k3d 5.9.0 and `rancher/k3s:v1.35.5-k3s1`. Observed on colima (macOS arm64) and on CI's amd64 Linux runners unless an item says otherwise. The November prototype's traps that no longer apply are under "Superseded".

- **First-boot failure.** In November a new cluster's k3s once logged `Shutdown request received: cloud-controller-manager exited ... configmaps "extension-apiserver-authentication" is forbidden` two seconds after starting and did so on every restart, while `k3d cluster create --wait` returned success. It looked like a race (inferred; not reproduced on demand). `up.sh` waits for `/readyz`, every node Ready and the CoreDNS and local-path rollouts, and deletes and recreates a cluster it has just created once if it is not ready. That retry has not been seen firing.
- **Images go through a local registry, not `k3d image import`.** The kubelet deletes imported images under disk pressure, and an imported image cannot be pulled back. `up.sh` runs registry `k3d-llmoxie-registry` (`registry:2.8.3`) on the shared Docker network `llmoxie-local`; the clusters pull `k3d-llmoxie-registry:5000/llmoxie-local/<name>:<tag>`, which k3d writes into `registries.yaml`.
- **The registry's host port is 5001**, set by `LLMOXIE_REGISTRY_PORT`, because macOS holds port 5000 for AirPlay.
- **The off-site cluster is reached as `offsite.llmoxie.internal`.** Docker's DNS is not visible to pods on colima, so `up.sh` reads the off-site node's IP with `docker container inspect`, writes zone `llmoxie.internal` into the ConfigMap `kube-system/coredns-custom` whenever it differs, and restarts CoreDNS so the name resolves at once.
- **A k3s node dies at kubelet start when `fs.inotify.max_user_instances` is too low** (`inotify_init: too many open files`). All k3s nodes in the Docker host or VM share the limit. Under colima it was 128 with another k3d cluster (`okf-cluster`) holding about 120; this stack alone holds about 82. 512 works. `up.sh` reads the limit through the registry container, warns below 512 and names the cause when a node dies of it; both CI jobs run `sudo sysctl -w fs.inotify.max_user_instances=512`. Under colima: `colima ssh -- sudo sysctl -w fs.inotify.max_user_instances=512`.
- **On arm64 the LiteLLM image runs under emulation, and with the MLflow callback it cannot start at all.** The image is amd64 only, so `up.sh` skips building it on arm64 and uses the published one or `LLMOXIE_LITELLM_IMAGE`. Under QEMU, importing `mlflow` crashes (exit 139: polars needs CPU features QEMU does not emulate), so a LiteLLM with `success_callback: [mlflow]` hangs at startup. Local runs therefore set `mlflow.enabled: false` through `LLMOXIE_EXTRA_VALUES`, and everything needing LiteLLM serving with MLflow, including both restore drills, is proven only in CI. An `LLMOXIE_LITELLM_IMAGE` that is an amd64-only index fails to pull on an arm64 node; the amd64 manifest's own digest works.
- **Helm 4's `--wait` returns before the CloudNativePG Cluster and the Jobs are ready**: the release reported success while the setup Job's pod was still being created. Services rely on their init containers (`wait-for-db`, `wait-for-migrations`), and the cluster tests wait for the Jobs they need (`Kube.wait_job`).
- **`pixi run -e llmoxie` sets `KUBECONFIG` to `.kube/llmoxie-k3s.yaml`** for every command in that environment (pixi.toml). Every `helm` and `kubectl` run through pixi talks to the local `llmoxie` cluster unless `--kubeconfig` names another, such as `.kube/llmoxie-offsite-k3s.yaml`.
- **After a restore drill, a plain `k3s-up` installs without the drill's values**: the restored keys Secret (`litellm.keys.existingSecret`), the recovery values and the new `backup.continuous.serverName`. The chart would then generate new LiteLLM keys, so stored models stop decrypting, and archive under the old server name. CI runs the two drills back to back on the cluster the first one rebuilt; locally, rebuild with `k3s-delete` then `k3s-up` after a drill.

## Superseded

- November's workaround for image garbage collection was `--kubelet-arg=image-gc-high-threshold=100` with images loaded by `k3d image import`, after the kubelet deleted the backup image with the Docker VM's disk at 93% (above its 85% threshold). The local registry replaced both.
- November's backup cluster was `llmoxie-backup`, reached as `k3d-llmoxie-backup-server-0:30900` through the `NodeHosts` entry k3d writes into CoreDNS, which pods could not resolve for the first minute or two. The CoreDNS block for `offsite.llmoxie.internal` replaced it.

**Sources:** scripts/k3s/up.sh; scripts/k3s/versions.env; pixi.toml; .github/workflows/ci.yml; docs/superpowers/plans/2026-12-03-llmoxie-helm-chart-stage-1-core.md (Tasks 2, 3, 5, 9, 10 and 14); docs/superpowers/specs/2026-11-12-llmoxie-helm-chart-design.md (branch `llmoxie-helm`)

# Related Concepts
- [Database backups live outside the cluster they protect](../requirements/backups-outside-the-cluster.md): The second local cluster exists because backups must live outside the main one
