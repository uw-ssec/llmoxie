---
type: Decision
title: Keycloak is the identity provider
description: "Keycloak, with its realm applied from the YAML by keycloak-config-cli, replaces the Entra External ID plan; keycloak_db rides the Postgres point-in-time backups."
tags: [keycloak, identity, auth, infra]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:48:36Z" }
status: stable
governance: constraint
code_refs: [src/llmoxie/infrastructure/resources/keycloak.py, src/llmoxie/infrastructure/resources/keycloak_realm.py, docker/dockerfiles/keycloak.dockerfile]
---

## Context

The stack needs sign-in for the MLflow and LiteLLM UIs and an identity provider for the console. The unmerged Azure console design planned Entra External ID (decision 10, "No Keycloak"); the spec `docs/superpowers/specs/2026-11-13-keycloak-azure-design.md` replaces its identity section.

## Decision

Run Keycloak 26.5.5 (optimized, `--cache=local`, one replica) as a Container App behind the Traefik edge, with `keycloak_db` on the stack's Postgres server.

- Why Keycloak over Entra External ID: the console's broker creates one Keycloak client per organization at runtime, which Entra does not offer. Keycloak will also broker CILogon later, as an `identityProviders` entry in the realm, so people sign in with their institution while their Keycloak user (and `sub`) stays stable.
- The realm lives in the stack YAML (`keycloak.realm`, `overrides`, `secret_refs`) and is rendered by `resources/keycloak_realm.py`. keycloak-config-cli applies it in a Container Apps Job that `llmaven infra deploy` starts after each successful `up`, with `IMPORT_MANAGED_*=no-delete` so runtime-created clients survive. Removing a client from the document is a manual step.
- The realm name is part of the issuer and permanent; `deploy` refuses to change it.
- `keycloak_db` is covered by the Postgres server's point-in-time backups (`database.backup_retention_days`).
- oauth2-proxy apps put the Keycloak login in front of MLflow and LiteLLM; LiteLLM's Admin UI uses SSO with `proxy_admin` mapped from the `litellm-admin` realm role.

## Rejected alternatives

- Realm import at Keycloak startup: it only imports a realm that doesn't exist yet, so later changes would be manual and untracked.
- The Pulumi Keycloak provider: it needs the admin API reachable from the deploying machine during the deploy that creates Keycloak.
- Entra External ID (the unmerged Azure console design's choice): it does not offer per-organization clients created at runtime or CILogon brokering.

## Caveats

- Each login app refreshes its session with Keycloak every minute and caps the cookie at 10 hours, so removing `mlflow-user` or `litellm-admin`, or disabling a user, ends gate access within about a minute (read in oauth2-proxy v7.15.6; not yet run on staging). It does not demote `proxy_admin` in LiteLLM or revoke API keys minted earlier, which keep the role LiteLLM gave them; revoke them.
- The Keycloak image must be pinned by digest (`<name>:<tag>@sha256:<digest>`) once `keycloak.enabled` is true, because its database migrations are one-way; the schema enforces it. The `keycloak_db` database is retained on delete, so turning Keycloak off leaves it on the server (and out of Pulumi state).
- Keycloak and the login apps are internal-ingress apps reachable from inside the environment without passing Traefik, the same open trust-boundary decision as stage 1.
- Verified only locally with real containers over plain HTTP; TLS on internal FQDNs, Envoy peers and the hostname move are unverified until staging.

See `.agents/rules/infrastructure-keycloak.md`, "Keycloak and the logins".

## Update 2026-11-16: the console's client

With `console.enabled` the realm gains a `console` client: confidential, standard flow only, PKCE `S256`, redirect URI `https://<console.hostname>/auth/callback`, post-logout redirect to the console, an audience mapper adding the `console-broker` audience (the `email` claims come from the realm's default client scopes, not the mapper); its secret arrives as an `$(env:...)` placeholder from Key Vault. `console-provisioner` and `console-knowledge` wait for the knowledge hub. The realm has sign-up off and no mail, so operators create invitee accounts with `llmaven infra keycloak-users` (email verified, temporary password). The litellm and litellm-gate redirect URIs move to `litellm.admin_hostname` when it is set. Not yet verified on dev: that the console's access token carries `email`, `email_verified` and the `console-broker` audience. See `decisions/console-on-azure`.

# Related Concepts
- [Path-level access control uses a Traefik edge (or sidecar) with an allowlist](../requirements/traefik-sidecar-allowlist-and-client-ip.md): The edge allowlist and client-IP trust the Keycloak admin console and login routes depend on
- [LiteLLM stays as the gateway; OSS limits shape what must be built around it](stay-on-oss-litellm-gateway.md): LiteLLM SSO for the Admin UI uses the uw-ssec fork and Keycloak
