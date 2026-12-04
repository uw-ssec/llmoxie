---
type: Decision
title: "The docs site is Zensical on Read the Docs, with pages that include the READMEs"
description: "Zensical builds the site in its own pixi env and Read the Docs publishes it (the Pages host was dropped); pages pull READMEs in via snippets, api-autonav makes the API reference, llmstxt adds llms.txt."
tags: [docs, zensical, readthedocs, pixi, ci]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:47:40Z" }
status: stable
code_refs: [zensical.toml, .readthedocs.yaml, .github/workflows/docs.yml, "docs/*.md", pixi.toml]
sources:
  - resource: "issue #281"
  - resource: "PR #283"
  - resource: zensical.toml
  - resource: .readthedocs.yaml
  - resource: .github/workflows/docs.yml
  - resource: "https://docs.readthedocs.com/platform/stable/intro/zensical.html"
---

**Status:** merged to main in PR #283 (10a9f71, issue #281). The Read the Docs project `llmoxie` exists, and its PR builds of #283 passed with `.readthedocs.yaml` as written. Its `latest` version tracks `main` and is published at https://llmoxie.readthedocs.io/en/latest/. The merge push didn't start a build on its own; `latest` was first built from 10a9f71 later on 2026-12-03. Whether later pushes to `main` start builds automatically wasn't confirmed: if `latest` lags `main`, check the push events in the project's GitHub integration on Read the Docs.

What the owner chose, and what was set aside:

- **Host: Read the Docs, not GitHub Pages.** A Pages deploy job was written first and then dropped at the owner's request. Read the Docs gives PR preview builds with a status check, and a preview-link comment once its GitHub App is installed. `.github/workflows/docs.yml` still builds the site on every PR, so a broken build fails the PR even without Read the Docs.
- **Pages include the READMEs where they live.** A page that shows a README is one `--8<-- "<path>"` line through `pymdownx.snippets`, with `check_paths = true`, so a moved README fails the build. Moving the content into `docs/` (bigger diff) and copying it (drift) were rejected. Every README group was included: README, CONTRIBUTING, the docker stack, the console, the request-log tools, the backup-script walkthrough (`scripts/testing.md`), the code of conduct and the AI policy. Pages with no README behind them are written in `docs/` itself: `azure-deployment.md`, `litellm-admin-routes.md` and `upgrading.md`, long README sections moved there in #288, and since #299 `testing.md`, a testing guide. Until #299 the Testing page included `scripts/testing.md`; that walkthrough is now its own page, "Backup script test" (`docs/backup-script-test.md`).
- **Kept off the site:** `docs/superpowers/` (through `exclude_docs`), AGENTS.md and CLAUDE.md, the console's DESIGN.md and PRODUCT.md, and the `infrastructure_backup` README. The API reference still covers the whole `llmoxie` package, `infrastructure_backup` included.
- **API reference: mkdocstrings with Zensical's `api-autonav`, not `autoapi`.** The repo has one importable package under `src/`, and api-autonav hides private modules by default. `gen-files` is not an option, because Zensical doesn't support it.
- **`llms.txt` and `llms-full.txt`** come from Zensical's `llmstxt` plugin, with sections for the guides, the contributing pages and `reference/**/*.md`.
- **A separate `docs` pixi environment with its own solve group**, so adding it only appended a `docs` section to `pixi.lock` and no existing environment re-solved. It was locked with Pixi 0.85.0, the version CI uses.

The project slug `llmoxie` is baked into `site_url`, so renaming the Read the Docs project means changing `zensical.toml` too. The build reports to the PR as the `docs/readthedocs.org:llmoxie` status check; no preview-link comment appeared on #283.

**Sources:** issue #281; PRs #283, #288, #299; zensical.toml; .readthedocs.yaml; .github/workflows/docs.yml; https://docs.readthedocs.com/platform/stable/intro/zensical.html; https://zensical.org/docs/compatibility/mkdocs/plugins/

# Related Concepts
- [Dependency edits in pyproject.toml stale pixi.lock; check under CI's Pixi](../facts/pixi-lock-hash-needs-ci-version.md): Why the docs environment was locked with CI's Pixi 0.85.0
- [Image builds never run on PRs, and workflow actions are pinned by SHA](../facts/image-builds-and-workflow-pinning.md): Why docs.yml pins its actions to full SHAs
