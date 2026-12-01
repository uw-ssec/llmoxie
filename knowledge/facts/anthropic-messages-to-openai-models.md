---
type: Fact
title: /v1/messages goes to /v1/responses on OpenAI-type models
description: "LiteLLM sends /v1/messages requests for openai/ deployments to the model's Responses API, which self-hosted servers often lack; LITELLM_USE_CHAT_COMPLETIONS_URL_FOR_ANTHROPIC_MESSAGES=true sends them to chat completions instead."
tags: [litellm, self-hosted, routing]
generated: { by: "claude-code:claude-opus-5-5", at: "2026-12-01T03:27:59Z" }
status: stable
---

**Status at 31e7c10:** observed on the fork image (`sha-3867628`, v1.108.6), 2026-12-01, with a stand-in OpenAI-compatible server that logged each request.

A `/v1/messages` (Anthropic format) request to a deployment with an `openai/` model is sent to the model's `/v1/responses` (OpenAI's Responses API, with `input` and `max_output_tokens`), not to `/v1/chat/completions`. That happens with or without skills. Self-hosted OpenAI-compatible servers often implement only chat completions, so such requests fail; against the stand-in server it was a 500.

Setting `LITELLM_USE_CHAT_COMPLETIONS_URL_FOR_ANTHROPIC_MESSAGES=true` in LiteLLM's environment (read into `litellm.use_chat_completions_url_for_anthropic_messages`) sends them to `/v1/chat/completions` instead; observed working after a restart. It applies to every deployment, so leave it off where a model needs the Responses API.

**Sources:** `litellm/__init__.py` in the fork image
