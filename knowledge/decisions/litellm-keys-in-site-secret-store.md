---
type: Decision
title: "The chart takes the LiteLLM master and salt keys from the site's secret store and generates them only on request"
description: "For the Helm chart in #236: keys live in the site's own secret store, never beside the backups; a salt key is set from the first install; the chart refuses to render without litellm.keys.existingSecret unless secrets.generate=true, or without a salt key unless litellm.keys.noSaltKey=true (#200)."
tags: [secrets, litellm, helm, backup, restore]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T07:44:21Z" }
status: stable
governance: constraint
code_refs: ["charts/llmoxie/**", "scripts/k3s/**"]
---

**Status at a7e7d32:** decided on 2026-11-12 for the Helm chart tracked in #236. The agent proposed it when the project owner asked for the secure option, and the owner approved. Implemented first in the uncommitted prototype on branch `llmoxie-helm`. The maintainer repeated it on 2026-12-03 and added the no-salt-key exception below. Stage 1 of the chart (commit `a262c0f`) built it with the value names below.

## Decision

- A site keeps the LiteLLM master key and salt key in its own secret store (AWS Secrets Manager, GCP Secret Manager, Azure Key Vault, Vault), under different access than the backup destination. A site without one keeps them in an encrypted file or a password manager and creates the Secret by hand.
- The chart never writes a key outside the cluster. No copy sits beside the backups.
- New installs set `LITELLM_SALT_KEY` from the start. The salt key encrypts stored provider credentials and never changes; the master key is then only the admin credential.
- The chart reads both from one Secret, `litellm.keys.existingSecret`, with entries `master-key` and `salt-key`. Without it the chart refuses to render. `secrets.generate: true` makes the chart generate both in the cluster, as `<fullname>-litellm-keys`; that is for the local and CI stacks. It is one switch for every Secret the chart can generate, not a LiteLLM value (the prototype's `litellm.keys.generate` is gone).

One Secret for both keys rather than two, and the value names, are the agent's choices, not the owner's words.

## Exception: no salt key, when the operator says so

A database that already holds credentials encrypted under the master key must not get a fresh salt key (requirements/litellm-master-and-salt-key, #200). The chart therefore accepts an install with no salt key when the operator says so explicitly, with `litellm.keys.noSaltKey: true`: the Secret then needs only `master-key`, and LiteLLM gets no `LITELLM_SALT_KEY`. The AKS install on the existing server needs this. Without that explicit choice, a missing salt key still stops the install. Source: docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md, "Secrets".

## Why

- The dump holds provider credentials encrypted with the salt key and virtual keys only as hashes. A stolen dump is of limited use alone; with the key beside it, it gives away every provider credential.
- A key generated inside the cluster exists nowhere else, so losing the cluster loses the stored credentials. The restore drill showed that (facts/litellm-restore-drill-results).
- With a salt key, a restore needs only that one secret, and the master key can be new. Verified by the drill on LiteLLM 1.108.6.

## Rejected

- A copy of the key written beside the backups: one stolen bucket would yield both the data and the key.
- Generating keys by default: convenient, and the way a site ends up with no copy.

## Limits

- The Azure production database holds credentials encrypted with the master key and no salt key. Adding a salt key there breaks their decryption (requirements/litellm-master-and-salt-key), which is why the exception above exists; the production move is designed separately.
- How the Secret travels from the secret store into the cluster is the site's choice; on Azure the Pulumi module does it (project 3).
- Rotating the master key on a running install with a salt key was not tested.

**Sources:** issue #236; issue #200; docs/superpowers/specs/2026-11-12-llmoxie-helm-chart-design.md (branch `llmoxie-helm`); docs/superpowers/specs/2026-12-03-llmoxie-helm-chart-design.md; charts/llmoxie/values.yaml; charts/llmoxie/templates/_secrets.tpl; charts/llmoxie/templates/litellm/deployment.yaml

# Related Concepts
- [A litellm_db restore brings back virtual keys under any keys, but stored models need the old salt key](../facts/litellm-restore-drill-results.md): The drill verified that a restore needs only the old salt key
- [Never add a fresh salt key to an existing database, and rotate the master key by migration](../requirements/litellm-master-and-salt-key.md): New installs start with a salt key; the existing-database hazard still applies to the Azure move
- [Database backups live outside the cluster they protect](../requirements/backups-outside-the-cluster.md): Keys are kept apart from the backup destination
