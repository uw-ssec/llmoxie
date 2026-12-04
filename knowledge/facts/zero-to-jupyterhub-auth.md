---
type: Fact
title: How sign-in works in the Zero to JupyterHub chart
description: "The hub image bundles authenticators picked by hub.config (default dummy); OAuthenticator 17.5 adds oidc with discovery though the chart docs deny it, nobody is admitted by default, and hub and notebook pods share a namespace."
tags: [jupyterhub, auth, oidc, keycloak, helm]
generated: { by: "claude-code:claude-fable-5-2", at: "2026-12-04T00:25:00Z" }
status: stable
---

**Status:** read from source on 2026-12-03, with nothing installed or run: `jupyterhub/zero-to-jupyterhub-k8s` `main` at `8c70807` (hub image pins JupyterHub 6.2.0, OAuthenticator 17.5.0, KubeSpawner 7.2.0) and `jupyterhub/oauthenticator` tag `17.5.0`. A released chart version may pin older packages; check the version a site runs. Collected for the JupyterHub hookup (uw-ssec/llmoxie#236 project 2, sign-in question in #311).

## Which methods exist

- The chart has no auth of its own. The hub image bundles authenticator packages, and `hub.config.JupyterHub.authenticator_class` picks one. The default is `dummy`.
- OAuthenticator 17.5.0 entry points: `oidc` (new in 17.5), `generic-oauth`, `github`, `gitlab`, `google`, `azuread`, `auth0`, `cilogon`, `globus`, `bitbucket`, `openshift`, `mediawiki`. There is no Okta class.
- Also installed: LDAP (`ldapauthenticator.LDAPAuthenticator`), native, first-use, tmp, LTI and HMAC authenticators. The chart documents only LDAP among these.

## Where the chart's documentation is behind the code

- The docs say OpenID Connect discovery is unsupported and show a `generic-oauth` Keycloak example. The `oidc` class does discovery from `openid_provider_url` alone; its own example is a Keycloak realm URL. Its defaults are `username_claim: sub` and `scope: [openid]`.
- The docs say `dummy` lets anyone in. Since JupyterHub 5 an authenticator admits nobody unless `allow_all`, `allowed_users`, `admin_users` or a group rule is set. Which holds for a bare install was not tested.
- The docs show no group mapping. `allowed_groups` and `admin_groups` raise an error unless `manage_groups: true`; groups come from `auth_state_groups_key` (default `oauth_user.groups` for the generic class). `claim_groups_key` is deprecated since 17.0.
- The docs show every client secret inline. The legacy top-level `auth:` block is gone; nothing reads it.

## How the chart handles settings and secrets

- All values, `hub.config` included, are written to the hub's Kubernetes Secret (not the ConfigMap) and applied as `c[<ClassName>].update(...)`.
- `hub.existingSecret` can carry a `values.yaml` key that is merged over the chart's values, so a client secret can live there. Setting it turns off all of the chart's token generation: that Secret must then also hold the proxy token, cookie secret, crypt keys and service tokens.
- `hub.extraEnv` accepts `valueFrom.secretKeyRef`. OAuthenticator reads `OAUTH_CLIENT_ID` and `OAUTH_CLIENT_SECRET` from the environment.
- The chart always generates and keeps `CryptKeeper.keys`, but never sets `enable_auth_state`. With `Authenticator.enable_auth_state: true` the hub stores the access, refresh and ID tokens, the scopes and the user-info dict (key `oauth_user`). `modify_auth_state_hook` and `refresh_user_hook` can act on it.

## What matters for an llmoxie install

- **Hub and notebooks share a namespace.** `KubeSpawner.namespace` is the hub's own namespace. The hub pod carries `component: hub` (and `app.kubernetes.io/component`). A network policy must select the hub by pod label, not by namespace. The notebook pods' `component: singleuser-server` label comes from KubeSpawner and was not confirmed in its source.
- **Callback.** The hub's redirect URI is `https://<hub hostname>/hub/oauth_callback`; PKCE (`S256`) is on by default.
- **Usernames.** LiteLLM's Keycloak sign-in uses `preferred_username` as the user id (`GENERIC_USER_ID_ATTRIBUTE` in `src/llmoxie/infrastructure/main.py` and `docker/docker-compose.yml`). A hub must set `username_claim: preferred_username` for hub usernames to equal LiteLLM user ids; the `oidc` default is `sub`. Not checked: how the existing hub-side hook names the LiteLLM user it creates.
- **Realm roles as groups (inferred).** Keycloak realm roles are not a flat claim, so mapping them to hub groups probably needs a callable `auth_state_groups_key`. Running a hub against the realm would confirm it.

**Sources:** `jupyterhub/values.yaml`, `jupyterhub/files/hub/jupyterhub_config.py`, `jupyterhub/files/hub/z2jh.py`, `jupyterhub/templates/hub/`, `images/hub/requirements.txt` and `docs/source/administrator/authentication.md` in zero-to-jupyterhub-k8s; `pyproject.toml`, `oauthenticator/oauth2.py`, `oidc.py`, `generic.py` and the changelog in oauthenticator.

# Related Concepts
- [Keycloak is the identity provider](../decisions/keycloak-identity-provider.md): The realm a JupyterHub would sign in through, and the source of the preferred_username user id
