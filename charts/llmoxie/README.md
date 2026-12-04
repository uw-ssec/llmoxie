# llmoxie Helm chart

## What a cluster must already have

The chart renders no cluster-wide object and no CRD. What it needs from the
cluster depends on which pieces are bundled. The versions are the ones the k3d
stack and CI install from `scripts/k3s/versions.env`; no other version has been
tested.

| Prerequisite                                                          | Pin                                                              | Needed when                                                                                                                                                                                                     |
| --------------------------------------------------------------------- | ---------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A default storage class                                               | none                                                             | `postgres.mode: bundled` without `postgres.bundled.storage.storageClass`, or `objectStorage.mode: bundled` without `objectStorage.bundled.storage.storageClass`. Bundled Redis keeps nothing on disk.           |
| The CloudNativePG operator                                            | operator 1.30.2, chart `cloudnative-pg` 0.29.2                   | `postgres.mode: bundled`. The chart refuses to render when the cluster serves no `postgresql.cnpg.io/v1` Cluster.                                                                                               |
| The Barman Cloud plugin of CloudNativePG, in the operator's namespace | plugin v0.16.0, chart `plugin-barman-cloud` 0.9.0                | `postgres.mode: bundled` with `backup.enabled: true` (the default), which also covers `postgres.bundled.recovery`. The chart refuses to render when the cluster serves no `barmancloud.cnpg.io/v1` ObjectStore. |
| cert-manager                                                          | chart `cert-manager` v1.21.3, installed with `crds.enabled=true` | Wherever the Barman Cloud plugin is installed: the plugin needs it. The chart itself uses no cert-manager object and does not check for it.                                                                     |

With `postgres.mode: external`, none of CloudNativePG, the Barman Cloud plugin
or cert-manager is needed: the chart backs up a site's own PostgreSQL with
`pg_dump` only.

Uninstalling the release, or changing `postgres.mode`, leaves the bundled
CloudNativePG Cluster and its volumes in place, as it leaves the bundled object
store's. With backups on it also leaves the Barman Cloud ObjectStore
`<fullname>-backup` that the Cluster's WAL archiver names, so the kept Cluster
goes on archiving; keep the Secret `backup.destination.existingSecret` names
while it runs. Installing the release again adopts both. Delete them with
`kubectl delete cluster <fullname>-postgres` and then
`kubectl delete objectstore <fullname>-backup` when the data is no longer
wanted. Turning `backup.enabled` off while PostgreSQL stays bundled also leaves
the ObjectStore behind, unused; delete it the same way, or turn backups on again
to adopt it. CloudNativePG reads `bootstrap` only when it creates a Cluster, so
installing again with `postgres.bundled.recovery.enabled: true` over a kept
Cluster recovers nothing: to recover in the same Kubernetes cluster, delete the
kept Cluster first (`kubectl delete cluster <fullname>-postgres`).

The k3d stack that proves the chart runs k3s `rancher/k3s:v1.35.5-k3s1` with
Helm 4.3 and pulls its images through
`docker.io/library/registry:2.8.3@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373`.
Neither the k3s image nor the registry is a prerequisite.

## The Secret contract

Every credential comes from a Kubernetes Secret in the release's namespace. Each
row's value names that Secret. When the value is empty and
`secrets.generate: true`, the chart creates the Secret as `<fullname>-<suffix>`;
that is for the local and CI stacks only, because a generated key exists nowhere
else. When the value is empty and nothing generates it, the render fails and
names the value. "Never generated" rows must always name a Secret.

| Value that names the Secret              | Keys                                                                                                    | Required when                                                                                                                                     | Generated as                                                         |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| `litellm.keys.existingSecret`            | `master-key`, `salt-key` (no `salt-key` with `litellm.keys.noSaltKey: true`)                            | Always.                                                                                                                                           | `<fullname>-litellm-keys`                                            |
| `postgres.logins.litellm.existingSecret` | `username`, `password`                                                                                  | Always, except with `postgres.mode: external` and `postgres.external.sharedLogin: true`.                                                          | `<fullname>-db-litellm`, only with `postgres.setupJob.enabled: true` |
| `postgres.logins.mlflow.existingSecret`  | `username`, `password`                                                                                  | `mlflow.enabled: true` (the default), with the same exception as the row above.                                                                   | `<fullname>-db-mlflow`, only with `postgres.setupJob.enabled: true`  |
| `postgres.external.existingSecret`       | `host`, `port`, `username`, `password`, `sslmode`, and `ca.crt` with `postgres.external.caBundle: true` | `postgres.mode: external`. Its login is the admin login the setup Job uses, and every service's login with `postgres.external.sharedLogin: true`. | never                                                                |
| `redis.bundled.existingSecret`           | `redis-password`                                                                                        | `redis.mode: bundled` (the default).                                                                                                              | `<fullname>-redis`                                                   |
| `redis.external.existingSecret`          | `redis-password`                                                                                        | `redis.mode: external`.                                                                                                                           | never                                                                |
| `objectStorage.bundled.existingSecret`   | `access-key`, `secret-key`                                                                              | `objectStorage.mode: bundled` (the default).                                                                                                      | `<fullname>-object-storage`                                          |
| `objectStorage.s3.existingSecret`        | `access-key`, `secret-key`                                                                              | `objectStorage.mode: s3`.                                                                                                                         | never                                                                |
| `objectStorage.azureBlob.existingSecret` | `connection-string`                                                                                     | `objectStorage.mode: azureBlob`.                                                                                                                  | never                                                                |
| `backup.destination.existingSecret`      | `access-key`, `secret-key` with `backup.destination.protocol: s3`; `connection-string` with `azureBlob` | `backup.enabled: true` (the default).                                                                                                             | never                                                                |
| `litellm.envFromSecrets.<id>.secretName` | any; each key becomes an environment variable of the LiteLLM container                                  | Only the Secrets an entry names. A named Secret that does not exist keeps the LiteLLM pods from starting.                                         | never                                                                |

With `postgres.mode: bundled`, the setup Job logs in with
`<fullname>-postgres-superuser`, which the CloudNativePG operator creates; no
value names it.

The chart checks that each required value names a Secret. It cannot read a
Secret, so a missing key shows up as a pod that does not start
(`CreateContainerConfigError`), not as a render error.

**Logins must be URL-safe.** The chart composes database URLs from the
`username` and `password` keys and cannot percent-encode them, so every login
that goes into a URL may use only `A-Z a-z 0-9 . _ ~ -`. That is each
`postgres.logins.<service>` Secret, and the `postgres.external` login as well
with `postgres.external.sharedLogin: true`. The setup Job refuses any other
character before it reaches the server; with `postgres.setupJob.enabled: false`
nothing checks.

**`postgres.external.caBundle` is set by whoever installs.** It is a value, not
a key the chart detects: a template cannot see whether the `postgres.external`
Secret holds `ca.crt`. Set it to `true` when the Secret holds the server's CA
bundle under `ca.crt`: every client then gets it as `PGSSLROOTCERT`, and the
Secret's `sslmode` decides how it is checked. The `k3s site` job runs with
`verify-full`.

## Not proven by this stage

CI runs two configurations on amd64 k3s: `k3s bundled` (every piece bundled,
backups to RustFS in a second cluster, then a point-in-time drill and a
`pg_dump` drill) and `k3s site` (a site's PostgreSQL over verified TLS, its
Redis and Azure Blob, all in a second cluster, with Azurite 3.38.0 as the Azure
Blob service). A configuration neither job runs has render tests only. In
particular:

- TLS to a site's Redis (`redis.external.tls: true`) has not run. The site job's
  Redis has no TLS.
- Google Cloud Storage through its S3 interface has not run.
- Continuous backup (the Barman Cloud plugin) has run only to an S3 store,
  RustFS in the second cluster. It has not run to Azure Blob, neither real Azure
  nor Azurite. Continuous backup applies only to `postgres.mode: bundled`; a
  site's own PostgreSQL is backed up with `pg_dump` only.
- Azure Blob has run only against Azurite, for application storage and for
  `pg_dump` backups, not against a real storage account.
- An upgrade of the bundled RustFS to a newer image has not run.
- The LiteLLM image this repository builds
  (`docker/dockerfiles/litellm.dockerfile`) has not run on arm64. CI builds and
  runs it on amd64 only; on an arm64 machine the k3d stack runs the published
  amd64 image under emulation.
- `objectStorage.mode: s3` has not run: neither MLflow writing artifacts
  straight to a site's S3 store nor the request logger writing to one. The S3
  protocol has run only against the bundled RustFS, where MLflow serves the
  artifacts itself.
- Backups to AWS S3 itself (no `backup.destination.s3.endpoint`) have not run.
  S3 backups have run only against an S3-compatible endpoint.

Stage 1 renders no NetworkPolicy, and MLflow has no authentication, so any pod
in the cluster can read its traces; network policy is stage 2.
