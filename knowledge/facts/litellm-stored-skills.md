---
type: Fact
title: How LiteLLM stores skills and decides who can use them
description: "Skills uploaded to /v1/skills with custom_llm_provider=litellm_proxy are owned by the uploader's scope (user, else team), not granted; the zip's first path part is dropped, any file turns on sandbox code execution, and the public index and skill_search are off by default."
tags: [litellm, skills, access-control]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:27:59Z" }
status: stable
---

**Status at 31e7c10:** observed on the fork image (`sha-3867628`, v1.108.6), 2026-11-30 to 2026-12-01, unless marked as read from code.

LiteLLM can store skills in its own database (`litellm_skillstable`) instead of Anthropic's Skills API, and use them with any model.

- **Upload:** `POST /v1/skills?beta=true&custom_llm_provider=litellm_proxy`, multipart, with `display_title`, `description`, and a zip as `files[]`. Without a zip, `instructions` alone is stored and used as the skill text. Ids look like `litellm_skill_<uuid>`. `GET` and `DELETE /v1/skills[/{id}]?custom_llm_provider=litellm_proxy` list and remove them.
- **Access is by owner, not by grant.** A new skill's `created_by` is the uploading key's primary owner scope: its `user_id`, else `team:<team_id>`, else org, else the key itself. A key can list or use a skill only if `created_by` is one of its scopes (`user_can_access_resource_owner`); the proxy admin sees all. To give a whole team a skill, upload it with a key that belongs to the team and has no `user_id`. Observed: a team key saw all 29 uploaded skills, a key outside the team saw none. Access groups also have `access_skill_names`, which wasn't tried.
- **Zip layout:** when files are extracted for the sandbox (`extract_all_files`), the first path component is dropped. A zip of `skill/<name>/SKILL.md, skill/<name>/scripts/...` lands as `/sandbox/<name>/...`; a zip with `SKILL.md` at its root would put every skill's `scripts/` in the same place, so several attached skills overwrite each other (for example each one's `verify.py`). `SKILL.md` is found anywhere in the zip.
- **The prompt gets the whole `SKILL.md`** as `# Available Skills` in the system prompt (observed, about 5.5 kB for one skill). The spend log keeps only 2048 characters of the prompt (`MAX_STRING_LENGTH_PROMPT_IN_DB`, start and end kept), so the log looks shorter than what was sent.
- **Any stored file turns on gateway code execution (read in code):** if the zip has files, the hook adds `litellm_code_execution` and runs model-written Python in a sandbox (see the sandbox concept). A text-only skill never runs code.
- **Discovery extras, both off by default (read in code):** `litellm_settings.public_skills_index: true` publishes `/.well-known/agent-skills/index.json` and per-skill archives with no authentication, for `npx skills add`. The MCP virtual tool `skill_search` needs `litellm_settings.skill_search_embedding_model`, returns only ids, titles and descriptions, and appears only for keys with `object_permission.mcp_tool_search_enabled`; for those keys `tools/list` returns only the four virtual tools, and other MCP tools are reached through `mcp_tool_call`.
- Clients such as Claude Code never send `container.skills`, so stored skills reach them only if the gateway attaches them some other way.

**Sources:** `litellm/proxy/anthropic_endpoints/skills_endpoints.py`, `litellm/llms/litellm_proxy/skills/handler.py`, `litellm/litellm_core_utils/resource_ownership.py`, `litellm/proxy/discovery_endpoints/agent_skills_endpoints.py`, `litellm/proxy/_experimental/mcp_server/tool_search.py` in the fork image; `litellm/constants.py` for the spend-log limit
