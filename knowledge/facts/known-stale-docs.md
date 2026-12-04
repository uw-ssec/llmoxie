---
type: Fact
title: "Docs and comments that still disagree with the code after the #293 audit"
description: "The #293 audit's findings comments are the docs checklist; one known stale call remains (azure-native v2.0.0 plugin install); trust the code, and remove entries as they're fixed."
tags: [documentation, stale]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-04T00:47:39Z" }
status: stable
code_refs: [.agents/rules/troubleshooting.md, .agents/rules/pixi-environments.md, .agents/rules/pulumi-state-recovery.md, src/llmoxie/deployment/deploy.py, pyproject.toml]
stale_after: 2027-05-01
sources:
  - resource: the cited paths
  - resource: "issue #192"
  - resource: "PR #212"
---

**Status at 1b46eaf (2026-12-03):** each item was checked in the checkout. Fix these rather than keeping them here.

The documentation audit in #293 compared every maintained doc with the code at 217b47d. Its findings, one comment per documentation area, are the checklist of what was found and fixed; its fixes merged as #294 to #301 and #310, and the code problems it turned up are issues #302 to #309. It didn't cover `docs/superpowers/` or `knowledge/`, and it checked nothing against a live deployment.

The items this concept listed at e248584 have been fixed and were removed, except one:

- `deploy.py` and `deploy_backup.py` call `install_plugin("azure-native", "v2.0.0")`, while the SDK floor is 3.29. #192 flagged this, and its effect is unverified, so don't assume it's harmless or that it's the version in use.

**Sources:** the cited paths; issue #192; PR #212; issue #293

# Related Concepts
- [Ruff rules are pinned explicitly so hook updates can't widen lint policy](ruff-rules-pinned-explicitly.md): Another rule file that had drifted; fixed in #298
- [CI was once green while tests failed, and two traps make CI failures hard to reproduce](../bugs/ci-false-green-and-repro-traps.md): Workflow docs that had drifted; fixed in #298
