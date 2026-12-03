# Changelog

LLMoxie uses calendar versioning, `vYYYY.M.MICRO` (see the release section of
[CONTRIBUTING.md](CONTRIBUTING.md#releases)). A version number says when a
release was cut, not whether it breaks anything, so every release lists its
breaking changes and the steps to upgrade under **Upgrade notes**.

The [GitHub releases](https://github.com/uw-ssec/llmoxie/releases) list every
merged change. This file records what an operator or user has to know before
upgrading.

## Unreleased

### Upgrade notes

- **The project is renamed from LLMaven to LLMoxie**
  ([#271](https://github.com/uw-ssec/llmoxie/pull/271),
  [#272](https://github.com/uw-ssec/llmoxie/pull/272),
  [#274](https://github.com/uw-ssec/llmoxie/pull/274),
  [#275](https://github.com/uw-ssec/llmoxie/pull/275),
  [#276](https://github.com/uw-ssec/llmoxie/pull/276)). The old names below keep
  working for this release with a deprecation warning, and will be removed in a
  later one:
  - The Python package and distribution are `llmoxie`; `import llmaven` no
    longer works. `LLMavenConfig` is now `LLMoxieConfig`.
  - The CLI command is `llmoxie`. `llmaven` still runs, with a warning.
  - Secrets are read from `LLMOXIE_SECRETS_*`. `LLMAVEN_SECRETS_*` values are
    still picked up with a warning; setting the same secret under both prefixes
    with different values is an error. Key Vault secret names don't change.
  - The default config files are `llmoxie-config.yaml` and
    `llmoxie-backup-config.yaml`. An existing `llmaven-*` file is still used,
    with a warning, when the new one is absent. `llmoxie infra init` writes the
    new name.
  - The Pixi development environment is `llmoxie`. `-e llmaven` still works.
- **The Pixi `backup` task now reads `llmoxie-backup-config.yaml`**, with no
  fallback ([#276](https://github.com/uw-ssec/llmoxie/pull/276)). Rename
  `llmaven-backup-config.yaml` before running `pixi run backup`.
- **Local Docker container and network names changed**
  ([#276](https://github.com/uw-ssec/llmoxie/pull/276)): the compose containers
  are `llmoxie_*`, the network is `llmoxie-network`, and mounts are under
  `/opt/llmoxie/`. The volumes keep their `llmaven_*` names, so local data
  survives; anything that addresses a container or the network by name needs
  updating.
- Deployed Azure resources, the Postgres database and user, the Keycloak
  `llmaven-cli` client and the Pulumi project keep their `llmaven` names, so a
  deploy renames nothing.

### Changed

- The package version now comes from the git tag through hatch-vcs, so
  `llmoxie version` reports the release (for example `2026.12.0`) instead of a
  fixed `0.1.0`. Builds between tags report `YYYY.M.MICRO.devN`
  ([#213](https://github.com/uw-ssec/llmoxie/issues/213)).

## v2026.11.3

### Upgrade notes

- **Multi-replica configs now provision Azure Managed Redis automatically**
  ([#212](https://github.com/uw-ssec/llmoxie/pull/212)). When LiteLLM runs with
  `max_replicas` above 1, which every default and existing config does, the next
  `llmoxie infra deploy` creates an Azure Managed Redis cluster on a private
  endpoint (with a new `private-endpoints-subnet`, private DNS zone and three
  Key Vault secrets) and points LiteLLM at it, so rate limits and budgets are
  shared across replicas. This adds monthly cost. Setting `redis.enabled: false`
  with more than one replica is a config error; single-replica stacks can opt in
  with `redis.enabled: true`.

## Earlier releases

Releases up to v2026.11.7 predate this changelog; apart from the v2026.11.3 note
above, see their
[GitHub release notes](https://github.com/uw-ssec/llmoxie/releases).
