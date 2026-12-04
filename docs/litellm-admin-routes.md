# Restricting LiteLLM admin routes

With `edge.enabled`, a standalone Traefik app is the only public entry point and
LiteLLM and MLflow move to internal ingress. It replaces the sidecar described
in the Sidecar section below, which stays for stacks that have not moved.
Setting both `edge.enabled` and `litellm.proxy.enabled` is refused.

```yaml
edge:
  enabled: true
  image: docker.io/library/traefik:v3.7.x@sha256:<digest>
  min_replicas: 2
  custom_domains: # every public hostname, bound to the Traefik app
    - { name: ai.example.org, certificate_name: ... }
    - { name: mlflow.example.org, certificate_name: ... }
  trusted_proxy_ips: [100.100.0.0/17] # required; see below
  rate_limit_average: 50
  rate_limit_burst: 100
litellm:
  hostname: ai.example.org
  admin_allowed_ips: [203.0.113.0/24]
mlflow:
  hostname: mlflow.example.org
```

`edge.trusted_proxy_ips` is required and has no default: a missing or empty
value is refused when the config loads. Set it to the range the environment's
Envoy peers connect from. In the workload-profile environment observed in
[#229](https://github.com/uw-ssec/llmoxie/issues/229) (ISS) that is
`100.100.0.0/17`, which is not `networking.container_apps_subnet`. Don't include
the replica range (`100.100.192.0/19` there): replicas must stay untrusted, or
one workload could forge an allowlisted `X-Forwarded-For`. Consumption-only
environments are untested, so find the peer range from the Traefik access log
(`edge.log_forwarded_for: true`, `ClientAddr`) before relying on it. A pinned
`edge.revision_suffix` is checked against the whole revision name
(`<app>--<suffix>-p<8 hex>`, at most 54 characters, where `<app>` is
`<project.name>-<project.environment>-traefik-<env>`); the error states how long
the suffix may be.

The deploy moves each hostname from its old app to Traefik and binds it to the
existing managed certificate named in `edge.custom_domains`. Each hostname is
down between its removal and its bind. A hostname whose managed certificate
doesn't exist yet still needs a manual `az containerapp hostname add` / `bind`.
Move callers of the backends' platform FQDNs before deploying, because they
break at that deploy. See "Traefik edge in front of the stack" in
[`.agents/rules/infrastructure-traefik.md`](https://github.com/uw-ssec/llmoxie/blob/main/.agents/rules/infrastructure-traefik.md#traefik-edge-in-front-of-the-stack)
for the trust model, validation errors and rollout, DNS, the two-deploy rollback
and the trust boundary: with the edge on, LiteLLM and MLflow are reachable from
inside the environment without passing Traefik's allowlist. Deploys and hostname
binds change live infrastructure and are the owner's to run. Rehearse staging in
the prod shape (edge off, sidecar on, hostnames bound) before turning the edge
on, check on the staging flip that MLflow accepts its internal hostname (if not,
set `MLFLOW_SERVER_ALLOWED_HOSTS` in `mlflow.env_vars`, keeping
`MLFLOW_HOST: "0.0.0.0"` there), and pin `edge.refresh_trigger`. Don't enable
the edge in prod until the staging client-IP checks there pass. With the edge
on, run `llmoxie infra extract --source mlflow` with
`LLMOXIE_SECRETS_MLFLOW_TRACKING_URI` set to the public MLflow URL
(`https://<mlflow.hostname>`) in your env file. To pass the MLflow login, also
set `LLMOXIE_SECRETS_KEYCLOAK_TOKEN_URL` (the realm's token endpoint) and
`LLMOXIE_SECRETS_KEYCLOAK_CLI_CLIENT_SECRET` (the `llmaven-cli` client secret)
there; set both or neither.

Keycloak sign-in (stage 2, off by default) goes further: `keycloak.enabled` adds
Keycloak behind the edge on its own hostname, applies a realm from the YAML with
keycloak-config-cli after each `infra deploy`, and `mlflow.login.enabled` /
`litellm.login.enabled` put a Keycloak login in front of the two UIs. On
LiteLLM's host (without `litellm.admin_hostname`; see "Gateway and admin hosts"
below), the exact public inference and health paths stay open, but any other
path needs a Keycloak session unless it carries `Authorization: Bearer` from an
allowlisted IP, and encoded paths (`%`, `;`, backslash) and the UI paths always
need one, so admin scripts that use them or other key headers must change.
Keycloak and the login apps are internal-ingress apps, like LiteLLM and MLflow,
so other workloads in the environment can reach them without passing Traefik.
The realm name is permanent, and `keycloak.image` must be pinned by digest once
Keycloak is on. Removing a role or disabling a user ends gate access within
about a minute; API keys minted earlier keep their LiteLLM role. See "Keycloak
and the logins" in
[`.agents/rules/infrastructure-keycloak.md`](https://github.com/uw-ssec/llmoxie/blob/main/.agents/rules/infrastructure-keycloak.md)
for config, secrets, rollout, rollback and what was tested locally versus still
unverified.

## Gateway and admin hosts

`litellm.admin_hostname` (unset by default) splits LiteLLM behind the edge into
two hosts. It must be listed in `edge.custom_domains` and differ from the
stack's other hostnames, and the console requires it.

- `litellm.hostname` becomes the **gateway**. It serves only the exact
  `litellm.public_paths` (rate limited) and `litellm.health_paths`. Every other
  path, including `/ui`, `/key/list`, `/sso/key/generate`, `/oauth2/start`, `/`
  and case, encoding or trailing-slash variants of the public paths, gets
  Traefik's 404 from any IP, with or without a key or a login cookie.
- `litellm.admin_hostname` is the **admin host**, with the rules the single host
  had for everything that isn't public. With `litellm.login.enabled`, a request
  needs a Keycloak session, or `Authorization: Bearer` from
  `litellm.admin_allowed_ips` outside the UI paths. Without the login, it needs
  a client IP in `litellm.admin_allowed_ips`. The inference paths aren't open
  there.
- LiteLLM's `PROXY_BASE_URL` and the login redirect URIs use the admin host.
  Scripts that call management routes with a key, including
  `llmoxie infra extract --source litellm`, must use the admin host: set
  `LLMOXIE_SECRETS_LITELLM_BASE_URL` to `https://<litellm.admin_hostname>`. API
  clients on the gateway keep working. `llmoxie infra loadtest` reads the same
  variable. It sends `/v1/messages`, a default public path, so the gateway works
  for the load itself; only its `/model/info` lookup, used to spot fallbacks,
  needs the admin host. On the gateway that lookup gets 404, and the run logs a
  warning and reports its fallback rate as unknown.

With `knowledge_hub.enabled`, LiteLLM's host (the gateway, when split) also
serves the exact paths `/mcp` and `/mcp/`, rate limited like the public paths.
The console has a host of its own, `console.hostname`: everything there goes to
the console's web app, rate limited and without a login gate, because the
console signs people in itself. Console paths on the gateway and admin hosts
never reach the console.

## Sidecar (stacks without the edge)

LiteLLM serves the inference API and its admin surface (UI, key, team, model and
MCP management) on one port, and Container Apps ingress can only filter by IP
for the whole app. Setting `litellm.proxy.enabled` adds a Traefik sidecar to the
LiteLLM app. Ingress sends every hostname (the platform FQDN and custom domains)
to Traefik, and LiteLLM then listens on `127.0.0.1` only.

- **Public:** exact inference paths (`/v1/chat/completions`, `/v1/messages`,
  `/v1/responses`, `/v1/embeddings`, `/v1/models`, … and their aliases; see
  `DEFAULT_PUBLIC_PATHS`), rate limited per client IP.
- **Health:** `/health/liveliness` and `/health/liveness`, public and not rate
  limited. The platform probes reach LiteLLM through these paths.
- **Everything else:** only from `admin_allowed_ips`. Leave the list empty and
  the admin surface is closed to everyone.

```yaml
litellm:
  cpu: 2
  memory: 4Gi # LiteLLM + proxy must total a valid pair, here 2.25 / 4.5Gi
  proxy:
    enabled: true
    admin_allowed_ips:
      - 203.0.113.0/24 # e.g. campus or VPN egress
    # trusted_proxy_ips defaults to networking.container_apps_subnet
    rate_limit_average: 50 # requests/s per client IP, per replica
    rate_limit_burst: 100
  # Optional, independent of the proxy: Container Apps IP rules for all paths
  # ip_security_restrictions:
  #   - name: campus
  #     ip_address_range: 198.51.100.0/24
  #     action: Allow
```

The client IP is the last `X-Forwarded-For` entry, which the Container Apps
Envoy appends. Traefik keeps that header only from `trusted_proxy_ips`. Rate
limits are counted per replica.

**Rollout (staging first).** Steps 3 and 4 are gates: don't enable the proxy in
prod until both pass.

1. Enable the proxy in the staging config with `log_forwarded_for: true`, then
   run `llmoxie infra deploy --preview`. Expect only the LiteLLM app to change:
   a second container, a new secret and volume, ingress `targetPort` 8080 and
   HTTP probes.
2. Deploy staging. From an allowlisted network, check that the admin UI works.
   From any other network, check that `/ui` returns 403 and that
   `/v1/chat/completions` works, including with `stream: true`.
3. **Peer and client IP.** In Log Analytics (`ContainerAppConsoleLogs_CL`,
   container `traefik`), the JSON access log shows `ClientAddr`, which is the
   raw TCP peer (Envoy), and `request_X-Forwarded-For`, which is the chain. No
   other headers are logged, so Authorization is never recorded. `ClientAddr`
   must fall inside `trusted_proxy_ips`, and the last X-Forwarded-For entry must
   be your real client address. If admin requests get 403 from an allowlisted
   network, the peer range is wrong.
4. **No spoofing from inside the environment.** Another workload in the same
   environment can connect straight to the replica's proxy port, skipping Envoy.
   Get the LiteLLM replica IP
   (`az containerapp exec -n <litellm-app> -g <rg> --container traefik --command "ip -4 addr show eth0"`).
   Then, from a shell in a different app in the environment, such as MLflow
   (`az containerapp exec -n <mlflow-app> -g <rg> --command sh`), request
   `http://<replica-ip>:8080/ui` with `X-Forwarded-For: <an allowlisted IP>`.
   The request must be refused (403, connection refused or timeout). A 200 means
   workloads in `trusted_proxy_ips` can impersonate allowlisted clients. In that
   case, narrow `trusted_proxy_ips` to the Envoy peers observed in step 3, or
   keep the proxy out of prod.
5. Set `log_forwarded_for: false`, redeploy staging, then repeat for prod.

Any proxy change rolls a new LiteLLM revision. That includes revoking
`admin_allowed_ips`, toggling `log_forwarded_for` and narrowing
`trusted_proxy_ips`. A digest of the proxy config is part of the sidecar
template. A pinned `litellm.revision_suffix` gets `-p<digest>` appended, so keep
a pinned suffix to 54 characters or fewer. You don't need a new suffix for
proxy-only changes.

To roll back, set `litellm.proxy.enabled: false` and deploy. Ingress returns to
port 4000 and the template matches the pre-proxy one. If
`litellm.revision_suffix` is pinned, change it as part of the rollback: the
plain suffix already names the pre-proxy revision, and Container Apps rejects a
reused suffix.
