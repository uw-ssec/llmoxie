# Keycloak and the logins

**Load when:** working on Keycloak (`resources/keycloak.py`,
`resources/keycloak_realm.py`, `keycloak.*`): the realm, its clients and roles,
the oauth2-proxy logins, LiteLLM SSO or the realm job.

Every deploy, `az` command and hostname bind in this file changes live
infrastructure, so the safety rules in
[infrastructure.md](infrastructure.md#safety-first) apply to all of them: get
explicit human approval first.

`keycloak.enabled` (off by default, and it needs `edge.enabled`) adds Keycloak
behind the edge, a Container Apps Job that applies the realm from the YAML, and
an oauth2-proxy login app in front of each of the MLflow and LiteLLM UIs that
turns its login on. Design:
`docs/superpowers/specs/2026-11-13-keycloak-azure-design.md`, stage 2. Source:
`resources/keycloak.py` (apps and job), `resources/keycloak_realm.py` (realm
document), `resources/traefik.py` (login routes).

- **Keycloak** is a Container App with internal ingress, on its own public
  hostname (`keycloak.hostname`, which must be in `edge.custom_domains`). It
  runs Keycloak 26.5.5 from `docker/dockerfiles/keycloak.dockerfile`: optimized
  (`start --optimized`), `--cache=local`, one replica. With the local cache
  there is no clustering, and the real-container run showed no JGroups lines.
  Its database is `keycloak_db` on the stack's Postgres server.
- **Edge routes on the Keycloak host**: `/realms/` and `/resources/` are open
  (rate limited). `/admin/` is allowed only from `keycloak.admin_allowed_ips`
  (empty closes it to everyone; `llmoxie infra validate` warns). Everything else
  there is 404.
- **Login apps** (`mlflow.login`, `litellm.login`, each `enabled` and `role`):
  oauth2-proxy v7.15.6 apps behind the edge. MLflow's default role is
  `mlflow-user`, LiteLLM's is `litellm-admin`. A request with the login cookie
  is sent through ForwardAuth from any IP. On MLflow's host a bearer token from
  `llmaven-cli` also passes oauth2-proxy's check. On LiteLLM's host a bearer key
  with no session passes only from `litellm.admin_allowed_ips`, as before. The
  `/oauth2/` routes on both hosts are rate limited like the other public routes.
  LiteLLM's exact public inference and health paths are routed before any login
  check, so a key in any header still works there. On every other path a request
  needs a Keycloak session unless it carries `Authorization: Bearer` from an
  allowlisted IP. Requests whose path contains `%`, a backslash, a NUL or `;`,
  and anything under the LiteLLM UI and login paths (`LITELLM_UI_PATHS` in
  `resources/traefik.py`), always need a session, from any IP. So admin scripts
  that use encoded paths (for example `/v1/models/openai%2Fgpt-4o`, or Bedrock
  ARNs with `%3A`) or other key headers (`x-litellm-api-key`, `api-key`,
  `x-api-key`, a lowercase `bearer`) on a non-public path now get sent to the
  login. Change them to a plain path and `Authorization: Bearer`, or run them
  from a session.
- **Trust boundary.** Keycloak and the two login apps, like LiteLLM and MLflow,
  are internal-ingress apps. Any workload in the Container Apps environment can
  reach them without passing Traefik. This is the same open decision as in
  [Traefik edge in front of the stack](infrastructure-traefik.md#traefik-edge-in-front-of-the-stack).

```yaml
keycloak:
  enabled: true
  hostname: auth.example.org # in edge.custom_domains; differs from the apps'
  admin_allowed_ips: [203.0.113.0/24]
  realm:
    name: llmoxie # permanent, see below
    secret_refs: {} # env var name -> Key Vault secret name
    overrides: {} # realm JSON merged over the stack's realm
  image: ghcr.io/uw-ssec/llmoxie-keycloak:<tag>@sha256:<digest> # required, below
  # config_cli_image, oauth2_proxy_image, cpu (1.0), memory (2Gi),
  # revision_suffix and refresh_trigger are optional
mlflow:
  login: { enabled: true } # role defaults to mlflow-user
litellm:
  login: { enabled: true } # role defaults to litellm-admin
```

`config_cli_image` (keycloak-config-cli 6.5.1-26.5.5) and `oauth2_proxy_image`
(v7.15.6) are pinned by digest, and the schema refuses an image that isn't
`<name>:<tag>@sha256:<64 hex>`. `keycloak.image` is held to the same rule once
`keycloak.enabled` is true, because Keycloak's database migrations are one-way.
Its default is the moving `:latest` tag, which is fine while Keycloak is off, so
enabling Keycloak means setting `keycloak.image` to a built tag and its digest.

**Validation errors** (raised when the config loads):

- `<app>.login.enabled is true but keycloak.enabled is false`.
- `keycloak.enabled needs edge.enabled`.
- `keycloak.enabled is true but keycloak.hostname is not set`, and
  `keycloak.hostname ... is not listed in edge.custom_domains`.
- `keycloak.hostname and <app>.hostname are both ...`: the hostnames must
  differ.
- `realm.overrides.clients redefines the stack's client ...` (the stack owns
  `mlflow-gate`, `litellm-gate`, `litellm`, `llmaven-cli`, `console`,
  `console-provisioner` and `console-knowledge`, the last three even with the
  console and hub off), and `... has clientId ... with a $( substitution`.
- `Azure caps these names at 32 characters: ... Shorten project.name.` for the
  Keycloak app, the realm job and the login apps.
- `Image ... must be pinned as <name>:<tag>@sha256:<64 hex digits>` (named
  `keycloak.image`, `keycloak.config_cli_image` or
  `keycloak.oauth2_proxy_image`).
- `<app>.login.enabled is true but <app>.enabled is false`.
- `realm.name cannot be 'master'`.
- `realm.overrides sets 'realm'` (or `'id'`): that would rename the imported
  realm; set `keycloak.realm.name` instead.
- `realm.secret_refs uses reserved env var names`: names starting with
  `KEYCLOAK_`, `IMPORT_` or `KC_CLIENT_SECRET_`, and `REALM_DOCUMENT_SHA256`,
  are set by the realm job itself.

`keycloak_db` is added to `database.databases` automatically. That also creates
an unused `postgres://` connection-string secret for it; it is harmless. The
database resource is retained on delete, as are `console_db` and `okf_hub`
(`RETAINED_DATABASES` in `resources/database.py`): turning `keycloak.enabled`
off leaves `keycloak_db`, with its users, credentials and grants, on the server.

**Secrets** (Key Vault; the stack generates all of them):
`keycloak-admin-password`, `keycloak-db-url`, `keycloak-db-username`,
`keycloak-db-password`, `keycloak-client-mlflow-gate`,
`keycloak-client-litellm-gate`, `keycloak-client-litellm`,
`keycloak-client-llmaven-cli`, `oauth2-proxy-cookie-mlflow` and
`oauth2-proxy-cookie-litellm`. The client and cookie secrets exist only for the
logins that are on. The bootstrap admin user is `admin`; its password is in
`keycloak-admin-password`. **Don't delete it**, even though Keycloak's admin
console asks you to replace the "temporary admin user": the realm job signs in
as `admin` with that password on every deploy, so the next deploy would fail at
the realm import. For a personal admin, add a user in the `master` realm with
the `admin` realm role and keep `admin` for the job.

**Realm management.** The realm is a document rendered from the config
(`keycloak_realm.py`) and applied by keycloak-config-cli in a Container Apps Job
(`<project.name>-realm-<env>`), not at Keycloak startup.

- It runs with `IMPORT_MANAGED_*=no-delete`: clients, roles, identity providers,
  groups and client scopes that aren't in the document are left alone. The
  console's per-organization clients, created at runtime, survive every import.
  Because nothing is deleted, removing a client from the document does not
  remove it from Keycloak. Delete it by hand in the admin console.
- It merges client attributes. Removing an attribute from the document does not
  clear it in an already-imported realm; set it to `""` explicitly instead.
- `realm.overrides` is merged over the stack's realm, lists by key, and cannot
  redefine the seven stack clients. Add other clients under a new `clientId`.
- `realm.secret_refs` maps an env var name to a Key Vault secret name, for
  operator secrets the document references as `$(env:NAME)`, such as a CILogon
  client secret.
- CILogon comes later, per environment, as an `identityProviders` entry in
  `realm.overrides`, brokered through Keycloak (spec "Identity providers
  later"). Nothing in the stack depends on it.
- **The realm name is permanent.** It is part of the token issuer
  `https://<keycloak.hostname>/realms/<name>`, so renaming it breaks every
  client. `llmoxie infra deploy` refuses a changed name with
  `keycloak.realm.name is '<new>' but the stack deployed realm '<old>'`; set it
  back.
- The `llmaven-cli` service account holds `mlflow-user`. It has a placeholder
  verified email, `llmaven-cli@service.invalid`, because oauth2-proxy refuses a
  token without a verified email (the first real-container run proved this).

**The realm job during `deploy`.** After a successful `up`,
`llmoxie infra deploy` starts the realm job and waits for it (up to 600 s). It
does this also after an `up` with no changes, and never on `--preview`. If the
job fails or doesn't finish, the deploy raises
`Infrastructure deployed, but the Keycloak realm was not applied: ...`. If the
job ends Failed, Stopped or Degraded, the message carries Azure's reason and
message and the command
`az containerapp job logs show ... --container realm-import` (it needs the
`containerapp` CLI extension). If it outlasts the 600 s, the message carries
that logs command and also `az containerapp job execution show` for the status.
Fix the cause and run `deploy` again; the import is repeatable.

**Backups.** `keycloak_db` is on the Postgres server's point-in-time backups.
The retention is `database.backup_retention_days` (7 to 35), which defaults to 7
for dev, 14 for staging and 35 for prod in `config/defaults.py`; check the
deployed config for the real value. A restore brings back the whole server's
state at that time, including the realm's users and sessions.

**LiteLLM SSO.** With `litellm.login.enabled`, LiteLLM's Admin UI signs in
through the `litellm` client. LiteLLM must be the uw-ssec fork build (see
`docker/dockerfiles/litellm.dockerfile`): it is published for amd64 only, so
Apple Silicon hosts need emulation. The Dockerfile imports `mlflow` and
`litellm.proxy.proxy_server` together at build time (under `timeout 600`), so an
image that can't import them fails in CI; that import has not been run locally.
The stack sets `GENERIC_ROLE_MAPPINGS_GROUP_CLAIM=realm_access.roles` and
`GENERIC_ROLE_MAPPINGS_ROLES` mapping `proxy_admin` to `litellm.login.role`.
LiteLLM updates the role on every login. **Revocation.** Each login app
refreshes its session with Keycloak every minute
(`OAUTH2_PROXY_COOKIE_REFRESH=1m`, below Keycloak's 5-minute access-token
lifespan) and caps the cookie at 10 hours (`OAUTH2_PROXY_COOKIE_EXPIRE=10h`,
Keycloak's default SSO session max). On a refresh, oauth2-proxy's
`keycloak-oidc` provider re-reads the roles from the new tokens, and a user who
was disabled or whose Keycloak session ended is signed out. So removing
`mlflow-user` or `litellm-admin`, or disabling a user, ends their gate access
within about a minute (read in oauth2-proxy v7.15.6; not yet run against
staging, see "Staging checks"). It does not demote `proxy_admin` in LiteLLM's
database, and API keys they minted earlier keep the role LiteLLM gave them.
Revoke those keys too.

**One sign-in, SSO only.** With `litellm.login.enabled` the stack also sets
`AUTO_REDIRECT_UI_LOGIN_TO_SSO=true`, so LiteLLM's own login page goes straight
to Keycloak, which already has the gate's session, and adds
`general_settings.disable_password_login_when_sso_enabled: true` to the mounted
LiteLLM config (`apply_sso_only_login` in `resources/helpers.py`). The second
turns off LiteLLM's username/password form, which otherwise accepts the master
key as an admin password; LiteLLM shows an "Environment-credential login is
enabled" banner while that form is live. An operator's own value for either
wins. The master key still works on the API.

**Master key and salt key.** LiteLLM refuses to start without a master key, so
it can't be turned off; the most you can do is make it a break-glass secret that
only Key Vault holds, with admins using their own virtual keys. LiteLLM also
encrypts what it stores in its database (models, credentials) with
`LITELLM_SALT_KEY`, falling back to the master key when that is unset (fork
`get_salt_key()` in `litellm/proxy/common_utils/encrypt_decrypt_utils.py`). A
salt key added to a database with stored values must equal the master key's
current value; a fresh one makes every stored value unreadable (#200, and "never
add a fresh salt key" in project memory). Once set it never changes.
`llmoxie infra validate` warns when the LiteLLM config has
`store_model_in_db: true` and `LITELLM_SALT_KEY` is in neither
`litellm.env_vars` nor `litellm.key_vault_secret_refs`. Dev has the salt key as
Key Vault secret `litellm-salt-key` since 2026-11-15.

After the salt key is set, rotate the master key **only by changing its value**
(the `litellm-master-key` secret, then a deploy). The fork's startup migration
sees the salt key and leaves stored values alone (`master_key_migration.py`).
Don't use `/key/regenerate` with `new_master_key`: in the fork it re-encrypts
stored models, `environment_variables` and MCP server credentials with the new
master key while decryption keeps reading the salt key (only guardrail params
check for it), which would corrupt them. That is read in the fork's
`key_management_endpoints.py`, not tested. The rotation itself, and moving
`infra extract` off the master key, are still to do on dev.

**`llmoxie infra extract`.** To pass the MLflow login, put both of these in the
env file, next to `LLMOXIE_SECRETS_MLFLOW_TRACKING_URI` (the public MLflow URL):
`LLMOXIE_SECRETS_KEYCLOAK_TOKEN_URL` (the realm's token endpoint) and
`LLMOXIE_SECRETS_KEYCLOAK_CLI_CLIENT_SECRET` (copy it from Key Vault secret
`keycloak-client-llmaven-cli`). Set both or neither. The extract refreshes the
token before it expires. The CLI no longer prints local variables in error
tracebacks (`pretty_exceptions_show_locals` is off), so secrets from env files
can't appear there.

**Rollout** (spec 2.10; changes live infrastructure, so it is the owner's to
run, and nothing here is run by an agent). Stage 1 (the edge) must be live on
the environment first. Staging first, then ISS and prod:

0. Take a recent `pg_dump` of `litellm_db`. LiteLLM's Prisma migrations are
   one-way (see "stay on the OSS LiteLLM gateway" in project memory), so a
   rollback of the image means restoring that dump.
1. Release with the fork LiteLLM image (the one in
   `docker/dockerfiles/litellm.dockerfile`) and deploy it, before turning
   `litellm.login` on. Set `keycloak.image` to a built tag and its digest.
2. Deploy with `keycloak.enabled: true` and both `login.enabled: false`.
   Keycloak and the realm job come up; nothing is gated yet. The Keycloak
   hostname must be bound before this deploy, because the config has to list it
   in `edge.custom_domains` with an existing certificate. On dev (2026-11-15):
   add a DNS-only CNAME to the Traefik app's FQDN and the `asuid.<host>` TXT
   record (the environment's `customDomainVerificationId`), run
   `az containerapp hostname add` on the Traefik app, then
   `az containerapp hostname bind --validation-method CNAME`. The first bind
   failed with `CertificateProvisioningError` while the managed certificate was
   Pending; a few minutes later it was Succeeded and a second bind worked. Put
   the certificate's name in `edge.custom_domains`, then deploy. Check that the
   issuer
   `https://<keycloak.hostname>/realms/<name>/.well-known/openid-configuration`
   answers. With the logins off the realm has no `mlflow-user` or
   `litellm-admin` role and no `llmaven-cli` client yet, and no client secrets
   exist, so those cannot be done here. From an IP in
   `keycloak.admin_allowed_ips`, sign in to the admin console as `admin` and
   create the administrators' users **in the `<keycloak.realm.name>` realm, not
   `master`**. Give each an email with "Email verified" on and set a password:
   the realm requires a verified email and no SMTP is configured, and
   oauth2-proxy also refuses an unverified email.
3. Turn `mlflow.login.enabled` and `litellm.login.enabled` on and deploy. Move
   admin scripts off encoded paths and non-`Authorization` key headers first
   (see "Login apps" above). This deploy creates the roles, the clients and
   their secrets, and turns the logins on. **From this deploy until step 4, the
   MLflow and LiteLLM UIs refuse everyone**, because no user holds the role yet.
   API keys on LiteLLM's public paths keep working.
4. Immediately grant `mlflow-user` and `litellm-admin` to the administrators in
   the admin console, and copy the `llmaven-cli` secret from Key Vault
   (`keycloak-client-llmaven-cli`) into the operators' env files (above).
5. Run the "Staging checks" below.

**Rollback.** Turn the logins off first and keep `keycloak.enabled: true`:
deploy with both `login.enabled: false`. That removes the login apps and their
routes, and the UIs go back to stage 1's behavior. It also deletes each login's
Key Vault secrets (its client and cookie secrets); whether Key Vault's
soft-delete blocks creating a secret of the same name again when the login is
turned back on is unverified, so check on staging before relying on it. Turning
`keycloak.enabled` off after that removes the Keycloak app, the realm job and
the Keycloak secrets, but not `keycloak_db`: the database is retained on the
server, with its users, credentials and grants. The retained database is no
longer in Pulumi state, so turning Keycloak on again would try to create it
again and fail until it is imported into the stack (`pulumi import`); that path
is unverified. Don't turn Keycloak off while a login is on (the config is
refused). Rolling LiteLLM back from the fork image is a separate step and needs
the `pg_dump` from step 0.

**Staging checks** (what the local run could not show; see also "What was
tested"). Dev ran the LiteLLM half on 2026-11-15, with MLflow off:

- A real LiteLLM Admin UI SSO login on the fork build. It exercises LiteLLM's
  call to Keycloak's userinfo on the internal address with a token whose issuer
  is the public one. **Shown on dev**: one Keycloak sign-in lands in the Admin
  UI as `proxy_admin`, once the fork build had the redirect fix (#13).
- The realm job on a fresh stack finishes within its 300 s availability wait
  (`KEYCLOAK_AVAILABILITYCHECK_TIMEOUT`), when Keycloak is still on its first
  boot and migrating its database. **Shown on dev**: the first run finished in
  under 70 s.
- The first realm import with the administrators created as in step 2, then a
  sign-in with each. **Shown on dev** for one administrator on LiteLLM.
- Role removal: remove `mlflow-user` (or `litellm-admin`) from a signed-in user;
  their next request after the one-minute refresh gets 403. Not yet run.
- The MLflow login, including the `llmaven-cli` bearer. Not run on dev, where
  MLflow is off.

**What was tested** (a local run with the real Keycloak, keycloak-config-cli,
oauth2-proxy and Traefik images at the config's pinned versions, and `whoami`
stubs for LiteLLM and MLflow; 10/10 re-run cases as expected after two fixes).
Proven: the issuer is the public URL, and oauth2-proxy redeems codes against
Keycloak's internal address (never through the edge) while accepting tokens with
the public issuer; a browser login works for a user with the role on both hosts
and is refused for one without `litellm-admin` on LiteLLM (a browser session
without `mlflow-user` on MLflow was not tested); an `llmaven-cli` bearer passes
MLflow, and a bearer token for a user without `mlflow-user` gets 403; garbage
bearers go to the login; on LiteLLM, a bearer key passes only from the
allowlisted IP, and the UI and login paths, including `//ui/`, `/%75i/`,
`/ui%2F` and `;` forms, always go to the login; large sessions split into two
cookies and still match the route; the Keycloak admin console is closed to other
IPs, including through `..`, `%2e%2e` and `;` path tricks; and a second realm
job run keeps client `org-demo`, created by hand, and changes nothing but the
order of built-in client scope lists in a Keycloak export. It used these dev
overrides: plain HTTP everywhere (insecure cookies, `http://` redirect URIs
patched in by hand), and an `X-Forwarded-For` header on each request to stand in
for Envoy. Still unverified and needing staging: TLS on the internal FQDNs,
Envoy as the real peer (with `KC_PROXY_HEADERS=xforwarded` and an `https`
forwarded protocol), the hostname move, what real LiteLLM and MLflow do with
forwarded requests, and a login against the real LiteLLM fork build (since shown
on dev for LiteLLM; see "Staging checks").
