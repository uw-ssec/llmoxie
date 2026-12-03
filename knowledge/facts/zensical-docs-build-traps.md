---
type: Fact
title: "Zensical build traps: strict misses snippet links, api-autonav HTML leaks into llms.txt"
description: "zensical build --strict passes with dead repo-relative links in snippet-included READMEs; api-autonav's nav prefix HTML lands in llms.txt titles; site_url can't read Read the Docs' variables."
tags: [docs, zensical, mkdocstrings, readthedocs]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-03T04:44:27Z" }
status: stable
governance: constraint
code_refs: [zensical.toml, README.md, CONTRIBUTING.md, docker/README.md, services/console/README.md, src/llmoxie/data/README.md, scripts/testing.md, CODE_OF_CONDUCT.md, AI_POLICY.md]
sources:
  - resource: "PR #283"
  - resource: zensical.toml
  - resource: "https://zensical.org/docs/compatibility/mkdocs/plugins/"
  - resource: "https://docs.readthedocs.com/platform/stable/intro/zensical.html"
---

**Status in PR #283 (Zensical 0.1.3, mkdocstrings-python 2.0.11):** each item below was observed in local builds. None is in Zensical's docs unless the item says so.

- **`--strict` doesn't check links inside snippet-included files.** README links to repo files (`LICENSE`, `AGENTS.md`, `../services/console`, `db_setup.py`) built without a warning and were dead on the site. Links to repo files that aren't site pages therefore use full `https://github.com/uw-ssec/llmoxie/blob/main/...` URLs, which work on GitHub and on the site. Catching a new one needs a scan of the built HTML for relative links. No such check exists in the repo; it was a one-off script.
- **api-autonav's default nav titles are HTML.** Each module entry starts with `<code class="doc-symbol doc-symbol-nav doc-symbol-module"></code>`, and the `llmstxt` plugin copied that, escaped, into the `llms.txt` link titles. `nav_item_prefix = ""` removes it. That option is from upstream mkdocs-api-autonav, and Zensical's option table doesn't list it. Zensical accepts it, and it does take effect, because Zensical rejects unknown settings of supported plugins. The cost is that the sidebar loses the module icons. The Markdown copies and `llms-full.txt` were clean either way.
- **mkdocstrings TOML layout:** `[project.plugins.mkdocstrings.handlers.python]` with `paths = ["src"]`, and `[...handlers.python.options]` with `docstring_style`. Zensical shows no example of this. It was inferred from its `[project.plugins.<name>]` pattern and works.
- **`llmstxt` sections TOML:** `[project.plugins.llmstxt.sections]` with `"Name" = ["page.md", ...]`. Globs such as `reference/**/*.md` do match api-autonav's generated pages. This layout is also undocumented in Zensical and taken from mkdocs-llmstxt.
- **`site_url` must be written out.** Zensical config can't interpolate `READTHEDOCS_CANONICAL_URL` (Read the Docs' Zensical guide says so). It is `https://llmoxie.readthedocs.io/en/latest/`, and the 404 page's links are root-absolute under that path.
- **Mixed docstring styles:** the handler is set to Google style, which most modules use. A numpy-style section (`Parameters` over a dashed line) renders as plain text. `llmoxie/data/reader.py` and `llmoxie/data/group_sessions.py`, the only numpy-style modules, were converted in #283. A tuple return documented as `name: description` lines renders one named row per element, with each type taken from the annotation.
- **Google `Returns:` parsing traps** (griffe's default `returns_named_value`): a first line shaped like `Columns: a, b, c` is read as a return value named `Columns`. A continuation line at the same indent as the first starts another return row, so wrapped lines need one extra indent. Both showed up as one table row per wrapped line.
- **Docstring cross-references:** Sphinx roles such as `:func:` show as literal text. They link only in autorefs form, `` [`name`][llmoxie.full.dotted.path] ``. Unlike snippet links, an unresolved autoref fails `--strict`. An object without a docstring gets no entry and so no link target, because mkdocstrings' `show_if_no_docstring` is off. That's why `LoadTestResults` was given a docstring in #283 rather than turning the option on for the whole site.
- **Mermaid needs a superfences custom fence and loads from unpkg.** Zensical renders ```` ```mermaid ```` blocks without a plugin, but only once `[project.markdown_extensions.pymdownx.superfences]` has `custom_fences` with a `mermaid` entry (Zensical's diagrams page documents that part). Without it, `docker/README.md`'s diagram showed as raw code and `--strict` passed. Not on that page (Zensical's offline-usage page wasn't checked): its bundled JavaScript fetches `https://unpkg.com/mermaid@12/dist/mermaid.min.js` at page load, so diagrams don't render for readers offline or blocked from unpkg. In the rendered page the diagram sits in a closed shadow root under `<div class="mermaid">`, so a DOM dump shows an empty div; check it with a screenshot.
- **The `griffe:` lines in the build output** (missing annotations in `deployment/deploy.py` and `infrastructure/main.py`) are notes and don't fail `--strict`.
- **Confirmed on Read the Docs:** the build image `ubuntu-26.04`, copied from Read the Docs' guide, and `asdf install pixi 0.85.0` with an exact version both work; the PR builds of #283 passed with them.

**Sources:** PR #283; zensical.toml; .readthedocs.yaml; https://zensical.org/docs/compatibility/mkdocs/plugins/; https://docs.readthedocs.com/platform/stable/intro/zensical.html

# Related Concepts
- [The docs site is Zensical on Read the Docs, with pages that include the READMEs](../decisions/docs-site-zensical-on-readthedocs.md): The traps met while building the site this decision chose
