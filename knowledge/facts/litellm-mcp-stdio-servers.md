---
type: Fact
title: Serving an OKF bundle through LiteLLM as a stdio MCP server
description: "stdio MCP servers need LITELLM_ENABLE_MCP_STDIO and, for commands outside the basename allowlist, LITELLM_MCP_STDIO_EXTRA_COMMANDS (else a bare 403); team access via object_permission.mcp_servers; merged bundles keep frontmatter only on the root index."
tags: [litellm, mcp, okf, knowledge]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:28:01Z" }
status: stable
---

**Status at 31e7c10:** observed on the fork image (`sha-3867628`, v1.108.6), 2026-11-30, serving an OKF bundle with `okf mcp` (okf 0.7.0) as a stdio MCP server from `config.yaml`, without the okf-hub.

- **Two switches.** `LITELLM_ENABLE_MCP_STDIO=true` allows stdio servers at all. Commands are then allowlisted by basename (`npx`, `uvx`, `python`, `python3`, `node`, `docker`, `deno`); anything else needs `LITELLM_MCP_STDIO_EXTRA_COMMANDS` (for example `okf`). Without the second, `tools/list` for a permitted key returned 403 `forbidden`, with nothing saying the command was the reason.
- **Definition:** under `mcp_servers:` in `config.yaml`, `transport: stdio`, `command` (an absolute path is fine; the basename is checked), `args`, `description`, and `allow_all_keys: false`. Only the master key can register stdio servers, which run commands inside the LiteLLM container.
- **Access:** with `allow_all_keys: false`, a team gets the server through `object_permission.mcp_servers` (the server id) on the team; its keys inherit it. A key outside the team saw no tools, and calling one directly returned "User not allowed to call this tool."
- **Clients** connect to `/mcp/` with their key as a Bearer token. Tool names are prefixed with the server name, as in `okf_project-okf_search`.
- **Serving several OKF bundles as one:** put each bundle in its own top-level folder under a new root `index.md`. Only the root `index.md` may carry frontmatter (with `okf_version`); okf warns "index.md should carry no frontmatter (only bundle-root may)" about each sub-bundle's index until its frontmatter is removed. Mount it read-only: `okf_create`, `okf_update` and `okf_relate` are still listed but fail with "read-only file system", which keeps git as the source of truth.

This is a lighter alternative to the hub for one group with no per-path permissions: every key with the server can read the whole bundle, and changes reach it only when the files are copied again.

**Sources:** fork image `litellm/proxy/_experimental/mcp_server/`; `okf mcp --help` (okf 0.7.0)

# Related Concepts
- [Knowledge hub on Azure](../decisions/knowledge-hub-on-azure.md): A lighter alternative to the hub, without per-path permissions
