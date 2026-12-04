# llmoxie Helm Chart Design

- **Date:** 2026-12-03
- **Issue:** [#236](https://github.com/uw-ssec/llmoxie/issues/236), project 1
  ("The chart")
- **Supersedes:**
  `docs/superpowers/specs/2026-11-12-llmoxie-helm-chart-design.md` on branch
  `llmoxie-helm` (a draft that was never merged)
- **Status:** For maintainer approval
- **AI assistance:** drafted with `claude-code:claude-fable-5-2` from a design
  discussion with a maintainer. Each section says which parts the maintainer
  decided and which are the agent's calls.

## Why

Partner organizations want their own llmoxie instance on infrastructure they
own: AWS, GCP, or an HPC center. Today llmoxie deploys only to dedicated Azure
services through a Pulumi program. A Helm chart lets the same platform install
on any conformant Kubernetes cluster (AKS, EKS, GKE, K3s, RKE2).

There is no named partner yet. The first real install is UW SSEC's own move from
Azure Container Apps to AKS, so that move decides what gets proven first.

## What changed since the November draft

The draft covered LiteLLM, MLflow, PostgreSQL, Redis, object storage and backup.
Since then `main` gained Keycloak with its realm job, two login gates
(oauth2-proxy), the Traefik edge with its path allowlist, the console (web,
broker and setup jobs), the knowledge hub and outgoing mail. This design covers
all of it.

Two November decisions are changed here, both by the maintainer on 2026-12-03:

- **"The chart speaks S3 only, and AKS runs RustFS like every other site" is
  withdrawn.** Azure Blob becomes a second storage protocol for sites that bring
  their own storage, and the AKS install keeps its storage account.
- **"The Azure Blob code retires with the Container Apps deployment" no longer
  holds.** That code stays and is tested.

Everything else the maintainer decided in November stands and is repeated under
Decisions.

## Goals

From #236, agreed by the maintainer:

- Production ready from the first release.
- Batteries included: one install brings up the whole platform.
- Every battery can be switched off or pointed at something the site already
  runs.
- Installs next to existing workloads on a cluster the partner already operates,
  including one that already runs JupyterHub.
- k3s replaces docker-compose as the laptop and CI stack.
- Follow the direction of
  [nebari-infrastructure-core](https://github.com/uw-ssec/nebari-infrastructure-core)
  (NIC) and borrow its pieces and patterns where they fit.

Added on 2026-12-03, decided by the maintainer:

- One chart covers the whole platform. The console and the knowledge hub are off
  by default, as on Azure today.
- The chart is cloud neutral. Managed cloud services (database, storage, budget)
  are supplied by a Pulumi module per cloud that hands the chart Kubernetes
  Secrets.
- Alerting runs in the cluster through the Prometheus operator, the same way on
  every site.
- The chart can later install on a NIC-built cluster without redesign.

## Non-goals

Each is a later project with its own design:

- Connecting a JupyterHub (#236 project 2).
- Building the AKS cluster and the Azure Pulumi module (project 3).
- Moving the Azure production instance (project 4).
- Pulumi modules for AWS and GCP. They are written when a partner needs them.
- Building the "site's gateway" and "site's Keycloak" modes. They are designed
  here and built when a NIC cluster or a partner needs them.
- Pointing LiteLLM at an MLflow the site already runs.
- Sites without Kubernetes. The chart does not reach them.
- Hosting models. Each site points LiteLLM at its own provider.
- More than one Keycloak replica, and cloud identity (workload identity, IAM
  roles) in place of keys and passwords.
- Installing or bundling the Prometheus operator or Grafana. Both are cluster
  prerequisites. The chart does put Grafana behind the edge and the login (see
  Monitoring).

## Anti-goals

The chart has failed if:

- It runs only where Azure services exist.
- A template branches on which cloud it is on. Cloud differences arrive as
  Secrets and values, never as a `provider` switch.
- The edge rules on Kubernetes allow something the Azure edge refuses.
- A competent Kubernetes administrator cannot install, upgrade, back up and
  restore it from the chart's own documentation.
- An upgrade, reinstall or restore changes the LiteLLM salt key or the knowledge
  hub's vault key.
- A production install runs on keys that exist only inside the cluster.
- It creates cluster-wide objects or CRDs.

## Decisions

### Decided by the maintainer on 2026-12-03

1. **Scope:** the whole platform in one design, built in three stages (see
   Stages).
2. **First target:** UW SSEC's own AKS install. Design for a bare cluster.
3. **Foundation:** the chart is self-contained on a plain cluster, with the edge
   and sign-in switchable later.
4. **Build approach:** one chart with its own templates, and a values file as
   the interface (see Approaches).
5. **Monitoring:** the Prometheus operator is the alerting path on every site,
   including the AKS install. The chart ships scrape targets and alert rules for
   it, and dashboards for the cluster's Grafana, and it puts that Grafana behind
   the edge and a login for llmoxie admins only. Monitoring is on by default.
   The Pulumi module for a cloud keeps only the budget and one check from
   outside the cluster. This replaces an earlier choice the same day, in which
   each cloud's module loaded the rules into that cloud's own alerting.
6. **Database:** a cloud-managed PostgreSQL is a supported option, and the AKS
   install uses the existing flexible server.
7. **Storage:** a cloud storage account is a supported option.
8. **docker-compose:** removed from the repository once the k3s stack runs the
   console's end-to-end suite. The deployment that runs from a copied compose
   file on a shared host keeps that file as its own, unsupported.
9. **Restore scope:** all five databases, restored to one moment. Stored objects
   on the bundled store are not covered (see Backups and restore).
10. **Accounts:** Azure's behaviour by default, with sign-up and password reset
    as switches for sites with an SMTP server (see Sign-in).

### Carried over from 2026-11-12, decided by the maintainer

- RustFS is the bundled object store.
- Database backups live in a separate place from the cluster they protect. The
  chart bundles no backup destination.
- A restore must bring back the LiteLLM service: virtual keys, users, teams,
  budgets, and models and credentials stored in the database. Decision 9 above
  widens this to all five databases.
- A site keeps the LiteLLM keys in its own secret store, never beside the
  backups. New installs set a salt key from the first install. The chart
  generates keys only when told to.

### The agent's calls

These were stated to the maintainer during the discussion or made while writing.
Any of them can be overturned.

- CloudNativePG for bundled PostgreSQL, and Valkey for bundled Redis (both from
  the November prototype).
- Backup engine: CloudNativePG continuous backup plus an optional `pg_dump` job.
- Cluster prerequisites are documented, not a second chart.
- Plain `helm install` is the installer. `llmoxie infra` stays Azure only.
- Sign-in may be off; Redis follows the bundled / site's own / off pattern.
- The bundled Traefik is always the edge. "Site's gateway" means the site's
  gateway forwards to it (see Edge). In the discussion this was described as
  replacing Traefik with the gateway's own policy objects; forwarding is simpler
  and keeps one tested set of rules.
- Everything marked "agent's call" in the sections below.

## Approaches

Three ways to build it were laid out. The maintainer picked the first.

1. **One chart, own templates, values file as the interface. Chosen.** Every
   piece is a template in `charts/llmoxie`. The chart renders the Traefik rules,
   the Keycloak realm and the LiteLLM config from values. An operator needs only
   Helm, it fits Argo CD (which is how NIC installs software), and every image
   is pinned by us. Cost: the Traefik and realm rendering that exists in Python
   for Azure is written a second time as templates, and tests must hold the two
   equal until the Container Apps deployment retires.
2. **Umbrella chart of upstream charts** (Traefik, Keycloak, oauth2-proxy,
   Valkey as dependencies). Less to write, but each upstream chart brings its
   own values and release cadence, and the Traefik chart installs cluster-wide
   objects, which breaks the one-namespace rule and collides with the Traefik
   k3s ships.
3. **Thin chart driven by the `llmoxie` CLI**, which would render config with
   the existing Python and hand it to Helm. Nothing is written twice, but a
   partner cannot install with Helm alone and it does not fit Argo CD.

Dropped earlier: separate charts per stage tied together with helmfile. The
pieces share secrets and hostnames, and one install is a goal.

### Rules that keep the NIC path open

NIC installs Helm charts through Argo CD with values layered from a git
repository. Its foundation already includes CloudNativePG, cert-manager, Envoy
Gateway and a Keycloak. The chart holds to four rules so it installs there
later:

1. **No required secret depends on generation.** Helm's `lookup` returns nothing
   under Argo CD. Every secret accepts one that already exists.
2. **Nothing cluster-wide and no CRDs in the chart.**
3. **Values a site extends are maps, not lists.** NIC's overlay files merge maps
   and replace lists. Models, hostnames, allowed IPs and trusted proxy ranges
   are keyed maps.
4. **Setup jobs are safe to re-run.** Argo CD re-syncs.

Not checked: what NIC's `nebari-operator` does for routing and sign-in. Read it
when the NIC modes are built.

## Architecture

### What is in the release

One Helm release in one namespace. Each piece is bundled, pointed at something
the site runs, or off.

| Piece          | Bundled                    | Site's own                                   | Off                           |
| -------------- | -------------------------- | -------------------------------------------- | ----------------------------- |
| LiteLLM        | Always                     |                                              |                               |
| MLflow         | Yes (default)              | Not offered                                  | Yes                           |
| PostgreSQL     | CloudNativePG `Cluster`    | Any PostgreSQL, including a managed one      | No                            |
| Object storage | RustFS                     | An S3 endpoint, or an Azure storage account  | No                            |
| Redis          | Valkey                     | Any Redis, including a managed one           | Only with one LiteLLM replica |
| Edge           | Traefik, own load balancer | Traefik behind the site's gateway (later)    | No                            |
| Sign-in        | Keycloak and login gates   | The site's Keycloak (later)                  | Yes                           |
| Console        | Yes                        |                                              | Yes (default)                 |
| Knowledge hub  | Yes                        |                                              | Yes (default)                 |
| Backups        | To an off-cluster store    |                                              | Yes, by explicit choice       |
| Mail           | Not bundled                | SMTP server, or Azure Communication Services | Yes                           |
| Monitoring     | Scrape targets and rules   | For the cluster's Prometheus operator        | Yes, by explicit choice       |

### What a cluster must already have

Agent's call. Documented prerequisites at pinned versions, installed by whoever
runs the cluster and by the local script:

- A default storage class and a load balancer implementation.
- cert-manager, unless the site supplies its own certificate Secret.
- The CloudNativePG operator, only when PostgreSQL is bundled. If the supported
  backup mechanism needs the Barman Cloud plugin, that joins this list (see
  Backups).
- The Prometheus operator with a Prometheus, an Alertmanager and the standard
  Kubernetes metrics exporter, unless monitoring is turned off. The
  kube-prometheus-stack chart provides all of them, and a Grafana that loads the
  chart's dashboards. A cluster that already runs one is used as it is.

The chart checks for the kinds it needs and fails with a message that names the
missing prerequisite.

### What Pulumi owns and what the chart owns

Anything that runs as a pod is charted. Anything that is a cloud resource with
its own bill is Pulumi. They meet at Kubernetes Secrets, and the chart never
calls a cloud API.

![Pulumi creates the cloud services and the cluster; the Helm chart owns everything inside one namespace; the two meet at Kubernetes Secrets.](2026-12-03-llmoxie-helm-chart-design-ownership.svg)

- Orange outline: created by the Pulumi module for that cloud.
- Blue outline: installed by the Helm chart.
- Dashed outline: bundled by default, and not run when a managed service is
  used.

Each arrow is the only thing that crosses between the two. Pulumi hands the
chart a Secret for every managed service, and the chart sends backups out.
Alerting and dashboards run inside the cluster through the Prometheus operator
and Grafana, so Pulumi keeps only the budget and one check from outside, which
catches the cluster itself going down. On a site with no cloud module, the three
dashed pieces run inside the release and the Secrets are created by hand.

| Piece          | In the chart                                                                                                                   | In Pulumi, per cloud                                                       | First install on Azure       |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------- | ---------------------------- |
| Edge           | Traefik with the path allowlist, TLS and rate limit                                                                            | The load balancer the cluster provides                                     | Azure load balancer          |
| Services       | LiteLLM, MLflow, Keycloak and login gates, console, knowledge hub, setup jobs, network policy                                  | Nothing                                                                    | Same pods as everywhere      |
| PostgreSQL     | Bundled CloudNativePG, or reads a Secret                                                                                       | Managed server and its point-in-time backups                               | The existing flexible server |
| Object storage | Bundled RustFS, or reads a Secret                                                                                              | Storage account or bucket                                                  | The existing storage account |
| Redis          | Bundled Valkey, or reads a Secret                                                                                              | Managed Redis                                                              | Either                       |
| Backups        | The `pg_dump` job and CloudNativePG backup                                                                                     | Backup storage, kept apart from the cluster                                | The existing backup stack    |
| Monitoring     | Scrape targets, alert rules, an Alertmanager route, Grafana dashboards, and the admin-only route and login in front of Grafana | The budget, and one outside check that the gateway answers                 | Consumption budget, as today |
| Mail           | Mail settings for the console                                                                                                  | The mail service                                                           | Azure Communication Services |
| Secrets        | Reads Secrets that already exist                                                                                               | Secret store, and writing the Secrets into the cluster                     | Key Vault                    |
| Cluster        | Nothing cluster-wide                                                                                                           | The cluster, cert-manager, Postgres operator, Prometheus operator, Grafana | AKS                          |

Where each part gets designed:

- **This design:** the chart, the k3s laptop and CI stack, and the contract (the
  shape of each Secret).
- **Project 3 in #236:** the AKS cluster and the Azure Pulumi module that fills
  the contract.
- **Project 4 in #236:** moving production from Container Apps onto that
  cluster.
- **When a partner needs it:** Pulumi modules for AWS and GCP. The chart does
  not change.

### The contract a cloud module fills

The Pulumi module for a cloud creates managed services and gives the chart:

- A Secret per managed service, in the shapes the "site's own" modes read
  (PostgreSQL, storage, Redis, backup destination, mail, and the alert
  receiver).

Nothing else crosses. The module also owns two things the chart takes no part
in: the budget, and one check from outside the cluster that the gateway answers,
because alerting that runs inside a cluster cannot report that cluster going
down.

The chart never calls a cloud API. The Azure module is designed in project 3;
this design only fixes the Secret shapes. The builder writes them down in the
chart's documentation, since project 3 builds against them.

## Component designs

### Hostnames

Five public hostnames, as in the local stack and on Azure: the gateway (AI paths
only), the LiteLLM admin host, MLflow, Keycloak and the console. A sixth, for
Grafana, is optional. Each is a value, and a hostname is required only when its
piece is on.

### Edge

The bundled edge is one Traefik Deployment that reads a rendered file. It uses
no Kubernetes provider, so it needs no RBAC and no CRDs.

- **Rules.** The same rules as `build_edge_dynamic_config` in
  `src/llmoxie/infrastructure/resources/traefik.py`, which is the authoritative
  version: routing by hostname, the gateway host exposing only the exact public
  paths plus `/mcp` and the two liveness paths, the admin host behind the login,
  LiteLLM's UI paths always needing a session, a bearer key accepted only from
  allowed IPs, encoded paths refused, per-IP rate limits, and streamed responses
  passed on unbuffered. Project memory
  (`requirements/traefik-sidecar-allowlist-and-client-ip`) records why public
  paths are an exact allowlist; the chart must not add prefix routes.
- **Held equal to Azure by a test.** A pytest renders the chart and the Python
  renderer for the same settings and compares routers, rules and middlewares.
  The public path list has one source that both read or that a test pins equal
  (builder's choice).
- **Rolls on change.** A change to the rendered rules restarts Traefik, through
  a checksum annotation.
- **TLS.** Traefik ends TLS with a certificate from a Secret. Three modes: a
  cert-manager `Certificate` against an issuer the site names, a Secret the site
  supplies, or none (plain HTTP, local only). A renewed certificate must take
  effect without anyone restarting Traefik; the builder verifies how. The issuer
  must be one that needs no HTTP challenge (DNS-01 or a private CA), because the
  edge has no route to cert-manager's challenge solver and adding one would mean
  a prefix route. Let's Encrypt over HTTP-01 is not supported in the first
  release, and the documentation says so (agent's call).
- **Client IP.** The admin allowlist and rate limiter need the real client
  address. Trusted proxy ranges default to empty, so forwarded headers are
  ignored and the peer address is used; the Service preserves the client address
  (`externalTrafficPolicy: Local`). A site whose load balancer forwards at layer
  7 sets the trusted ranges. Getting this wrong either locks admins out or lets
  a client forge an allowed address, so it is checked on every new kind of
  cluster. The AKS check is part of project 3.
- **Exposure.** Built now: a `LoadBalancer` Service (and `NodePort` /
  `ClusterIP` for the local stack). Designed, built later: the site's gateway
  forwards the five hostnames to the Traefik Service with plain `HTTPRoute`
  objects, ends TLS itself, and its pod range goes in the trusted proxy ranges.
  That needs no vendor-specific policy objects.

### Sign-in

- **Bundled.** One Keycloak replica from the `llmoxie-keycloak` image, pinned by
  digest, with `keycloak_db`. The realm is rendered from values and applied by a
  keycloak-config-cli Job after every install and upgrade, with managed objects
  never deleted, so clients the console creates at runtime survive. Two
  oauth2-proxy Deployments gate MLflow and the LiteLLM admin host, and a third
  gates Grafana when it has a hostname (see Monitoring). LiteLLM's own UI signs
  in through Keycloak. These mirror
  `src/llmoxie/infrastructure/resources/keycloak.py`, `keycloak_realm.py` and
  the local stack; `decisions/keycloak-identity-provider` in project memory
  records the reasoning and caveats.
- **Realm rendering is held equal to Azure by a test,** the same way as the edge
  rules. The comparison is made with the chart's defaults.
- **Accounts** (decided by the maintainer on 2026-12-03). By default the realm
  behaves as on Azure: sign-up is off, Keycloak sends no mail, and an operator
  creates accounts in Keycloak's admin console. Values turn on sign-up and
  password reset when the site supplies an SMTP server for Keycloak. Azure
  Communication Services cannot serve Keycloak's mail, so an install that uses
  it for the console stays on the default. The local stack turns both on with a
  local inbox, and its own values file seeds a test user; the chart's defaults
  never seed one.
- **No general realm override.** Azure's `keycloak.realm.overrides` is not
  rebuilt in the chart (agent's call). The chart offers the named switches above
  and the builder adds others only where a stage needs them.
- **The realm name is permanent.** It is part of the token issuer. The chart
  documents this; it cannot refuse a change without `lookup`.
- **Browser and in-cluster addresses differ.** The issuer is the public
  hostname; pods fetch tokens and keys from the Keycloak Service directly, as
  the local stack does.
- **Off.** No Keycloak and no gates. The LiteLLM admin host is then reachable
  only from the allowed admin IPs, as on Azure before Keycloak. MLflow gets the
  same restriction, from the same IP list (agent's call). That is stricter than
  Azure, where the Python renderer leaves the MLflow host open when Keycloak is
  off; MLflow has no login and holds prompts, so the chart does not copy that.
  The held-equal test states this one exception, and the Python renderer is not
  changed. The chart refuses to turn the console on without sign-in.
- **Site's Keycloak (designed, built later).** The site gives an issuer URL and
  an admin credential Secret; the realm Job applies the same realm there and the
  chart runs no Keycloak.

### LiteLLM

- Config is rendered from values. Models are a map keyed by model name. Provider
  credentials come from Secrets the site names.
- The MLflow callbacks are present only when MLflow is on (this closes item 8 of
  #193 for the chart).
- The chart refuses more than one replica without Redis.
- Hardened defaults from item 10 of #193: readiness probe on
  `/health/readiness`, production mode, JSON logs, a sane request timeout, and a
  connection pool sized from replicas.
- Schema migrations must run once per upgrade, not once per replica. The builder
  checks how the pinned fork supports that.
- One request logger. Today `adl_logger.py` writes Azure Blob and the prototype
  added `s3_logger.py` beside it. The chart needs one logger in the LiteLLM
  image that writes the same record, credential redaction and key layout
  (`logs/<yyyy>/<mm>/<dd>/<request_id>.json`, see the docstring of
  `adl_logger.py`) to either protocol, so logs written before and after a move
  read the same. Azure mounts the logger file at deploy time, so the same file
  must keep working when mounted. `spend_logger` keeps writing its
  `LLMOXIE_SPEND` line to stdout.

### PostgreSQL

Five databases: LiteLLM, MLflow, Keycloak, console and knowledge hub. Their
names are values, because the Azure server's existing names must be usable
(`decisions/rebrand-keeps-deployed-identifiers`).

- **Bundled.** A CloudNativePG `Cluster`, PostgreSQL 17, three instances by
  default and one for the local stack.
- **Site's own.** A Secret with host, port, admin login, SSL mode and an
  optional CA bundle. A setup Job creates missing databases and a login per
  service, as `services/console/db_setup.py` and `docker/create_service_dbs.sql`
  do today. A site that creates them itself turns the Job off and supplies the
  logins.
- **Logins.** Each service has its own login by default. An install on an
  existing database may give every service the same login, as Azure does today.
  Moving that install to separate logins belongs to the production-move design.
- **TLS** to a managed server is required to work, including certificate
  checking with a supplied CA.

### Object storage

Four consumers: the request logger, MLflow artifacts, the backup script and the
knowledge hub.

- **Bundled.** One RustFS pod on one volume, S3 protocol, no redundancy.
- **Site's own, S3.** An endpoint (empty for AWS S3), region and a key Secret.
  GCS through its S3-compatible interface is expected to work and is untested.
- **Site's own, Azure Blob.** A connection-string Secret, as the Azure stack
  uses today. Existing MLflow experiments keep their `wasbs://` locations, which
  is why the AKS install can keep both its database and its storage account.
- Each consumer creates its bucket or container only when it is missing.
- **MLflow artifact access** (agent's call). With bundled storage, clients
  outside the cluster cannot reach the store, so MLflow serves artifacts through
  the tracking server. With a site's own store the existing direct access stays.
- **The knowledge hub speaks only Azure Blob today.** It needs S3 support in
  `uw-ssec/okf-hub` before it can run on bundled storage or any non-Azure site.
  Until then the chart refuses to turn the hub on unless storage is Azure Blob.

### Redis

Valkey, one replica, no persistence: it holds rate-limit and budget counters
only. A site's own Redis takes host, port, a password Secret and a TLS switch
(Azure Managed Redis is TLS only, on port 10000).

### Console

`console-web` and `console-broker` Deployments from the `llmoxie-console` image,
plus the database setup Job. Settings mirror
`src/llmoxie/infrastructure/resources/console.py` and the local stack.

- **What it needs.** The same conditions `_validate_console` and
  `_validate_knowledge_hub` in `config/schema.py` enforce for Azure: the console
  needs the edge, sign-in, the LiteLLM login, an admin hostname, admin subjects
  and mail; the hub needs the console and sign-in. The chart refuses the
  combinations they refuse.
- **Admin subjects are Keycloak user ids,** so the console is turned on in a
  second step, after sign-in is running and the first admin account exists, as
  on Azure.

- **The broker's LiteLLM admin key.** `init_admin_key.py` is the only console
  piece that sees the master key; it writes a key file the broker reads, and
  deletes earlier broker keys when it makes a new one. On Kubernetes the key
  must reach every broker replica, must not need shared read-write-many storage,
  and the master key must stay out of the broker. Agent's preference: the job
  writes one named Secret, with a Role limited to that Secret. The builder may
  choose another way that meets the three conditions. An init container per
  broker pod does not: each new pod would delete the others' key.
- **Mail.** The broker sends through SMTP or Azure Communication Services. Its
  SMTP path takes only a host and port, with no TLS or login, which is enough
  for a local inbox but not for a real provider. Supporting a real SMTP server
  is a console change in stage 3.

### Knowledge hub

One Deployment from the `okf-hub` image, internal only, reached as MCP tools
through LiteLLM. Its vault master key encrypts what it stores and can never
change, so it has the same custody rule as the LiteLLM salt key. See Object
storage for its storage limit.

### Secrets

- Every secret is read from a Kubernetes Secret, and every one accepts a Secret
  that already exists.
- One switch generates whatever is missing inside the cluster and keeps it
  across upgrades. It is for the local and CI stacks. Without it, a missing
  required Secret stops the install with a message naming it.
- **LiteLLM keys.** One Secret with `master-key` and `salt-key`. The salt key
  never changes. Exception: a database that already holds credentials encrypted
  under the master key must not get a fresh salt key
  (`requirements/litellm-master-and-salt-key`, #200). The chart therefore
  accepts an install with no salt key when the operator says so explicitly. The
  AKS install on the existing server needs this.
- **Kept outside the cluster by the site:** the LiteLLM salt key, the knowledge
  hub vault key, and the values the chart was installed with. The backup and
  restore documentation says so.
- How a Secret travels from a site's secret store into the cluster is the site's
  choice. On Azure the Pulumi module does it (project 3).

### Backups and restore

- **Destination.** Configured separately from application storage, S3 or Azure
  Blob. With backups on and no destination the chart refuses to install, and it
  refuses its own bundled store. Turning backups off is an explicit choice.
- **Bundled PostgreSQL.** CloudNativePG continuous backup to the destination,
  which gives point-in-time restore. The builder confirms the mechanism the
  pinned operator supports; the in-tree object-store backup has been giving way
  to a plugin.
- **Site's own PostgreSQL.** The server's own point-in-time restore is the
  site's, or the cloud module's. The `pg_dump` job is on by default as the
  off-server copy, as on Azure today.
- **`pg_dump` job.** One per database, optional with bundled PostgreSQL. The
  dump client's major version must equal the server's: the Azure server is 16
  and the bundled one is 17, so the backup image must offer both.
- **What a restore promises** (decided by the maintainer on 2026-12-03). All
  five databases come back as they were at one moment, through point-in-time
  restore: CloudNativePG's for bundled PostgreSQL, the server's own for a site's
  PostgreSQL. That keeps the console's rows consistent with the LiteLLM keys and
  Keycloak clients they point at.
- **What it does not promise.**
  - The `pg_dump` job is a last resort. It dumps each database at a different
    moment, and only the LiteLLM dump restore is drilled; the runbook says the
    others may not line up.
  - Objects on the bundled RustFS (MLflow artifacts, request logs, hub
    documents) are not backed up. The runbook says so, and says that a site
    which needs them to survive uses its own storage.
- **Restore.** A documented runbook plus a Job the chart renders on request. The
  November drill (`scripts/k3s/restore_drill.py` on branch `llmoxie-helm`)
  proved the `pg_dump` procedure and what it needs: the dump, the old salt key
  and the values.
- **Drills in CI.**
  - _Point-in-time, bundled PostgreSQL:_ seeds a virtual key, a database-stored
    model, an organization in the console and a sign-in account; rebuilds the
    cluster; restores. It passes only when the key and the model work, the
    account signs in, and the console shows the organization. The console and
    sign-in parts join the drill in the stages that add them.
  - _`pg_dump`, LiteLLM only:_ passes when the virtual key and the stored model
    work after the cluster is rebuilt.
  - A managed server's point-in-time restore cannot be drilled locally. It is a
    per-cloud runbook, written with that cloud's module.

### Monitoring

Decided by the maintainer on 2026-12-03: the Prometheus operator is the one
alerting path. The chart does not install it (see What a cluster must already
have); it ships the objects the operator reads.

- **Metrics.** Traefik, CloudNativePG and Keycloak export Prometheus metrics.
  Pod restarts and failed jobs come from the cluster's Kubernetes metrics
  exporter. Whether the LiteLLM fork exposes metrics is not checked, and nothing
  here depends on it.
- **Scrape targets.** The chart creates the operator's monitor objects for each
  piece that exports metrics. A site's Prometheus picks monitors and rules by
  label, so the labels on these objects are a value the site sets.
- **Alert rules.** One rule file in PromQL, emitted as the operator's rule
  object, with the alert names `monitoring.alerts` uses today: `gateway_errors`,
  `gateway_latency`, `replica_restarts`, `db_storage`, `db_cpu`,
  `backup_job_failures`. Thresholds are values.
- **Notification** (agent's call). The chart can create a namespaced
  Alertmanager route for its own alerts, with the receiver (an SMTP server or a
  webhook) read from a Secret. A site that routes alerts itself leaves it off.
  Which receiver the AKS install uses is settled in project 3: project memory
  records that mail through Azure Communication Services SMTP needs a role
  assignment the deployer cannot make.
- **Dashboards** (decided by the maintainer on 2026-12-03). The chart ships
  Grafana dashboards as ConfigMaps in its own namespace, carrying the label
  Grafana's loader watches for; that label is a value, like the monitor labels.
  The first set covers what the alerts cover: gateway requests, errors and
  latency from Traefik, database storage and CPU, pod restarts, and backup job
  results. They can be turned off separately from the rest of monitoring, for
  clusters with no Grafana. Spend per team is left out until LiteLLM's own
  metrics are shown to work on the fork.
- **On by default** (decided by the maintainer on 2026-12-03). With monitoring
  on and the operator's kinds missing, the chart stops with a message that names
  the prerequisite and the switch that turns monitoring off.
- **Reaching Grafana** (decided by the maintainer on 2026-12-03: the chart sets
  this up, and Grafana is for llmoxie admins only; how is the agent's call).
  Grafana stays where the cluster installed it. When a Grafana hostname is
  given, the chart:
  - routes that hostname through the Traefik edge to Grafana's Service, whose
    address is a value because it lives in another namespace;
  - puts a third login gate in front of it, the same way as the LiteLLM admin
    host, letting in only people with the admin role;
  - adds to the realm a client for the gate and a client for Grafana's own
    sign-in.
  - **Who counts as an admin** (decided by the maintainer on 2026-12-03, for
    now). The realm role `litellm-admin`: it gates the LiteLLM admin host and
    makes a person `proxy_admin`. No new role is added. Nobody else gets any
    access to Grafana, read-only included. This is not the same as a console
    admin, which is a list of Keycloak user ids in the console's settings
    (`CONSOLE_ADMIN_SUBJECTS`), so a console admin without the role is refused.
    Making one role mark an admin everywhere is a follow-up (see Follow-ups).
  - Both layers are used, as for LiteLLM's UI. The gate keeps Grafana's own
    pages off the internet. Grafana's own Keycloak sign-in then checks the same
    role itself, makes that person a Grafana admin, and refuses anyone without
    it. A gate alone would mean Grafana trusting a header, which any pod that
    can reach Grafana could forge.
  - With sign-in off, the Grafana hostname is limited to the admin IP list, like
    MLflow, and Grafana's own login applies.
  - The chart requires the edge for this, and refuses a Grafana hostname without
    it.
- **What is set where Grafana is installed.** Grafana's own settings are not the
  chart's to write: its public address, the Keycloak sign-in (client, endpoints,
  role mapping) and turning off its login form. The chart's documentation gives
  the exact settings, the local script applies them on k3d, and project 3
  applies them on AKS. Grafana reads its client secret in its own namespace, so
  that Secret exists in both namespaces; the site creates both, as with every
  other secret.
- **Held-equal tests.** The Azure renderers have no Grafana host or clients, so
  the edge and realm comparisons are made with no Grafana hostname set.
- **Not covered here.**
  - A cluster that is down cannot alert on itself. The check from outside is the
    cloud module's.
  - The budget is the cloud module's.
  - `llm_spend` reads a log line, so it is not a metric rule. It stays a
    per-cloud log alert unless LiteLLM's own metrics prove usable.
- **NIC.** Its foundation ships an OpenTelemetry collector, not this operator,
  so a NIC cluster needs the operator added before monitoring can be on.
- **The Container Apps deployment keeps its Azure Monitor alerts** until it
  retires.

### Network policy

Agent's call. An optional policy set, on by default, that lets only Traefik
reach the web-facing pods, lets only named namespaces or pods connect to LiteLLM
without passing Traefik, and lets the cluster's Prometheus reach the metrics
ports. This closes the gap recorded for the Azure edge, where other workloads
can reach LiteLLM and MLflow without passing Traefik, and it is where the
JupyterHub hookup will plug in.

A network policy filters by pod and port, not by path. A named caller therefore
reaches every LiteLLM route, the management routes included, with none of the
edge's path rules or rate limits; only the key it holds limits what it can do.
Every other workload reaches LiteLLM through Traefik, where the gateway host
exposes the AI paths alone.

Each allowed caller is a namespace selector with an optional pod selector, never
a namespace alone. A standard JupyterHub install runs the hub pod and every
user's notebook pod in one namespace, so allowing that namespace would give
notebooks the same direct access as the hub. The hub is allowed by its pod label
(`component: hub` in the Zero to JupyterHub chart).

### Workload settings

Every pod sets resource requests and limits, runs as non-root with the tightest
security context its image allows, and sets `enableServiceLinks: false` (a
Service named `mlflow` otherwise sets `MLFLOW_PORT` and breaks `mlflow server`).
Pieces that run more than one replica get a disruption budget.

### Packaging

- The chart lives in `charts/llmoxie`. Its version follows the repository's
  release version, and it is published as an OCI artifact to GHCR by the release
  workflow.
- Images are pinned by digest in the chart's values and updated at release.
- A values schema rejects bad input early, in place of the checks the pydantic
  schema does for the Azure config. Invalid combinations fail at render time
  with a message that says what to change.
- Documentation on the docs site: install, values reference, backup and restore
  runbook, and upgrade notes.

## Local and CI stack

- **k3d** (k3s in Docker), with k3s's own Traefik turned off so the chart's edge
  is the entry point. Kubeconfigs are written inside the repository and never
  merged into `~/.kube/config`.
- **Two clusters.** `llmoxie` runs the release. A second cluster stands in for
  what a site keeps outside: the backup store, and for the second configuration
  below a PostgreSQL 16, Azurite and a Redis.
- **Two configurations are tested**, so "site's own" modes are proven without a
  cloud:
  - _Bundled:_ everything bundled, console and hub as far as hub storage allows.
  - _Site's own:_ PostgreSQL, Redis and Azure Blob storage from the second
    cluster. This is the shape of the AKS install.
- **Service images are built from the local Dockerfiles** and made available to
  the cluster, so a Dockerfile change is tested before it is published.
- **Tests.**
  - Render tests: lint, schema, every mode combination, and the two
    held-equal-to-Azure tests.
  - A pytest suite that runs against any kubeconfig, grown from the prototype's
    smoke script, following NIC's ADR-0017. Project 3 reuses it against AKS.
  - The console's end-to-end suite (`services/console/tests`), which today runs
    against compose. It reads request logs through an Azure connection string
    and its knowledge tests need a running hub, so as written it can pass only
    on the site's own configuration. Stage 3 makes its request-log check work on
    either protocol and skips the knowledge tests when the hub is off, so it
    also runs on the bundled configuration (agent's call).
  - The restore drills.
  - An alert test: the local script installs the Prometheus operator stack, a
    forced failure makes one alert fire, and it arrives at a test receiver. The
    same run checks that Grafana has loaded the chart's dashboards and that
    every query in them returns data, that the Grafana hostname sends a
    signed-out visitor to Keycloak, that a signed-in person without the admin
    role is refused, and that an admin reaches a dashboard.
- **Gates run in CI, on amd64.** The default `up` task starts the bundled
  configuration; a second task starts the site's own one.
- **docker-compose is removed** when the console suite passes in CI on k3d, in
  full on the site's own configuration and with the knowledge tests skipped on
  the bundled one: `docker/docker-compose.yml`, the files only it uses, the
  compose pixi tasks, the `console-e2e` CI job, and the local-stack
  documentation are replaced. The Dockerfiles stay, and so does
  `docker/config.yaml`, which is also the base of Azure's LiteLLM config. The
  task that deletes the stack's data keeps the "ask first" rule in `AGENTS.md`.

Traps already known, from the November prototype (recorded on that branch in
`knowledge/facts/k3d-local-stack-traps.md` and its design draft): k3s can fail
on first boot while k3d reports success; the kubelet deletes host-loaded images
under disk pressure; a second cluster's name resolves only after a minute or
two; nothing creates buckets unless a consumer does.

New traps to resolve early:

- **Pods must reach the public hostnames.** The console suite and the hub use
  the same `*.localhost` names as a browser. Compose did this with network
  aliases on Traefik; the cluster needs an equivalent, set up by the local
  script, not the chart.
- **Three images are amd64 only** (`llmoxie-litellm`, `llmoxie-console`,
  `okf-hub`), and two of them are built in other repositories. Project memory
  (`decisions/local-console-stack-in-compose`) records that building the LiteLLM
  image under emulation on Apple Silicon timed out, so compose has the same
  limit today. Agent's call: every stage's gate is CI on amd64. On an arm64
  laptop the stack pulls the published amd64 images and runs them under
  emulation, and building those images locally is for amd64 hosts. arm64 builds
  of the fork and the hub are follow-up issues in their own repositories, not
  part of this work.

## Stages

Build order, not releases. The first published chart contains all three.

1. **Core.** LiteLLM, MLflow, PostgreSQL (both modes), Redis, object storage
   (all three modes), backups, restore drills, secrets, the unified request
   logger, the local stack with both configurations, render tests and the
   kubeconfig suite. Done when both configurations pass the suite and the drills
   in CI.
2. **Edge and sign-in.** Traefik with TLS, Keycloak, the realm Job, the login
   gates, network policy, and the two held-equal-to-Azure tests. Done when the
   suite proves the allowlist, the gates and the client-IP rules through the
   edge on k3d.
3. **Console, hub and monitoring.** The console and its jobs, mail, the hub, the
   scrape targets, alert rules, Alertmanager route and dashboards, packaging and
   documentation, then compose removal. Done when the console suite and the
   alert test pass on k3d in CI and the chart is published.

## Dependencies outside this repository

- `uw-ssec/okf-hub`: S3 support, before the hub can run off Azure Blob.
- Wanted, not blocking: arm64 builds of the LiteLLM fork and the hub.

## Follow-ups

To be filed as their own issues; not part of this work.

- **One admin role for everything.** Today an llmoxie admin is marked two ways:
  the `litellm-admin` realm role and the console's list of user ids. A single
  realm role that the console reads from the token would replace both. It
  changes the console's code and the live realm on Azure, so it needs its own
  design.

## Not affected

- `llmoxie infra` and the Pulumi program for Container Apps keep working
  unchanged through all three stages. The Python Traefik and realm renderers
  stay until that deployment retires.
- The Azure Blob paths in the logger, MLflow image and backup script stay
  supported.

## Left to the builder

- Value names and layout, template and helper structure, and pixi task names.
- Whether any code from the `llmoxie-helm` prototype is reused. That branch
  predates the rename, the console, Keycloak and the edge, so new work starts
  from `main`.
- How the single source for the public path list is shared between the chart and
  Python.
- How images reach the local cluster (import or a local registry).
- Where the restore drills run (every pull request or on a schedule).
- The items marked "the builder verifies" or "the builder checks" above:
  certificate reload, the CloudNativePG backup mechanism, LiteLLM migrations
  with several replicas, amd64 images on arm64, and in-cluster name resolution.

## Project memory

The November decisions live only on branch `llmoxie-helm` as OKF concepts
(`decisions/rustfs-bundled-object-store`,
`decisions/litellm-keys-in-site-secret-store`,
`requirements/backups-outside-the-cluster`,
`facts/litellm-restore-drill-results`, `facts/k3d-local-stack-traps`). The first
task of the work is to record them on the working branch through the `okf` CLI,
with the RustFS decision updated for the Azure Blob change, and to add the
decisions made on 2026-12-03. `decisions/local-console-stack-in-compose` is
updated when compose is removed.
