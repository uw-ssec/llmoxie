---
type: Bug
title: "LiteLLM's built-in skills hook doesn't run skills on self-hosted models"
description: "On the fork (v1.108.6) the skills hook adds Anthropic-shaped tools on chat completions, never runs code there, re-calls the model without api_base or key, adds a useless per-skill tool and blocks the event loop; a custom callback works around all of it."
tags: [litellm, skills, bug, self-hosted]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:28:00Z" }
status: stable
---

**Status at 31e7c10:** not fixed in the fork image (`sha-3867628`, v1.108.6). Found while running the core gateway on a single self-hosted machine, 2026-11-30 to 2026-12-01. Each point is marked as observed or as read from the installed code (`litellm/proxy/hooks/litellm_skills/main.py`).

The built-in `SkillsInjectionHook` (registered automatically through `PROXY_HOOKS["litellm_skills"]`) handles requests that name stored skills with `"container": {"skills": [{"type": "custom", "skill_id": "litellm_skill_..."}]}`. With a self-hosted OpenAI-compatible model it doesn't work end to end:

- **Wrong tool shape on `/v1/chat/completions` (observed).** `async_pre_call_hook` always calls `_process_for_messages_api`, so the tools it adds are Anthropic-shaped (`name`, `description`, `input_schema`, no `type: function`) even on the chat route. The OpenAI-shaped `_process_non_anthropic_model` exists but is never called. Whether a given server rejects the malformed tool hasn't been tested.
- **No code execution on `/v1/chat/completions` (read in code).** The post-call hook always runs `_execute_code_loop_messages_api`, which stops unless `stop_reason == "tool_use"`. An OpenAI response has no `stop_reason`, so the loop returns at once and the tool call goes back to the client.
- **The follow-up model call drops the deployment's credentials (read in code).** The loop calls `litellm.anthropic.acreate(model=..., messages=..., tools=..., max_tokens=...)` without `api_base` or `api_key`, so a self-hosted deployment can't be reached on the second turn.
- **A useless per-skill tool (read in code).** Each skill also becomes a `litellm_skill_<id>` tool. Calling it imports the skill's first `.py` file and instantiates its classes, looking for `create`, `build`, `generate` or `save`, which does nothing for ordinary script-based skills.
- **Blocking sandbox call (read in code).** `SkillsSandboxExecutor.execute` is synchronous and is called directly from the async hook, so a run (about 16 s, observed) blocks the event loop.
- **Missing skills are skipped silently (read in code).** A skill id the key can't see is logged as a warning and the request goes on without it.

**Workaround used (observed working on both routes with a stand-in OpenAI-compatible model):** a custom callback listed in `litellm_settings.callbacks`. Its pre-call hook fetches each skill with `LiteLLMSkillsHandler.fetch_skill_from_db` (same owner check), returns 404 for a skill the key can't see, adds each `SKILL.md` to the system prompt, adds only `litellm_code_execution` in the route's shape, keeps the skill files under its own `litellm_metadata` key and pops `container`. If the built-in hook already ran, it takes `_skill_files` from it and removes its tools and `_litellm_code_execution_enabled`, so the order of the two hooks doesn't matter. Its `async_post_call_success_deployment_hook` runs the loop itself. That hook runs at the SDK level, where `request_data` still holds the deployment's `model`, `api_base` and `api_key`, so the follow-up call is `litellm.acompletion(**those, messages=...)` (or `litellm.anthropic.messages.acreate` on `/v1/messages`), with the sandbox run in `asyncio.to_thread`. Streaming isn't handled, and the returned usage covers only the last call.

The right long-term fix is in the fork: use `_process_non_anthropic_model` for chat completions, an OpenAI loop with the deployment's credentials, and no per-skill tool.

**Sources:** installed package in `ghcr.io/uw-ssec/llmoxie-litellm-fork:sha-386762834d2c9beea86b87a97d2be99c8885634d`; `litellm/llms/litellm_proxy/skills/` (`README.md`, `prompt_injection.py`, `sandbox_executor.py`, `handler.py`); `litellm/utils.py` (`async_post_call_success_deployment_hook`)

# Related Concepts
- [How LiteLLM stores skills and decides who can use them](../facts/litellm-stored-skills.md): The storage and access model the hook reads skills from
- [Running LiteLLM skill code in a Docker-in-Docker sandbox](../facts/litellm-skill-sandbox.md): Where the hook's code execution runs
- [/v1/messages goes to /v1/responses on OpenAI-type models](../facts/anthropic-messages-to-openai-models.md): The other fix needed for skills on /v1/messages with self-hosted models
- [LiteLLM is pinned by version and digest, and upgrades across migrations are one-way](../decisions/litellm-image-digest-pin-and-one-way-upgrade.md): Found in the pinned fork image
