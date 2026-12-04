# llmoxie Helm Chart, Stage 1 (Core) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Helm chart in `charts/llmoxie` that installs LiteLLM, MLflow,
PostgreSQL, Redis and object storage with backups on a plain Kubernetes cluster,
proven on a k3d stack in two configurations (everything bundled, and the site's
own PostgreSQL, Redis and Azure Blob) by a pytest suite and two restore drills
in CI.

**Architecture:** One chart with its own templates and a values file as the
interface. Each battery is bundled, pointed at something the site runs, or off;
every secret is read from a Kubernetes Secret that may already exist. Two k3d
clusters make the local stack: `llmoxie` runs the release and `llmoxie-offsite`
stands in for what a site keeps outside it. Chart behaviour is pinned twice:
render tests (`helm template` driven from pytest) and a suite that runs against
any kubeconfig.

**Tech Stack:** Helm 4, Kubernetes 1.35 (k3s in k3d), CloudNativePG with the
Barman Cloud plugin, Valkey, RustFS, Python 3.12, pytest, pixi.

**Spec:** `docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md`
(section "Stages", item 1). Stages 2 (edge and sign-in) and 3 (console, hub,
monitoring, packaging, compose removal) get their own plans after this one
passes its gate.

**Prototype:** branch `llmoxie-helm` (one commit, `e0cccc4`) is read with
`git show llmoxie-helm:<path>`, never checked out or merged. Tasks name the
files worth porting.

## Global Constraints

From the spec; every task's requirements include these.

- One release in one namespace. The chart renders no cluster-wide object and no
  CRD.
- No template branches on which cloud it is on, and no value is named `provider`
  or `cloud`.
- Every secret is read from a Kubernetes Secret and accepts one that already
  exists. Nothing required depends on Helm's `lookup`. `secrets.generate: true`
  is for the local and CI stacks only.
- Values a site extends are maps, not lists (models, extra secrets, databases).
- Every Job is safe to re-run.
- Every pod sets resource requests and limits, runs as non-root with
  `allowPrivilegeEscalation: false` and all capabilities dropped, and sets
  `enableServiceLinks: false`. A piece with more than one replica gets a
  PodDisruptionBudget.
- The chart never calls a cloud API.
- The LiteLLM salt key never changes. Keys are generated only under
  `secrets.generate`.
- Database names are values. Defaults: `litellm_db`, `mlflow_db`, `keycloak_db`,
  `console_db`, `okf_hub`.
- The request logger writes the same record, the same redaction and the key
  `logs/<yyyy>/<mm>/<dd>/<request_id>.json` on both storage protocols.
- Backups go to a destination configured apart from application storage. With
  backups on and no destination the chart refuses to render, and it refuses its
  own bundled store.
- The `pg_dump` client's major version equals the server's. The backup image
  offers 16 and 17.
- Bundled PostgreSQL is version 17, three instances by default, one locally.
- `llmoxie infra` and the Container Apps program keep working unchanged.
  `adl_logger.py` must still work when Azure mounts it with only
  `AZURE_STORAGE_CONNECTION_STRING` set.
- Repository rules (`AGENTS.md`): pixi only; run
  `pixi run -e llmoxie okf search --for-path <file>` before the first edit to an
  existing file; commit with the `commit` skill and its `Assisted-by:` trailer;
  finish every task with `pixi run -e llmoxie verify`; never touch live
  infrastructure. Every `helm`, `kubectl` and `k3d` command runs through
  `pixi run -e llmoxie`, whose `KUBECONFIG` points at `.kube/llmoxie-k3s.yaml`.
- Gates run in CI on amd64. On an arm64 laptop the LiteLLM image is the
  published amd64 one under emulation, so tests that need the image built from
  this branch are proven by the CI jobs.

### Pinned versions

| Piece                      | Pin                                                                                                                               |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| Helm                       | conda-forge `kubernetes-helm 4.3.*`                                                                                               |
| kubectl                    | conda-forge `kubernetes-client 1.37.*`                                                                                            |
| k3d                        | `v5.9.0` binary, checksum-verified (not on conda-forge; conda-forge `k3d` is an unrelated library)                                |
| k3s                        | `rancher/k3s:v1.35.5-k3s1`                                                                                                        |
| CloudNativePG operator     | `1.30.2` (chart `cloudnative-pg` `0.29.2`)                                                                                        |
| Barman Cloud plugin        | `v0.16.0` (chart `plugin-barman-cloud` `0.9.0`), in the operator's namespace                                                      |
| cert-manager               | the current stable chart on the day Task 3 runs, written to `scripts/k3s/versions.env`                                            |
| PostgreSQL operand         | `ghcr.io/cloudnative-pg/postgresql:17.12-standard-trixie@sha256:1c5cf41945f978ab5d0147b48f73f5b39baa06c6c7e369726a25645c69db834f` |
| Valkey                     | `docker.io/valkey/valkey:9.2.1`, digest resolved in Task 8                                                                        |
| RustFS                     | `docker.io/rustfs/rustfs:1.0.7`, digest resolved in Task 7                                                                        |
| MLflow, LiteLLM fork       | unchanged from `docker/dockerfiles/`                                                                                              |
| Off-site stand-ins (local) | `postgres:16.16`, `mcr.microsoft.com/azure-storage/azurite:3.38.0`, the Valkey and RustFS pins above                              |

Resolve a digest with
`docker buildx imagetools inspect <ref> --format '{{.Manifest.Digest}}'` (the
multi-arch index digest).

## Decisions this plan makes

The spec leaves these to the builder. Each can be overturned in review.

- **Migrations:** a plain Job, named with a hash of its own spec, runs
  `python litellm/proxy/prisma_migration.py`. Replicas run with
  `DISABLE_SCHEMA_UPDATE=true` and an init container that waits until every
  migration shipped in the image is recorded as finished. No hooks: a
  post-install hook deadlocks `helm install --wait`, and a pre-install hook runs
  before the bundled database exists.
- **CloudNativePG backups use the Barman Cloud plugin.** The in-tree
  `barmanObjectStore` is deprecated and removed in operator 1.32. The plugin and
  cert-manager join the prerequisites.
- **One setup Job for both PostgreSQL modes** creates missing databases and
  logins. The bundled Cluster leaves `bootstrap.initdb` at the operator's
  defaults.
- **The logger keeps the file name `adl_logger.py`** and the callback path
  `adl_logger.proxy_handler_instance`, because deployed LiteLLM configs name it.
  It writes S3 when `LLMOXIE_LOG_BUCKET` is set and Azure Blob otherwise.
- **The loggers are copied into the LiteLLM image** at `/app/llmoxie/`, and the
  chart mounts `config.yaml` beside them, because LiteLLM loads callback modules
  only from the config file's directory.
- **Images reach the local cluster through a k3d registry,** not
  `k3d image import`: the kubelet deletes imported images under disk pressure.
- **The off-site cluster is reached by a name the script writes into CoreDNS**
  (`offsite.llmoxie.internal`), because Docker's DNS is not visible to pods on
  colima.
- **The cluster suite is opt-in by environment variable**
  (`LLMOXIE_CLUSTER_TESTS=1`) and reaches services by `kubectl port-forward`, so
  it runs unchanged against AKS in project 3.
- **Drills run on every pull request** in the bundled CI job.
- **Login passwords must be URL-safe** (`A-Z a-z 0-9 . _ ~ -`): the chart
  composes database URLs from Secret keys and cannot percent-encode. The setup
  Job refuses anything else.
- **`postgres.external.caBundle` is a value, not a Secret key,** because a
  template cannot see whether the Secret holds `ca.crt`.

## Deferred, and where it lands

- Edge, TLS, Keycloak, login gates, network policy, held-equal tests: stage 2.
- Console, hub, mail, monitoring, the three later databases' setup, OCI
  publishing, digest pins for the images this repository builds (they do not
  exist until this branch merges), docs-site pages, compose removal: stage 3.
- `bugs/failed-pg-dump-can-consume-retention` in project memory is not fixed
  here.

## Review Focus

- **A login password with a character that breaks a URL** (`@`, `/`, `:`, `%`):
  the setup Job stops and names the Secret; no service starts on a mangled URL.
  Test in Task 5.
- **The object store is down when LiteLLM starts (S3 mode):** the proxy starts
  and serves; the logger logs the failure. Test in Task 6.
- **A failed migration during an upgrade:** the replicas already serving keep
  serving. Test in Task 9.
- **The site's server is a PostgreSQL major the backup image lacks** (15, 18):
  the backup exits non-zero naming the supported majors before it writes
  anything. Test in Task 11.
- **A restore that archives under the source's server name:** the chart refuses
  to render, instead of a cluster stuck at "Setting up primary". Test in
  Task 12.

## Shared interfaces

Every task reads this section. A task's own **Interfaces** block lists only what
it adds.

### Values

```yaml
nameOverride: ""
fullnameOverride: ""
secrets:
  generate: false # local and CI only
litellm:
  image:
    {
      repository: ghcr.io/uw-ssec/llmoxie-litellm,
      tag: main,
      digest: "",
      pullPolicy: IfNotPresent,
    }
  replicas: 2
  keys: { existingSecret: "", noSaltKey: false } # keys: master-key, salt-key
  models: {} # <id>: { modelName: <defaults to id>, params: {...}, modelInfo: {...} }
  envFromSecrets: {} # <id>: { secretName: <name> }
  requestTimeout: 600
  logLevel: INFO
  database: { maxConnections: 40 } # across all replicas
  resources: {} # filled with real defaults
mlflow:
  enabled: true
  image:
    {
      repository: ghcr.io/uw-ssec/llmoxie-mlflow,
      tag: main,
      digest: "",
      pullPolicy: IfNotPresent,
    }
  experimentName: Default
  extraAllowedHosts: {} # <id>: <host pattern>
  resources: {}
postgres:
  mode: bundled # bundled | external
  databases:
    {
      litellm: litellm_db,
      mlflow: mlflow_db,
      keycloak: keycloak_db,
      console: console_db,
      knowledgeHub: okf_hub,
    }
  logins: # keys: username, password
    litellm: { existingSecret: "" }
    mlflow: { existingSecret: "" }
  setupJob: { enabled: true }
  bundled:
    instances: 3
    imageName: <the operand pin>
    storage: { size: 20Gi, storageClass: "" }
    resources: {}
    recovery: { enabled: false, sourceServerName: "", targetTime: "" }
  external:
    existingSecret: "" # keys: host, port, username, password, sslmode, optional ca.crt
    caBundle: false # true: mount ca.crt and verify against it
    sharedLogin: false # true: every service uses the admin login
redis:
  mode: bundled # bundled | external | disabled
  bundled: { image: { ... }, existingSecret: "", resources: {} } # key: redis-password
  external:
    {
      host: "",
      port: 6379,
      existingSecret: "",
      tls: false,
      hashTagGrouping: false,
    }
objectStorage:
  mode: bundled # bundled | s3 | azureBlob
  buckets: { mlflow: mlflow, requestLogs: litellm-logs }
  bundled:
    {
      image: { ... },
      existingSecret: "",
      storage: { size: 20Gi, storageClass: "" },
      resources: {},
    }
  s3: { endpoint: "", region: us-east-1, existingSecret: "" } # keys: access-key, secret-key
  azureBlob: {
      existingSecret: "",
      accountName: "",
      endpointSuffix: core.windows.net,
    } # key: connection-string
backup:
  enabled: true
  image:
    {
      repository: ghcr.io/uw-ssec/llmoxie-backup,
      tag: main,
      digest: "",
      pullPolicy: IfNotPresent,
    }
  destination:
    protocol: "" # s3 | azureBlob
    existingSecret: "" # s3: access-key, secret-key; azureBlob: connection-string
    s3: { endpoint: "", region: us-east-1, bucket: "" }
    azureBlob:
      { container: "", accountName: "", endpointSuffix: core.windows.net }
  continuous: { retention: 30d, schedule: "0 0 2 * * *", serverName: "" } # bundled PostgreSQL only
  pgDump:
    enabled: null # null: on with external PostgreSQL, off with bundled
    schedule: "0 2 * * *"
    keepLastN: 7
    restore: { enabled: false, database: litellm, dumpKey: "" }
```

### Object names

`<fullname>` is the release name unless overridden.

| Object                           | Name                                                                    |
| -------------------------------- | ----------------------------------------------------------------------- |
| LiteLLM Deployment, Service, PDB | `<fullname>-litellm` (port 4000)                                        |
| LiteLLM config ConfigMap         | `<fullname>-litellm-config`                                             |
| Migration Job                    | `<fullname>-litellm-migrations-<hash>`                                  |
| MLflow Deployment, Service       | `<fullname>-mlflow` (port 8080)                                         |
| CloudNativePG Cluster            | `<fullname>-postgres` (service `<fullname>-postgres-rw`)                |
| Setup Job                        | `<fullname>-postgres-setup-<hash>`                                      |
| Valkey Deployment, Service       | `<fullname>-redis` (port 6379)                                          |
| RustFS StatefulSet, Service      | `<fullname>-object-storage` (port 9000)                                 |
| Scripts ConfigMap                | `<fullname>-scripts`, mounted at `/opt/llmoxie`                         |
| ObjectStore, ScheduledBackup     | `<fullname>-backup`                                                     |
| `pg_dump` CronJob, restore Job   | `<fullname>-pgdump-<service>`, `<fullname>-pgdump-restore`              |
| Generated Secrets                | `<fullname>-litellm-keys`, `-db-<service>`, `-redis`, `-object-storage` |

### Template helpers

| Helper                                           | Yields                                                                                                                                                   |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `llmoxie.fullname`, `.labels`, `.selectorLabels` | names and the `app.kubernetes.io/*` labels; the last two take `(list $ "<component>")`                                                                   |
| `llmoxie.image`                                  | `repository:tag@digest` from an image block (digest omitted when empty)                                                                                  |
| `llmoxie.containerSecurityContext`               | the security context every container uses                                                                                                                |
| `llmoxie.jobName`                                | `(list $ "<base>" <spec string>)` → `<fullname>-<base>-<8 hex of sha256>`                                                                                |
| `llmoxie.secret.name`                            | `(list $ <existingSecret> "<suffix>" "<values path>")` → the Secret name; fails naming the path when neither is available                                |
| `llmoxie.postgres.env`                           | `(list $ "<service>" \| "admin")` → `PGHOST PGPORT PGUSER PGPASSWORD PGSSLMODE PGDATABASE`, and `PGSSLROOTCERT` with a CA                                |
| `llmoxie.postgres.url`                           | `(list $ "<service>")` → `postgresql://$(PGUSER):$(PGPASSWORD)@$(PGHOST):$(PGPORT)/<db>?sslmode=…[&sslrootcert=…]`                                       |
| `llmoxie.postgres.waitInit`                      | `(list $ "<service>" <image block>)` → an init container running `wait_for_db.py`                                                                        |
| `llmoxie.objectStorage.protocol`                 | `s3` or `azureBlob`                                                                                                                                      |
| `llmoxie.objectStorage.env`                      | S3: `AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION`, and `AWS_ENDPOINT_URL` only with an endpoint. Azure: `AZURE_STORAGE_CONNECTION_STRING` |
| `llmoxie.objectStorage.ensureInit`               | `(list $ "<bucket>" <image block>)` → an init container running `ensure_bucket.py`                                                                       |
| `llmoxie.redis.env`                              | `REDIS_HOST REDIS_PORT REDIS_PASSWORD`, and `REDIS_SSL=true` with TLS                                                                                    |
| `llmoxie.backup.env`                             | the same shape as `objectStorage.env`, from `backup.destination`, plus `BACKUP_DESTINATION`                                                              |
| `llmoxie.validate`                               | every cross-field `fail`; included once from `templates/validate.yaml`                                                                                   |

One LiteLLM database URL serves every consumer: the pinned fork rewrites libpq's
`sslmode=verify-full` and `sslrootcert` into Prisma's parameters itself
(`translate_libpq_ssl_params` in `litellm/proxy/db/db_url_settings.py`).

### Test harness

`tests/chart/helm.py` (render tests; run by plain `pytest tests/`):

```python
CHART: Path
API_VERSIONS: tuple[str, ...]   # the three CRD kinds below
LOCAL: dict        # secrets.generate true, backup off
PRODUCTION: dict   # every existingSecret named, an S3 backup destination set
MODE_MATRIX: list[pytest.param]  # grows with each chart task
def render(values: dict | None = None, *, base: dict = LOCAL, api_versions=API_VERSIONS) -> list[dict]
def render_error(values: dict | None = None, **kw) -> str  # stderr; asserts a non-zero exit
def find(docs: list[dict], kind: str, name: str) -> dict   # name without the release prefix
def pod_specs(docs: list[dict]) -> Iterator[tuple[str, dict]]  # Deployment, StatefulSet, Job, CronJob
def env_of(container: dict) -> dict[str, dict | str]
```

`render` runs
`helm template llmoxie charts/llmoxie -n llmoxie --kube-version 1.35.0 -f <tmp values> -a <each api version>`.
`API_VERSIONS` is `postgresql.cnpg.io/v1/Cluster`,
`postgresql.cnpg.io/v1/ScheduledBackup`, `barmancloud.cnpg.io/v1/ObjectStore`.

`tests/cluster/conftest.py` (the kubeconfig suite): every test is skipped unless
`LLMOXIE_CLUSTER_TESTS=1`, and tests under `drills/` also need
`LLMOXIE_CLUSTER_DRILLS=1`. Release and namespace come from `LLMOXIE_RELEASE`
and `LLMOXIE_NAMESPACE` (default `llmoxie` for both); the cluster comes from
`KUBECONFIG`.

```python
class Kube:
    def run(self, *args: str, input: str | None = None, check: bool = True) -> str  # kubectl -n <ns>
    def json(self, *args: str) -> dict
    def secret(self, name: str, key: str) -> str
    def exec_python(self, workload: str, code: str, env: dict[str, str] | None = None) -> str
    def run_once(self, image: str, command: list[str], env: dict[str, str]) -> str  # a pod that runs and is removed
    def port_forward(self, service: str, port: int) -> ContextManager[str]  # yields http://127.0.0.1:<port>
    def wait_job(self, name: str, timeout: int = 600) -> None  # fails fast on a failed Job, printing its log
class Store:  # runs inside the LiteLLM pod, with that pod's own libraries
    def list(self, bucket: str, prefix: str = "") -> list[str]
    def read(self, bucket: str, key: str) -> bytes
# session fixtures
kube: Kube; values: dict  # `helm get values --all -o json`
fullname: str; litellm_url: str; mlflow_url: str; master_key: str
storage: Store            # application storage, either protocol
backup_store: Store       # the backup destination, either protocol
def chat(key: str, model: str, url: str | None = None) -> requests.Response  # url defaults to litellm_url
```

---

### Task 1: Record the decisions in project memory

The spec's "Project memory" section makes this the first task.

**Files:**

- Create (through `okf` only):
  `knowledge/decisions/rustfs-bundled-object-store.md`,
  `knowledge/decisions/litellm-keys-in-site-secret-store.md`,
  `knowledge/requirements/backups-outside-the-cluster.md`,
  `knowledge/facts/litellm-restore-drill-results.md`,
  `knowledge/facts/k3d-local-stack-traps.md`,
  `knowledge/decisions/helm-chart-design-2026-12-03.md`

- [ ] **Step 1: Read the five November concepts.**
      `git show llmoxie-helm:knowledge/<area>/<slug>.md` for each. Search first
      (`okf search "<slug words>"`) and confirm none exists on this branch.
- [ ] **Step 2: Re-create each with `okf create`,** keeping its id, type, title
      and tags, with `--actor claude-code:<model>`. Bodies are the November text
      with these changes:
  - `rustfs-bundled-object-store`: move "the chart speaks S3 only" and "the AKS
    install runs RustFS" into a "Superseded" section dated 2026-12-03; state
    that Azure Blob is a second protocol for sites with their own storage and
    the AKS install keeps its storage account.
  - `litellm-keys-in-site-secret-store`: add the exception that an install with
    no salt key is accepted when the operator says so explicitly (#200).
  - `backups-outside-the-cluster`: the engine is now settled (CloudNativePG
    continuous backup plus an optional `pg_dump` job).
  - Both facts: keep the observation dates and versions as written.
- [ ] **Step 3: Set the frontmatter fields the CLI cannot.**
      `governance: constraint` on `litellm-keys-in-site-secret-store` and
      `backups-outside-the-cluster`; `code_refs` on all five pointing at
      `charts/llmoxie/**` and `scripts/k3s/**`.
- [ ] **Step 4: Create `decisions/helm-chart-design-2026-12-03`** (Decision):
      the ten maintainer decisions from the spec's "Decided by the maintainer on
      2026-12-03" list, one line each, with the spec as its source and
      `okf relate` links to the five concepts above.
- [ ] **Step 5: Validate.** Run `pixi run -e llmoxie okf-validate`. Expected:
      exit 0.
- [ ] **Step 6: Commit**
      (`docs: record the Helm chart decisions in project memory`).

### Task 2: Tooling, chart skeleton and the render harness

**Files:**

- Modify: `pixi.toml` (new feature `k8s` in the `llmoxie` and `llmaven`
  environments), `pixi.lock`, `.pre-commit-config.yaml`, `.gitignore`
- Create: `scripts/k3s/install_k3d.sh`, `charts/llmoxie/Chart.yaml`,
  `charts/llmoxie/values.yaml`, `charts/llmoxie/values.schema.json`,
  `charts/llmoxie/templates/_helpers.tpl`,
  `charts/llmoxie/templates/_validate.tpl`,
  `charts/llmoxie/templates/validate.yaml`, `tests/chart/__init__.py`,
  `tests/chart/helm.py`, `tests/chart/test_skeleton.py`,
  `tests/chart/test_workload_rules.py`

**Interfaces:**

- Produces: the `tests/chart/helm.py` harness; helpers `llmoxie.fullname`,
  `llmoxie.labels`, `llmoxie.selectorLabels`, `llmoxie.image`,
  `llmoxie.containerSecurityContext`, `llmoxie.jobName`, `llmoxie.validate`;
  pixi tasks `install-k3d` and `chart-lint`.

- [ ] **Step 1: Add the tools.** In `pixi.toml` add feature `k8s` with
      `kubernetes-helm = "4.3.*"` and `kubernetes-client = "1.37.*"`, activation
      env `KUBECONFIG = "$PIXI_PROJECT_ROOT/.kube/llmoxie-k3s.yaml"`, and tasks
      `install-k3d = "bash scripts/k3s/install_k3d.sh"` and
      `chart-lint = "helm lint charts/llmoxie --strict"`. Port `install_k3d.sh`
      from the prototype unchanged (it pins `v5.9.0` with checksums for
      darwin-arm64 and linux-amd64). Run `pixi install -e llmoxie`, then
      `git diff --stat pixi.lock` and confirm `pulumi` and `pulumi-azure-native`
      did not move (`facts/pixi-channel-change-resolves-all-envs`).
- [ ] **Step 2: Keep the hooks off Helm templates.** In
      `.pre-commit-config.yaml` exclude `^charts/.*/templates/` from
      `check-yaml` and `prettier`. In `.gitignore` add `charts/*/charts/` and
      `charts/*.tgz`.
- [ ] **Step 3: Write the failing tests.**

```python
# tests/chart/test_skeleton.py
def test_chart_lints():
    subprocess.run(["helm", "lint", str(CHART), "--strict"], check=True)

def test_local_base_renders():
    render()  # LOCAL

def test_schema_rejects_an_unknown_key():
    assert "nonsense" in render_error({"nonsense": 1})

@pytest.mark.parametrize("path", ["postgres.mode", "redis.mode", "objectStorage.mode"])
def test_schema_rejects_an_unknown_mode(path): ...  # value "azure" → error names the path

def test_no_value_names_a_cloud():
    keys = set(walk_keys(yaml.safe_load((CHART / "values.yaml").read_text())))
    assert not keys & {"provider", "cloud"}

# tests/chart/test_workload_rules.py
CLUSTER_SCOPED = {"ClusterRole", "ClusterRoleBinding", "CustomResourceDefinition",
                  "Namespace", "StorageClass", "PersistentVolume"}
ROOT_EXCEPTIONS: set[tuple[str, str]] = set()  # (workload, container); each needs a comment naming the image limit

@pytest.mark.parametrize("values", MODE_MATRIX)
def test_every_pod_meets_the_workload_rules(values):
    for name, spec in pod_specs(render(values)):
        assert spec["enableServiceLinks"] is False, name
        for c in [*spec.get("initContainers", []), *spec["containers"]]:
            assert c["resources"]["requests"] and c["resources"]["limits"], (name, c["name"])
            sc = c["securityContext"]
            assert sc["allowPrivilegeEscalation"] is False
            assert sc["capabilities"]["drop"] == ["ALL"]
            assert sc["runAsNonRoot"] is True or (name, c["name"]) in ROOT_EXCEPTIONS

@pytest.mark.parametrize("values", MODE_MATRIX)
def test_nothing_cluster_wide_and_everything_in_the_namespace(values):
    for doc in render(values):
        assert doc["kind"] not in CLUSTER_SCOPED
        assert doc["metadata"].get("namespace", "llmoxie") == "llmoxie"

@pytest.mark.parametrize("values", MODE_MATRIX)
def test_no_hooks(values):  # no annotation key starts with helm.sh/hook or argocd.argoproj.io/hook

def test_production_render_is_deterministic():
    assert render(base=PRODUCTION) == render(base=PRODUCTION)
```

- [ ] **Step 4: Run them.** `pixi run -e llmoxie pytest tests/chart -v`.
      Expected: FAIL, the chart does not exist.
- [ ] **Step 5: Write the skeleton.** `Chart.yaml`: `apiVersion: v2`,
      `name: llmoxie`, `type: application`, `version: 0.0.0`,
      `kubeVersion: ">=1.29.0-0"`. `values.yaml` holds the Values block above
      with real resource defaults. `values.schema.json` is draft 2020-12,
      self-contained (no remote `$ref`), with `additionalProperties: false` on
      every object except the site-extended maps, and enums for the three modes
      and `backup.destination.protocol`. `MODE_MATRIX` starts as `LOCAL` and
      `PRODUCTION`.
- [ ] **Step 6: Run the tests and the gate.** `pytest tests/chart -v` then
      `pixi run -e llmoxie verify`. Expected: PASS.
- [ ] **Step 7: Commit** (`feat: add the Helm chart skeleton and render tests`).

### Task 3: The local stack and its CI job

Port the mechanics of `git show llmoxie-helm:scripts/k3s/up.sh`; the changes are
listed in Step 3.

**Files:**

- Create: `scripts/k3s/up.sh`, `scripts/k3s/versions.env`,
  `scripts/k3s/k3d-llmoxie.yaml`, `scripts/k3s/k3d-offsite.yaml`,
  `scripts/k3s/offsite/backup-store.yaml`,
  `charts/llmoxie/ci/bundled-values.yaml`, `tests/cluster/__init__.py`,
  `tests/cluster/conftest.py`, `tests/cluster/test_stack.py`
- Modify: `pixi.toml` (tasks), `.github/workflows/ci.yml`, `AGENTS.md`
  (non-negotiable 8 gains `pixi run -e llmoxie k3s-delete`)

**Interfaces:**

- Produces: `scripts/k3s/up.sh [bundled|site]`; env hooks `LLMOXIE_EXTRA_VALUES`
  (a values file added last) and `LLMOXIE_PRE_INSTALL_MANIFEST` (applied to the
  namespace before the install), both used by the drills; pixi tasks `k3s-up`,
  `k3s-test` (`pytest tests/cluster -v` with `LLMOXIE_CLUSTER_TESTS=1`),
  `k3s-stop`, `k3s-delete`; the `tests/cluster/conftest.py` fixtures `kube`,
  `values`, `fullname`; CI job `k3s-bundled`.
- Off-site addresses, all on `offsite.llmoxie.internal`: backup store `:30900`,
  and (Task 13) PostgreSQL `:30432`, Azurite `:31000`, Redis `:30379`.

- [ ] **Step 1: Write the failing tests.**

```python
# tests/cluster/test_stack.py
def test_nodes_are_ready(kube): ...            # every node Ready
def test_prerequisites_are_installed(kube):    # the three CRDs in API_VERSIONS exist
def test_bundled_traefik_is_off(kube):         # no traefik Deployment in kube-system
def test_pods_reach_the_offsite_cluster(kube): # run_once resolves offsite.llmoxie.internal and connects to :30900
def test_release_is_installed(values):         # helm get values succeeds
```

- [ ] **Step 2: Run them.** `LLMOXIE_CLUSTER_TESTS=1 pytest tests/cluster -v`.
      Expected: FAIL, no cluster.
- [ ] **Step 3: Write `up.sh`.** In order:
  1. Docker network `llmoxie-local`; a k3d registry `k3d-llmoxie-registry` on
     port 5000 that both clusters use.
  2. Clusters `llmoxie` and `llmoxie-offsite` from the two config files: one
     server, the pinned k3s image, `--disable=traefik` on both, the shared
     network, `updateDefaultKubeconfig: false`. Kubeconfigs are written with
     `k3d kubeconfig get <name>` into `.kube/llmoxie-k3s.yaml` and
     `.kube/llmoxie-offsite-k3s.yaml`, mode 600.
  3. After each create, wait on `kubectl get --raw /readyz`,
     `kubectl wait --for=condition=Ready node --all`, and the CoreDNS and
     local-path rollouts; if the node never becomes Ready, delete and create
     once more (the first-boot trap in `facts/k3d-local-stack-traps`).
  4. Read the IP of `k3d-llmoxie-offsite-server-0` with `docker inspect` and
     write it into the `coredns-custom` ConfigMap of the main cluster as the
     zone `llmoxie.internal` with host `offsite.llmoxie.internal`. Rewrite it on
     every run: the IP changes when the cluster restarts.
  5. Prerequisites in the main cluster, at the versions in `versions.env`:
     cert-manager, the `cloudnative-pg` chart and the `plugin-barman-cloud`
     chart (both in `cnpg-system`).
  6. Off-site: namespace `offsite`, a generated key Secret, and
     `offsite/backup-store.yaml` (RustFS at the Task 7 settings, NodePort
     30900). Copy the keys into the main cluster as Secret
     `llmoxie-backup-destination` (`access-key`, `secret-key`).
  7. Build each image whose Dockerfile this repository owns, tag it with the
     first 12 hex of a sha256 over its inputs, and push it to the registry when
     that tag is absent. On an arm64 host skip the LiteLLM build and use
     `${LLMOXIE_LITELLM_IMAGE:-ghcr.io/uw-ssec/llmoxie-litellm:main}`.
  8. Label the namespace `llmoxie.dev/configuration=<bundled|site>`; if it
     already carries the other value, exit 1 saying to run `k3s-delete` first.
  9. Apply `LLMOXIE_PRE_INSTALL_MANIFEST` if set, then
     `helm upgrade --install llmoxie charts/llmoxie -n llmoxie --create-namespace -f charts/llmoxie/ci/<configuration>-values.yaml [-f $LLMOXIE_EXTRA_VALUES] --set <image overrides> --wait --timeout 15m`.
- [ ] **Step 4: Write `ci/bundled-values.yaml`:** `secrets.generate: true`, one
      PostgreSQL instance, small volumes, and `backup.enabled: false` until Task
      12 turns it on.
- [ ] **Step 5: Bring it up and run the tests.**
      `pixi run -e llmoxie k3s-up && pixi run -e llmoxie k3s-test`. Expected:
      PASS.
- [ ] **Step 6: Add the CI job** `k3s-bundled` to `ci.yml`, shaped like
      `console-e2e`: same runner and pinned actions, 60 minutes, steps
      `install-k3d`, `k3s-up`, `k3s-test`; on failure print
      `kubectl get pods -A`, events and the logs of every pod in `llmoxie`;
      always `k3s-delete`. Add it to the `summary` job's `needs`.
- [ ] **Step 7: Gate and commit**
      (`feat: add the k3d local stack and its CI job`). The job must pass on the
      pushed branch before Task 9 starts.

### Task 4: Secrets and validation

**Files:**

- Create: `charts/llmoxie/templates/_secrets.tpl`,
  `charts/llmoxie/templates/secrets.yaml`, `tests/chart/test_secrets.py`
- Modify: `charts/llmoxie/templates/_validate.tpl`, `tests/chart/helm.py`

**Interfaces:**

- Produces: `llmoxie.secret.name`; `REQUIRED_SECRETS` in `tests/chart/helm.py`,
  a list of `(values path, values that make it required)` to which every later
  task appends its own Secrets.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("path,needs", REQUIRED_SECRETS)
def test_a_missing_secret_stops_the_render_and_is_named(path, needs):
    values = without(merge(PRODUCTION, needs), path)  # generation off
    err = render_error(values, base={})
    assert path in err and "secrets.generate" in err


def test_generation_creates_the_litellm_keys_and_keeps_them():
    s = find(render(), "Secret", "litellm-keys")
    assert set(s["data"]) == {"master-key", "salt-key"}
    assert s["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
    assert b64decode(s["data"]["master-key"]).startswith(b"sk-")


def test_no_salt_key_when_the_operator_says_so():
    s = find(
        render({"litellm": {"keys": {"noSaltKey": True}}}), "Secret", "litellm-keys"
    )
    assert set(s["data"]) == {"master-key"}


def test_an_existing_secret_is_never_rendered():
    assert not [d for d in render(base=PRODUCTION) if d["kind"] == "Secret"]
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** `llmoxie.secret.name` returns the existing name;
      else `<fullname>-<suffix>` under `secrets.generate`; else fails with
      `Secret for <path> is not set: set <path>.existingSecret, or secrets.generate=true (local and CI only)`.
      Generated values come from `lookup` first and `randAlphaNum` second, so
      they survive upgrades; the master key is `sk-` plus 48 characters.
      `REQUIRED_SECRETS` starts with `litellm.keys`.
- [ ] **Step 4: Run tests and gate, then commit**
      (`feat: read every chart secret from a Secret that may already exist`).

### Task 5: PostgreSQL

**Files:**

- Create: `charts/llmoxie/templates/_postgres.tpl`,
  `charts/llmoxie/templates/postgres/cluster.yaml`,
  `charts/llmoxie/templates/postgres/setup-job.yaml`,
  `charts/llmoxie/templates/scripts-configmap.yaml`,
  `charts/llmoxie/files/db_setup.sh`, `charts/llmoxie/files/wait_for_db.py`,
  `tests/chart/test_postgres.py`, `tests/chart/test_db_setup_script.py`,
  `tests/cluster/test_postgres.py`
- Modify: `_validate.tpl`, `tests/chart/helm.py` (matrix and required Secrets)

**Interfaces:**

- Produces: `llmoxie.postgres.env`, `.url`, `.waitInit`; the scripts ConfigMap.
- `db_setup.sh` reads `SERVICES` (space-separated), and per service `S` in upper
  case: `DB_<S>_NAME`, `LOGIN_<S>_USERNAME`, `LOGIN_<S>_PASSWORD`,
  `LOGIN_<S>_SECRET` (the Secret's name, for messages); `CREATE_LOGINS`
  (`true`/`false`); and the admin `PG*` variables. It runs in the backup image
  (it has `psql`).
- `wait_for_db.py` reads the service `PG*` variables, imports `psycopg` or falls
  back to `psycopg2`, and returns when a login to `PGDATABASE` succeeds.

- [ ] **Step 1: Write the failing render tests.**

```python
def test_bundled_cluster():
    c = find(render(), "Cluster", "postgres")
    assert c["spec"]["imageName"].endswith("@sha256:1c5cf41945f978ab5d0147b48f73f5b39baa06c6c7e369726a25645c69db834f")
    assert c["spec"]["enableSuperuserAccess"] is True
    assert find(render(base=PRODUCTION), "Cluster", "postgres")["spec"]["instances"] == 3

def test_bundled_without_the_operator_names_the_prerequisite():
    err = render_error(api_versions=())
    assert "CloudNativePG" in err and "postgresql.cnpg.io/v1" in err

def test_external_renders_no_cluster_and_reads_the_secret():
    docs = render(EXTERNAL_PG)
    assert not [d for d in docs if d["kind"] == "Cluster"]
    env = env_of(setup_job(docs)["containers"][0])
    for var, key in {"PGHOST": "host", "PGPORT": "port", "PGUSER": "username",
                     "PGPASSWORD": "password", "PGSSLMODE": "sslmode"}.items():
        assert env[var]["secretKeyRef"] == {"name": "site-postgres", "key": key}

def test_ca_bundle_is_mounted_and_named_in_the_url():  # caBundle true → ca.crt mount, PGSSLROOTCERT, sslrootcert in .url

def test_setup_job_covers_only_enabled_services():
    assert env_of(...)["SERVICES"] == "litellm mlflow"
    assert env_of(setup_job(render({"mlflow": {"enabled": False}}))...)["SERVICES"] == "litellm"

def test_shared_login():   # CREATE_LOGINS false; a service's PGUSER comes from the admin Secret
def test_setup_job_off_requires_every_login_secret():  # error names postgres.logins.litellm
def test_database_names_are_values():  # databases.litellm=llm → DB_LITELLM_NAME "llm"
def test_setup_job_name_changes_with_its_spec():  # different databases → different name
```

- [ ] **Step 2: Write the failing script test** (the first Review Focus line).

```python
# tests/chart/test_db_setup_script.py: runs the script under bash with a stub `psql` first on PATH
@pytest.mark.parametrize("password", ["p@ss", "a/b", "a:b", "100%", "sp ace"])
def test_a_password_that_breaks_a_url_stops_the_job(password, stub_psql):
    r = run_setup(LOGIN_LITELLM_PASSWORD=password, LOGIN_LITELLM_SECRET="llmoxie-db-litellm")
    assert r.returncode == 1
    assert "llmoxie-db-litellm" in r.stderr and "A-Z a-z 0-9 . _ ~ -" in r.stderr
    assert not stub_psql.calls

def test_shared_login_creates_no_roles(stub_psql):  # CREATE_LOGINS=false → no CREATE ROLE / ALTER ROLE in any call
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.** The Job waits for the server, then for each service
      creates the role if missing and sets its password every run, creates the
      database if missing with that owner, and revokes `CONNECT` from `PUBLIC`
      (the patterns in `docker/create_service_dbs.sql` and
      `services/console/db_setup.py`). Bundled mode: host
      `<fullname>-postgres-rw`, port 5432, `sslmode=require`, admin from the
      operator's `<fullname>-postgres-superuser` Secret. Append `EXTERNAL_PG` to
      `MODE_MATRIX` and the PostgreSQL Secrets to `REQUIRED_SECRETS`.
- [ ] **Step 5: Write the cluster tests, then run the stack.**

```python
# tests/cluster/test_postgres.py
def test_each_login_reaches_only_its_own_database(kube, values): ...
def test_the_setup_job_can_run_again(kube):  # delete the Job, `helm upgrade` recreates it, it completes
```

Then run `pixi run -e llmoxie k3s-up && pixi run -e llmoxie k3s-test`. Expected:
PASS.

- [ ] **Step 6: Gate and commit**
      (`feat: chart PostgreSQL, bundled or the site's own`).

### Task 6: One request logger, in the LiteLLM image

**Files:**

- Modify: `src/llmoxie/infrastructure/resources/adl_logger.py`,
  `tests/infrastructure/test_adl_logger.py`,
  `docker/dockerfiles/litellm.dockerfile`, `docker/docker-compose.yml` (the
  `litellm` build context), `.github/workflows/build-services.yml` (context `.`
  and the two logger paths as triggers),
  `tests/infrastructure/test_litellm_image.py`
- Create: `.dockerignore`

**Interfaces:**

- Produces: the image holds `/app/llmoxie/adl_logger.py` and
  `/app/llmoxie/spend_logger.py`. The logger writes to S3 when
  `LLMOXIE_LOG_BUCKET` is set (boto3 with the standard `AWS_*` variables and
  `AWS_ENDPOINT_URL`), and to Azure Blob otherwise
  (`AZURE_STORAGE_CONNECTION_STRING`, `ADLS_CONTAINER`), exactly as today.

- [ ] **Step 1: Check project memory.**
      `okf search --for-path src/llmoxie/infrastructure/resources/adl_logger.py`
      and read `architecture/litellm-config-and-logger-mounted-as-secrets`: the
      file may import only what the LiteLLM image has. The fork ships `boto3`.
- [ ] **Step 2: Write the failing tests,** with `boto3` stubbed the way the file
      already stubs the Azure modules.

```python
def test_both_protocols_write_the_same_key_and_body(azure_logger, s3_logger):
    asyncio.run(
        azure_logger.proxy_handler_instance.async_log_success_event(
            KWARGS, RESPONSE, START, END
        )
    )
    asyncio.run(
        s3_logger.proxy_handler_instance.async_log_success_event(
            KWARGS, RESPONSE, START, END
        )
    )
    assert azure_logger.uploaded == s3_logger.uploaded  # {key: bytes}
    (key,) = s3_logger.uploaded
    assert re.fullmatch(r"logs/\d{4}/\d{2}/\d{2}/[^/]+\.json", key)
    assert PROVIDER_KEY.encode() not in s3_logger.uploaded[key]


def test_azure_is_used_when_only_the_connection_string_is_set(): ...
def test_s3_is_used_when_the_log_bucket_is_set(): ...  # even with the connection string also set
def test_neither_setting_names_both(monkeypatch):
    with pytest.raises(
        ValueError, match="AZURE_STORAGE_CONNECTION_STRING.*LLMOXIE_LOG_BUCKET"
    ):
        load()


def test_s3_store_down_at_start_does_not_stop_litellm(monkeypatch):  # Review Focus
    stub_boto3(head_bucket=raises(EndpointConnectionError))
    load()  # no exception


def test_s3_creates_the_bucket_only_when_missing(): ...  # head_bucket 404 → create_bucket once; 200 → never
def test_s3_put_is_json(): ...  # ContentType application/json
```

- [ ] **Step 3: Run them.** `pytest tests/infrastructure/test_adl_logger.py -v`.
      Expected: the new tests FAIL, the existing ones PASS.
- [ ] **Step 4: Implement.** The S3 client is synchronous boto3 behind
      `asyncio.to_thread`. `_redact`, `_serialize` and `_record_path` are shared
      by both paths and unchanged.
- [ ] **Step 5: Put both loggers in the image.** Build context becomes the
      repository root for `litellm` in the workflow and compose; the Dockerfile
      gains
      `COPY src/llmoxie/infrastructure/resources/adl_logger.py src/llmoxie/infrastructure/resources/spend_logger.py /app/llmoxie/`.
      `.dockerignore` excludes `.git`, `.pixi`, `node_modules`, `site`, `.kube`
      and `**/__pycache__`; check that the `backup`, `keycloak` and `console`
      builds still find their inputs. Extend `test_litellm_image.py`: the COPY
      line is present and the workflow's `litellm` context is `.`.
- [ ] **Step 6: Gate and commit**
      (`feat: write request logs to S3 or Azure Blob from one logger`).

### Task 7: Object storage

**Files:**

- Create: `charts/llmoxie/templates/_storage.tpl`,
  `charts/llmoxie/templates/object-storage/statefulset.yaml`,
  `charts/llmoxie/templates/object-storage/service.yaml`,
  `charts/llmoxie/files/ensure_bucket.py`, `tests/chart/test_object_storage.py`,
  `tests/chart/test_ensure_bucket.py`, `tests/cluster/test_object_storage.py`
- Modify: `scripts-configmap.yaml`, `_validate.tpl`, `tests/chart/helm.py`,
  `scripts/k3s/offsite/backup-store.yaml` (same RustFS settings)

**Interfaces:**

- Produces: `llmoxie.objectStorage.protocol`, `.env`, `.ensureInit`.
- `ensure_bucket.py`: `main() -> int`; reads `STORAGE_PROTOCOL` (`s3` or
  `azureBlob`) and `BUCKET` plus the storage env; needs `boto3` or
  `azure-storage-blob` in the image that runs it.

- [ ] **Step 1: Write the failing tests.**

```python
def test_bundled_rustfs():
    c = find(render(), "StatefulSet", "object-storage")["spec"]["template"]["spec"]["containers"][0]
    assert c["image"].startswith("docker.io/rustfs/rustfs:1.0.7@sha256:")
    assert c["command"] == ["/usr/bin/rustfs"]
    assert env_of(c)["RUSTFS_VOLUMES"] == "/data" and env_of(c)["RUSTFS_CONSOLE_ENABLE"] == "false"
    assert c["readinessProbe"]["httpGet"]["path"] == "/health/ready"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health"
    assert c["securityContext"]["readOnlyRootFilesystem"] is True
    assert {"/data", "/tmp", "/logs"} <= {m["mountPath"] for m in c["volumeMounts"]}

def test_s3_mode_renders_no_store(): ...
def test_aws_s3_leaves_the_endpoint_unset():   # s3.endpoint "" → no AWS_ENDPOINT_URL anywhere
def test_azure_blob_needs_the_account_name():  # error names objectStorage.azureBlob.accountName

# tests/chart/test_ensure_bucket.py, with stubbed boto3 and azure modules
def test_existing_bucket_is_left_alone(): ...     # no create call
def test_missing_bucket_is_created_once(): ...
def test_any_other_error_is_raised(): ...         # a 403 is not "missing"
def test_azure_container_exists(): ...            # ResourceExistsError → exit 0
def test_store_not_up_yet_is_retried(): ...       # connection error twice, then success
```

- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.** RustFS runs as UID and GID 10001 with
      `fsGroup: 10001`, a volume claim at `/data`, and `emptyDir` at `/tmp` and
      `/logs` (1.0.7 needs a writable `/tmp`). Resolve the digest for the pin.
      Add `S3_STORAGE` and `AZURE_STORAGE` to `MODE_MATRIX` and the storage
      Secrets to `REQUIRED_SECRETS`.
- [ ] **Step 4: Cluster test.**
      `test_the_store_answers_its_health_check(kube, values)`: skipped unless
      storage is bundled; `GET /health/ready` through a port-forward is 200. Run
      `k3s-up` and `k3s-test`. Expected: PASS.
- [ ] **Step 5: Gate and commit**
      (`feat: chart object storage as RustFS, S3 or Azure Blob`).

### Task 8: Redis

**Files:**

- Create: `charts/llmoxie/templates/_redis.tpl`,
  `charts/llmoxie/templates/redis/deployment.yaml`,
  `charts/llmoxie/templates/redis/service.yaml`, `tests/chart/test_redis.py`,
  `tests/cluster/test_redis.py`
- Modify: `_validate.tpl`, `tests/chart/helm.py`

**Interfaces:**

- Produces: `llmoxie.redis.env`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_bundled_valkey_keeps_nothing_on_disk():
    c = ...containers[0]
    assert c["image"].startswith("docker.io/valkey/valkey:9.2.1@sha256:")
    assert c["args"][:5] == ["valkey-server", "--save", "", "--appendonly", "no"]
    assert "--requirepass" in c["args"]
    assert not find(...)["spec"]["template"]["spec"].get("volumes") or all("persistentVolumeClaim" not in v for v in ...)

def test_external_reads_host_port_and_password(): ...  # REDIS_HOST/PORT from values, REDIS_PASSWORD from the Secret
def test_external_tls_sets_redis_ssl(): ...            # tls true → REDIS_SSL "true"
def test_external_needs_a_host(): ...                  # error names redis.external.host
def test_disabled_renders_nothing(): ...
```

- [ ] **Step 2: Run, implement, run.** Valkey runs as UID and GID 999 with a
      read-only root filesystem and an `emptyDir` at `/data`; probes are a TCP
      check on 6379. Add `EXTERNAL_REDIS` and `NO_REDIS` (with
      `litellm.replicas: 1`) to `MODE_MATRIX`.
- [ ] **Step 3: Cluster test.** `test_valkey_wants_the_password(kube, values)`:
      skipped unless bundled; `valkey-cli ping` answers `PONG` with
      `VALKEYCLI_AUTH` set and refuses without it. Run `k3s-up` and `k3s-test`.
- [ ] **Step 4: Gate and commit**
      (`feat: chart Redis as Valkey, the site's own, or off`).

### Task 9: LiteLLM

**Files:**

- Create: `charts/llmoxie/templates/litellm/configmap.yaml`,
  `.../litellm/deployment.yaml`, `.../litellm/service.yaml`,
  `.../litellm/migrations-job.yaml`, `.../litellm/pdb.yaml`,
  `charts/llmoxie/files/wait_for_migrations.py`, `tests/chart/test_litellm.py`,
  `tests/chart/test_wait_for_migrations.py`, `tests/cluster/test_litellm.py`,
  `tests/cluster/test_request_log.py`
- Modify: `_validate.tpl`, `scripts-configmap.yaml`,
  `charts/llmoxie/ci/bundled-values.yaml`, `tests/cluster/conftest.py`

**Interfaces:**

- Produces: fixtures `litellm_url`, `master_key`, `storage`, `chat`.
- `wait_for_migrations.py`:
  `pending(shipped: set[str], finished: set[str]) -> set[str]` and
  `main() -> int`, which loops until `pending` is empty. Shipped names are the
  directories under the `migrations/` folder of the installed
  `litellm_proxy_extras` package; finished names are rows of
  `_prisma_migrations` with `finished_at` set and `rolled_back_at` null, read
  with `psycopg` (`ProxyExtrasDBManager._read_migration_ledger` in the fork
  shows the connection handling).
- The local mock model: id `mock-gpt`, params `model: openai/mock-gpt`,
  `api_key: not-a-real-key`, `mock_response: "Hello from llmoxie on k3s"`.

- [ ] **Step 1: Write the failing render tests.**

```python
def config(docs):
    return yaml.safe_load(
        find(docs, "ConfigMap", "litellm-config")["data"]["config.yaml"]
    )


def test_models_are_a_map():
    cfg = config(
        render(
            {
                "litellm": {
                    "models": {
                        "a": {"params": {"model": "openai/x"}},
                        "b": {"modelName": "shared", "params": {"model": "openai/y"}},
                    }
                }
            }
        )
    )
    assert cfg["model_list"] == [
        {"model_name": "a", "litellm_params": {"model": "openai/x"}},
        {"model_name": "shared", "litellm_params": {"model": "openai/y"}},
    ]


def test_callbacks():
    ls = config(render())["litellm_settings"]
    assert ls["callbacks"] == [
        "adl_logger.proxy_handler_instance",
        "spend_logger.proxy_handler_instance",
    ]
    assert ls["success_callback"] == ["mlflow"] and ls["failure_callback"] == ["mlflow"]
    off = config(render({"mlflow": {"enabled": False}}))["litellm_settings"]
    assert "success_callback" not in off and "failure_callback" not in off


def test_general_settings():
    gs = config(render({"litellm": {"replicas": 4}}))["general_settings"]
    assert gs["master_key"] == "os.environ/LITELLM_MASTER_KEY"
    assert gs["database_url"] == "os.environ/DATABASE_URL"
    assert gs["store_model_in_db"] is True and gs["store_prompts_in_spend_logs"] is True
    assert gs["database_connection_pool_limit"] == 10  # 40 // 4
    assert "disable_prisma_schema_update" not in gs  # it would override the env switch
    assert config(render())["litellm_settings"]["request_timeout"] == 600


def test_redis_router_settings(): ...  # present unless redis.mode disabled; force_redis_hash_tag_grouping only with hashTagGrouping


def test_deployment():
    spec = find(render(), "Deployment", "litellm")["spec"]
    c = spec["template"]["spec"]["containers"][0]
    env = env_of(c)
    assert c["args"] == ["--config", "/app/llmoxie/config.yaml", "--port", "4000"]
    assert any(
        m["mountPath"] == "/app/llmoxie/config.yaml" and m["subPath"] == "config.yaml"
        for m in c["volumeMounts"]
    )
    assert (
        env["LITELLM_MODE"] == "PRODUCTION"
        and env["JSON_LOGS"] == "true"
        and env["LITELLM_LOG"] == "INFO"
    )
    assert c["env"][-1] == {"name": "DISABLE_SCHEMA_UPDATE", "value": "true"}
    assert c["readinessProbe"]["httpGet"]["path"] == "/health/readiness"
    assert c["livenessProbe"]["httpGet"]["path"] == "/health/liveliness"
    assert (
        c["startupProbe"]["failureThreshold"] * c["startupProbe"]["periodSeconds"]
        >= 300
    )
    assert [i["name"] for i in spec["template"]["spec"]["initContainers"]] == [
        "wait-for-db",
        "wait-for-migrations",
    ]


def test_a_failed_migration_leaves_serving_replicas_alone():  # Review Focus
    s = find(render(), "Deployment", "litellm")["spec"]["strategy"]["rollingUpdate"]
    assert s["maxUnavailable"] == 0


def test_request_log_destination():
    assert env_of(litellm(render()))["LLMOXIE_LOG_BUCKET"] == "litellm-logs"
    az = env_of(litellm(render(AZURE_STORAGE)))
    assert az["ADLS_CONTAINER"] == "litellm-logs" and "LLMOXIE_LOG_BUCKET" not in az


def test_no_salt_key_env_when_the_operator_says_so(): ...
def test_more_than_one_replica_needs_redis():
    assert (
        "redis"
        in render_error(
            {"litellm": {"replicas": 2}, "redis": {"mode": "disabled"}}
        ).lower()
    )


def test_pdb_only_with_more_than_one_replica(): ...
def test_pods_roll_when_the_config_changes(): ...  # checksum/config differs between two model maps
def test_env_from_secrets_is_a_map(): ...


def test_migration_job():
    job = migrations_job(render())
    c = job["spec"]["template"]["spec"]["containers"][0]
    assert (
        c["command"] == ["python", "litellm/proxy/prisma_migration.py"]
        and c["workingDir"] == "/app"
    )
    assert c["env"][-1] == {"name": "DISABLE_SCHEMA_UPDATE", "value": "false"}
    assert c["image"] == litellm(render())["image"]
    other = migrations_job(render({"litellm": {"image": {"tag": "other"}}}))
    assert other["metadata"]["name"] != job["metadata"]["name"]
```

- [ ] **Step 2: Write the failing script test.**

```python
def test_pending_is_what_the_image_ships_and_the_ledger_lacks():
    assert pending({"1_a", "2_b"}, {"1_a"}) == {"2_b"}
    assert (
        pending({"1_a"}, {"1_a", "0_older"}) == set()
    )  # a database ahead of the image does not block
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement.** Find the tightest non-root user the image starts
      under (the fork's Dockerfile sets no user, so begin with a numeric UID and
      `runAsNonRoot: true`); an entry in `ROOT_EXCEPTIONS` is the fallback and
      needs the reason in a comment.
- [ ] **Step 5: Write the cluster tests.**

```python
def test_readiness(litellm_url): ...  # GET /health/readiness is 200
def test_chat_on_the_config_model(
    chat, master_key
): ...  # chat(master_key, "mock-gpt") answers the mock text
def test_two_replicas_are_ready(kube, values): ...  # readyReplicas == litellm.replicas
def test_migrations_ran_in_one_job(
    kube, fullname
): ...  # one migrations Job, succeeded == 1
def test_an_unchanged_upgrade_adds_no_job(
    kube, fullname
): ...  # helm upgrade --reuse-values → same Job names
def test_litellm_holds_a_redis_connection(
    kube, values
): ...  # skipped when Redis is off


# tests/cluster/test_request_log.py
def test_a_request_writes_one_redacted_log(chat, master_key, storage, values):
    before = set(
        storage.list(values["objectStorage"]["buckets"]["requestLogs"], "logs/")
    )
    chat(master_key, "mock-gpt")
    (key,) = poll_new(...)  # within 60 s
    assert re.fullmatch(r"logs/\d{4}/\d{2}/\d{2}/[^/]+\.json", key)
    assert b"not-a-real-key" not in storage.read(bucket, key)
```

- [ ] **Step 6: Run them.** Add the mock model and `litellm.replicas: 2` to
      `ci/bundled-values.yaml`. On amd64: `k3s-up` and `k3s-test`. On arm64:
      push the branch; the `k3s-bundled` job is the gate.
- [ ] **Step 7: Gate and commit**
      (`feat: chart LiteLLM with one migration job per upgrade`).

### Task 10: MLflow

**Files:**

- Create: `charts/llmoxie/templates/mlflow/deployment.yaml`,
  `.../mlflow/service.yaml`, `tests/chart/test_mlflow.py`,
  `tests/cluster/test_mlflow.py`
- Modify: `docker/dockerfiles/mlflow.dockerfile` (add `"boto3==1.43.117"`),
  `.../litellm/deployment.yaml` (the `MLFLOW_*` variables), `_validate.tpl`,
  `tests/cluster/conftest.py` (`mlflow_url`)

- [ ] **Step 1: Write the failing tests.**

```python
def test_off_leaves_nothing_behind():
    docs = render({"mlflow": {"enabled": False}})
    assert not [d for d in docs if d["metadata"]["name"].endswith("-mlflow")]
    assert not [k for k in env_of(litellm(docs)) if k.startswith("MLFLOW_")]


def test_bundled_storage_serves_artifacts_through_the_server():
    c = mlflow(render())
    assert "--artifacts-destination" in c["args"] and "s3://mlflow" in c["args"]
    assert (
        "--default-artifact-root" not in c["args"]
        and "--no-serve-artifacts" not in c["args"]
    )


def test_site_storage_keeps_direct_access():
    s3 = mlflow(render(S3_STORAGE))["args"]
    assert (
        "--no-serve-artifacts" in s3
        and s3[s3.index("--default-artifact-root") + 1] == "s3://mlflow/"
    )
    az = mlflow(render(AZURE_STORAGE))["args"]
    assert (
        az[az.index("--default-artifact-root") + 1]
        == "wasbs://mlflow@siteaccount.blob.core.windows.net/"
    )


def test_server_settings():
    env = env_of(mlflow(render()))
    assert env["MLFLOW_HOST"] == "0.0.0.0" and env["MLFLOW_PORT"] == "8080"
    hosts = env["MLFLOW_SERVER_ALLOWED_HOSTS"].split(",")
    assert {
        "localhost:*",
        "127.0.0.1:*",
        "llmoxie-mlflow:*",
        "llmoxie-mlflow.llmoxie.svc.cluster.local:*",
    } <= set(hosts)


def test_the_bucket_is_ensured_before_the_server_starts(): ...  # initContainers: wait-for-db, ensure-bucket
def test_litellm_points_at_the_service():
    assert (
        env_of(litellm(render()))["MLFLOW_TRACKING_URI"] == "http://llmoxie-mlflow:8080"
    )
```

- [ ] **Step 2: Run, implement, run.** The backend store URI is
      `llmoxie.postgres.url` for `mlflow`. With a custom S3 endpoint also set
      `MLFLOW_S3_ENDPOINT_URL` and `MLFLOW_BOTO_CLIENT_ADDRESSING_STYLE=path`.
      One replica.
- [ ] **Step 3: Cluster tests.**

```python
def test_health(mlflow_url): ...  # GET /health is 200
def test_a_chat_leaves_a_trace(
    chat, mlflow_url
): ...  # a trace newer than the request, experiment 0
def test_an_artifact_lands_in_the_store(
    kube, storage, values
): ...  # mlflow.log_text inside the pod → object under the run id
```

- [ ] **Step 4: Run on the stack or in CI, gate, commit**
      (`feat: chart MLflow`).

### Task 11: The backup image: S3, both PostgreSQL majors, restore

**Files:**

- Modify: `scripts/backup_postgres.py`, `docker/dockerfiles/backup.dockerfile`,
  `.github/workflows/build-services.yml` (trigger on the new script)
- Create: `scripts/restore_postgres.py`, `tests/test_backup_postgres.py`

**Interfaces:**

```python
# scripts/backup_postgres.py
SUPPORTED_MAJORS = (16, 17)
def _storage_options(destination: str) -> dict        # gains s3:// → {"client_kwargs": {"endpoint_url": AWS_ENDPOINT_URL}} or {}
def server_major(db_url: str) -> int                  # SHOW server_version_num // 10000
def pg_bin(tool: str, major: int) -> str              # /usr/lib/postgresql/<major>/bin/<tool>
def ensure_destination(destination: str, storage_opts: dict) -> None   # creates the bucket or container only when missing
# scripts/restore_postgres.py: env DATABASE_URL, BACKUP_DESTINATION, RESTORE_DUMP_KEY
def restore() -> None   # downloads the dump, then pg_restore --clean --if-exists --no-owner --no-privileges
```

`pg_bin` raises
`RuntimeError("PostgreSQL <major> is not supported by this image; supported: 16, 17")`
when `/usr/lib/postgresql` exists and lacks that major, and falls back to the
tool on `PATH` when the directory is absent (the host use in
`scripts/backup_postgres_dev.sh`).

- [ ] **Step 1: Check project memory** for `scripts/backup_postgres.py`
      (`architecture/backup-storage-isolated-stack`,
      `bugs/failed-pg-dump-can-consume-retention`).
- [ ] **Step 2: Write the failing tests** (the module is loaded by path with
      `fsspec` stubbed).

```python
def test_azure_options_are_unchanged(monkeypatch): ...   # az:// + connection string → {"connection_string": ...}
def test_s3_options_carry_the_endpoint(monkeypatch): ... # set → client_kwargs.endpoint_url; unset → {}
def test_unknown_scheme_is_refused(): ...                # gs:// → ValueError naming az, abfs and s3

def test_an_unsupported_server_stops_before_any_write(monkeypatch, fake_fs):   # Review Focus
    monkeypatch.setattr(mod, "server_major", lambda url: 18)
    with pytest.raises(RuntimeError, match="PostgreSQL 18 is not supported by this image; supported: 16, 17"):
        mod.backup()
    assert not fake_fs.opened

def test_the_client_matches_the_server(monkeypatch):     # server 16 → argv[0] is /usr/lib/postgresql/16/bin/pg_dump
def test_the_destination_is_created_only_when_missing(fake_fs): ...  # absent → one create; present → none
def test_restore_uses_the_matching_pg_restore_and_the_safe_flags(): ...
def test_restore_without_a_dump_key_names_it(): ...      # RESTORE_DUMP_KEY missing → message names the variable
```

- [ ] **Step 3: Run them.** Expected: FAIL.
- [ ] **Step 4: Implement,** and rebuild the image: base
      `python:3.12-slim-trixie`, the PGDG apt repository with its signed
      keyring, `postgresql-client-16` and `postgresql-client-17`,
      `pip install fsspec adlfs s3fs pyyaml`, both scripts copied to `/app`,
      `USER 10001`. The entrypoint is unchanged, so the Container Apps job runs
      as before.
- [ ] **Step 5: Gate and commit**
      (`feat: back up to S3 and match pg_dump to the server's version`).

### Task 12: Backups in the chart

**Files:**

- Create: `charts/llmoxie/templates/_backup.tpl`, `.../backup/objectstore.yaml`,
  `.../backup/scheduledbackup.yaml`, `.../backup/pgdump-cronjob.yaml`,
  `.../backup/pgdump-restore-job.yaml`, `tests/chart/test_backup.py`,
  `tests/cluster/test_backup.py`
- Modify: `.../postgres/cluster.yaml` (plugin and recovery), `_validate.tpl`,
  `charts/llmoxie/ci/bundled-values.yaml`, `tests/cluster/conftest.py`
  (`backup_store`), `tests/chart/helm.py`

**Interfaces:**

- Produces: `llmoxie.backup.env`; fixture `backup_store`.
- Dump keys: `<destination>/<database name>/<UTC timestamp>.dump`.
- The archive server name is `backup.continuous.serverName`, or the Cluster name
  when empty.

- [ ] **Step 1: Write the failing tests.**

```python
def test_backups_on_without_a_destination_is_refused():
    assert "backup.destination" in render_error({"backup": {"enabled": True}})

def test_the_bundled_store_is_refused_as_a_destination():
    err = render_error(backup_to(endpoint="http://llmoxie-object-storage:9000"))
    assert "bundled" in err and "backup.destination" in err

def test_off_is_an_explicit_choice():
    docs = render({"backup": {"enabled": False}})
    assert not [d for d in docs if d["kind"] in ("ObjectStore", "ScheduledBackup", "CronJob")]

def test_continuous_backup_to_s3():
    docs = render(BACKUP_S3)
    cfg = find(docs, "ObjectStore", "backup")["spec"]["configuration"]
    assert cfg["destinationPath"] == "s3://pg-backups/" and cfg["s3AddressingStyle"] == "path"
    assert cfg["s3Credentials"]["accessKeyId"] == {"name": "site-backup", "key": "access-key"}
    plugin = find(docs, "Cluster", "postgres")["spec"]["plugins"][0]
    assert plugin["name"] == "barman-cloud.cloudnative-pg.io" and plugin["isWALArchiver"] is True
    sb = find(docs, "ScheduledBackup", "backup")["spec"]
    assert sb["method"] == "plugin" and sb["immediate"] is True

def test_continuous_backup_to_azure_blob():
    cfg = find(render(BACKUP_AZURE), "ObjectStore", "backup")["spec"]["configuration"]
    assert cfg["destinationPath"] == "https://siteaccount.blob.core.windows.net/pg-backups/"
    assert cfg["azureCredentials"]["connectionString"] == {"name": "site-backup", "key": "connection-string"}

def test_without_the_plugin_the_prerequisite_is_named():
    err = render_error(BACKUP_S3, api_versions=("postgresql.cnpg.io/v1/Cluster",))
    assert "Barman Cloud" in err and "barmancloud.cnpg.io/v1" in err

def test_pg_dump_defaults():     # external PostgreSQL → one CronJob per enabled database; bundled → none unless enabled
def test_pg_dump_job():          # concurrencyPolicy Forbid; BACKUP_DESTINATION s3://pg-backups/ or az://pg-backups/; BACKUP_KEEP_LAST_N "7"
def test_external_postgres_renders_no_object_store(): ...

def test_recovery():
    spec = find(render(RECOVERY), "Cluster", "postgres")["spec"]
    assert spec["bootstrap"]["recovery"]["recoveryTarget"]["targetTime"] == "2026-12-01T10:30:00Z"
    assert spec["externalClusters"][0]["plugin"]["parameters"]["serverName"] == "llmoxie-postgres"
    assert spec["plugins"][0]["parameters"]["serverName"] == "llmoxie-postgres-r1"

@pytest.mark.parametrize("new", ["", "llmoxie-postgres"])
def test_recovery_into_the_sources_archive_is_refused(new):     # Review Focus
    err = render_error(merge(RECOVERY, {"backup": {"continuous": {"serverName": new}}}))
    assert "backup.continuous.serverName" in err and "sourceServerName" in err

def test_restore_job_only_on_request(): ...   # restore.enabled → one Job running restore_postgres.py; dumpKey empty → error names it
```

- [ ] **Step 2: Run, implement, run.** With a custom S3 endpoint the sidecar
      gets `AWS_REQUEST_CHECKSUM_CALCULATION=when_required` and
      `AWS_RESPONSE_CHECKSUM_VALIDATION=when_required` through
      `instanceSidecarConfiguration.env`, and the sidecar has resources. Allow
      `litellm.replicas: 0` in the schema: the restore runbook stops LiteLLM
      that way.
- [ ] **Step 3: Turn backups on locally.** `ci/bundled-values.yaml`: destination
      S3 at `http://offsite.llmoxie.internal:30900`, bucket `pg-backups`, Secret
      `llmoxie-backup-destination`, and `pgDump.enabled: true`.
- [ ] **Step 4: Cluster tests.**

```python
def test_a_base_backup_completes(kube, values): ...          # bundled: a Backup reaches phase completed
def test_wal_is_being_archived(kube, values): ...            # Cluster condition ContinuousArchiving is True
def test_a_dump_lands_at_the_destination(kube, backup_store, values, fullname):
    # create a Job from the litellm CronJob, wait_job, a new key under <db name>/, its first 5 bytes are b"PGDMP"
```

- [ ] **Step 5: Run on the stack or in CI, gate, commit**
      (`feat: chart continuous backup, pg_dump and restore`).

### Task 13: The site's own configuration

**Files:**

- Create: `scripts/k3s/offsite/postgres.yaml`,
  `scripts/k3s/offsite/azurite.yaml`, `scripts/k3s/offsite/redis.yaml`,
  `charts/llmoxie/ci/site-values.yaml`, `tests/cluster/test_site.py`
- Modify: `scripts/k3s/up.sh` (the `site` branch), `pixi.toml` (`k3s-up-site`),
  `.github/workflows/ci.yml` (job `k3s-site`, in `summary`)

- [ ] **Step 1: Write the failing test.**

```python
# tests/cluster/test_site.py: skipped unless postgres.mode is external
def test_every_service_talks_tls_to_postgres(kube, values):
    # as admin on the site server: every row of pg_stat_ssl joined to pg_stat_activity
    # for the litellm and mlflow logins has ssl = true, and there is at least one row for each
def test_the_dump_client_is_16(kube, backup_store, values): ...   # the job's log names /usr/lib/postgresql/16/bin/pg_dump
```

- [ ] **Step 2: Off-site services.** In the `offsite` namespace of the second
      cluster, all NodePorts:
  - PostgreSQL `postgres:16.16` on 30432 with `ssl=on`. `up.sh` makes a private
    CA and a server certificate for `offsite.llmoxie.internal` with `openssl`,
    under `.kube/offsite-pg/`.
  - Azurite on 31000:
    `azurite-blob --blobHost 0.0.0.0 --blobPort 10000 --location /data --skipApiVersionCheck --disableProductStyleUrl`
    (without the last flag a dotted hostname is read as the account name).
  - Valkey on 30379 with a password.
- [ ] **Step 3: Secrets `up.sh site` writes into the main cluster.**
  - `site-postgres`: `host`, `port`, `username`, `password`,
    `sslmode=verify-full`, `ca.crt`.
  - `site-storage` and `site-backup`: `connection-string` =
    `DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;AccountKey=<Azurite's published key>;BlobEndpoint=http://offsite.llmoxie.internal:31000/devstoreaccount1;`
  - `site-redis`: `redis-password`.
- [ ] **Step 4: `ci/site-values.yaml`.** `secrets.generate: true` (LiteLLM keys
      and logins only); `postgres.mode: external` with `caBundle: true`;
      `redis.mode: external`; `objectStorage.mode: azureBlob` with
      `accountName: devstoreaccount1`; `backup.destination.protocol: azureBlob`,
      container `pg-backups`; `litellm.replicas: 1`; the mock model.
- [ ] **Step 5: Run.** `pixi run -e llmoxie k3s-delete`,
      `pixi run -e llmoxie k3s-up-site`, `pixi run -e llmoxie k3s-test`.
      Expected: the whole suite passes, with the bundled-only tests skipped.
- [ ] **Step 6: Gate and commit**
      (`feat: prove the chart on the site's own PostgreSQL, Redis and Azure Blob`).

### Task 14: Restore drills

Port the flow of `git show llmoxie-helm:scripts/k3s/restore_drill.py`.

**Files:**

- Create: `tests/cluster/drills/__init__.py`,
  `tests/cluster/drills/conftest.py`, `tests/cluster/drills/test_pitr_drill.py`,
  `tests/cluster/drills/test_pgdump_drill.py`
- Modify: `pixi.toml` (`k3s-drill-pitr`, `k3s-drill-pgdump`),
  `.github/workflows/ci.yml` (two steps after the suite in `k3s-bundled`)

**Interfaces:**

```python
# tests/cluster/drills/conftest.py
DB_MODEL = "db-mock"
def seed(litellm_url, master_key) -> str      # /key/generate, then /model/new db-mock with a provider credential; returns the virtual key
def save_keys(kube, fullname, as_name="llmoxie-restored-keys") -> Path   # the keys Secret as a manifest under tmp_path
def rebuild(extra_values: dict, pre_install: Path) -> None   # k3d cluster delete llmoxie, then up.sh bundled with the two env hooks
def reconnect(kube) -> str                    # a new LiteLLM URL; the session's port-forwards die with the cluster
```

- [ ] **Step 1: Write the point-in-time drill.**

```python
def test_point_in_time_restore(kube, values, fullname, litellm_url, master_key, chat):
    key = seed(litellm_url, master_key)
    assert chat(key, "mock-gpt").ok and chat(key, DB_MODEL).ok
    wait_for_completed_backup(kube)
    target = switch_wal_and_wait_until_archived(
        kube
    )  # returns the server's now() in UTC
    saved = save_keys(kube, fullname)
    rebuild(
        {
            "litellm": {"keys": {"existingSecret": "llmoxie-restored-keys"}},
            "postgres": {
                "bundled": {
                    "recovery": {
                        "enabled": True,
                        "sourceServerName": f"{fullname}-postgres",
                        "targetTime": target,
                    }
                }
            },
            "backup": {"continuous": {"serverName": f"{fullname}-postgres-r1"}},
        },
        saved,
    )
    url = reconnect(kube)
    assert chat(key, "mock-gpt", url=url).ok and chat(key, DB_MODEL, url=url).ok
```

- [ ] **Step 2: Write the `pg_dump` drill.**

```python
def test_pg_dump_restore_brings_litellm_back(...):
    key = seed(...)
    dump_key = run_backup_job_and_find_the_new_key(kube, backup_store, fullname)
    saved = save_keys(kube, fullname)
    rebuild({"litellm": {"keys": {"existingSecret": "llmoxie-restored-keys"}}}, saved)
    url = reconnect(kube)
    assert chat(key, "mock-gpt", url=url).status_code == 401   # the fresh database does not know the key
    helm_upgrade(litellm_replicas=0, restore={"enabled": True, "database": "litellm", "dumpKey": dump_key})
    kube.wait_job(f"{fullname}-pgdump-restore")
    helm_upgrade()                                             # back to the ci values
    url = reconnect(kube)
    assert chat(key, "mock-gpt", url=url).ok and chat(key, DB_MODEL, url=url).ok
```

- [ ] **Step 3: Run each.** `pixi run -e llmoxie k3s-drill-pitr`, then `k3s-up`
      and `k3s-drill-pgdump` (each drill leaves a rebuilt cluster). Expected:
      PASS. The off-site cluster is never deleted by a drill.
- [ ] **Step 4: Add both to CI, gate, commit**
      (`test: drill point-in-time and pg_dump restores on k3d`).

### Task 15: The contract, and what was learned

**Files:**

- Create: `charts/llmoxie/README.md`, `tests/chart/test_readme.py`
- Modify: project memory through `okf`

- [ ] **Step 1: Write the failing test.**

```python
README = CHART / "README.md"


def test_the_readme_states_every_pinned_prerequisite():
    readme = README.read_text()
    for name, version in parse_env(REPO_ROOT / "scripts/k3s/versions.env").items():
        assert version in readme, name


def test_the_readme_lists_every_secret_the_chart_reads():
    readme = README.read_text()
    for path, _ in REQUIRED_SECRETS:
        assert f"`{path}.existingSecret`" in readme
```

- [ ] **Step 2: Write `charts/llmoxie/README.md`.** Three sections, no more:
  - **What a cluster must already have:** a default storage class, cert-manager,
    the CloudNativePG operator and the Barman Cloud plugin, each at its pin,
    with which mode needs it.
  - **The Secret contract:** one table, a row per Secret: the value that names
    it, its keys, and when it is required. State the URL-safe password rule and
    that `postgres.external.caBundle` is set by whoever installs.
  - **Not proven by this stage:** TLS to a site's Redis, GCS through its S3
    interface, continuous backup to real Azure Blob, RustFS upgrades, and the
    LiteLLM image built from this branch on arm64.
- [ ] **Step 3: Record what the builder verified** with `okf`: how migrations
      run once per upgrade and why hooks were rejected; the Barman Cloud plugin
      choice and its prerequisites; update `facts/k3d-local-stack-traps` (the
      registry replaced image import; CoreDNS carries the off-site name) and
      `facts/litellm-restore-drill-results` (the point-in-time drill). Run
      `pixi run -e llmoxie okf-validate`.
- [ ] **Step 4: Final gate.** `pixi run -e llmoxie verify`, and both CI jobs
      green on the pushed branch.
- [ ] **Step 5: Commit**
      (`docs: state the chart's prerequisites and Secret contract`).

## Done when

Both CI jobs pass on the branch: `k3s-bundled` (suite, then both drills) and
`k3s-site` (suite). That is the spec's gate for stage 1.
