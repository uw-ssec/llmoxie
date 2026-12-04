---
type: Fact
title: "Rebrand compatibility plan, and llmaven names that look like deployed state but aren't"
description: "The #187 audits recommend one release of overlap for the CLI, env prefix and config filenames, and show several llmaven names are safe to rename."
tags: [rebrand, compatibility]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:47:41Z" }
status: draft
code_refs: [.gitignore, src/llmoxie/infrastructure/utils/secrets.py]
sources:
  - resource: "issue #187 (comments)"
  - resource: .gitignore
  - resource: src/llmoxie/cli.py
  - resource: src/llmoxie/infrastructure/utils/secrets.py
---

**Status since the #187 alias change (2026-12-02):** the import package and distribution are `llmoxie` and the class is `LLMoxieConfig`, with no import-path shim. The current names are the `llmoxie` command, `LLMOXIE_SECRETS_*` and `llmoxie-config.yaml` / `llmoxie-backup-config.yaml`. The old ones still work for one release with a one-line deprecation warning: the `llmaven` command (`legacy_main`), `LLMAVEN_SECRETS_*` (`adopt_legacy_secret_env` in `src/llmoxie/infrastructure/utils/secrets.py` copies them to the new prefix and fails if both prefixes hold different values), and the old default config filenames, used only when the new file is absent. `.gitignore` covers both filename patterns. Unchanged on purpose: the `llmaven-cli` Keycloak client and every deployed identifier. The pixi environment is `llmoxie` since #275, with `llmaven` kept as a deprecated alias environment for one release. Dropping the aliases means deleting `LEGACY_SECRETS_PREFIX`, `adopt_legacy_secret_env`, `legacy_main` and the `LEGACY_*CONFIG_FILE` fallbacks.

**Leftover names (2026-12-02):** the local compose containers are `llmoxie_*`, the network `llmoxie-network` and the mount paths `/opt/llmoxie/`, while the volumes keep their `llmaven_*` names. The Pixi `backup` task passes `--config llmoxie-backup-config.yaml` explicitly and `scripts/backup_postgres.py` has no fallback, so with only the old file it exits with `ERROR: [Errno 2] No such file or directory`.

Recommended: one release of overlap for the `llmaven` CLI command, `LLMAVEN_SECRETS_*` and config filenames, and no import-path shim. Nothing is published to PyPI or conda-forge under either name. `llmoxie-analysis` documents `llmaven infra extract`, which is why the CLI alias stays.

Traps when it happens:

- If config filenames change, `.gitignore` must keep both patterns, or a renamed config holding secrets could be committed.
- Renaming the compose volume orphans each developer's local database unless the old name is pinned with `name:`.
- String `patch()` targets in tests are missed by a naive package rename.
- Relocking with a newer local pixi than CI's pinned `PIXI_VERSION` upgrades `pixi.lock` to a newer format and rewrites the whole file.

**Safe, despite appearances:**

- `llmaven_litellm_spend_logs_*` is a zip filename prefix written by `infra extract`, not a database table prefix, as #187's body first claimed. The default output name still starts `llmaven_`; #305 tracks renaming it to `llmoxie_`.
- Key Vault secret names come from the suffix of `LLMAVEN_SECRETS_*`, so renaming that prefix changes no deployed secret.

**Sources:** issue #187 (comments); PR #275; issue #305; .gitignore; src/llmoxie/cli.py; src/llmoxie/infrastructure/utils/secrets.py

# Related Concepts
- [The llmoxie rebrand must not rename identifiers that carry live state](../decisions/rebrand-keeps-deployed-identifiers.md): Compatibility details for the same rebrand
