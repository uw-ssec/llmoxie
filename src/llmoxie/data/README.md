# Request-log tools

Utilities for working with raw LiteLLM request/response data, from either export
path described in the
[data pipeline epic](https://github.com/uw-ssec/llmoxie-analysis/issues/1) (now
in the `llmoxie-analysis` repository):

- **ADLS** (preferred — never truncates message content): one `.json` file per
  request, written by `AdlLogger`
  (`src/llmoxie/infrastructure/resources/adl_logger.py`) to
  `logs/<yyyy>/<mm>/<dd>/<request_id>.json` in the `litellm-logs` container.
- **LiteLLM PostgreSQL spend logs** (fallback, may truncate long messages):
  exported via

  ```sh
  pixi shell -e llmoxie
  llmoxie infra extract --from 2026-01-01 --to 2026-03-31 --out jan-feb-march-2026.zip -e .env
  ```

  The env file (or your shell environment, which takes precedence) must set
  `LLMOXIE_SECRETS_LITELLM_BASE_URL` and `LLMOXIE_SECRETS_LITELLM_MASTER_KEY`.
  Without `--out`, the zip is named
  `llmaven_litellm_spend_logs_<from>_to_<to>.zip` in the current directory.

- **`reader.py`** — flattens raw request/response records in the spend-log
  format into a tidy per-content-block DataFrame (`group_sessions.py` converts
  ADLS records to that format before passing them in), plus helpers for
  deduplicating resent history and picking the longest request per session. See
  the docstring on each function for details.
- **`group_sessions.py`** — groups raw requests into full per-session
  conversations (addresses [#46](https://github.com/uw-ssec/llmoxie/issues/46)).
  See the docstring on each function for details.

## Grouping requests into sessions

```sh
pixi run -e llmoxie python -m llmoxie.data.group_sessions path/to/jan-feb-march-2026.zip -o sessions.jsonl
pixi run -e llmoxie python -m llmoxie.data.group_sessions path/to/adls/logs/ --format parquet
```

The input path accepts:

- a single `.jsonl` file (the `litellm_spend_logs_*.jsonl` format from
  `llmoxie infra extract`)
- a single `.json` file (one request per file, the ADLS format)
- a directory containing either, searched recursively (so the ADLS
  `<yyyy>/<mm>/<dd>/` layout works)
- a `.zip` of any of the above (read directly from the archive, nothing is
  extracted to disk)

Output defaults to JSONL, one JSON object per line, one line per session:

```json
{
  "session_id": "...",
  "device_id": "...",
  "account_uuid": "...",
  "user_api_key_alias": "example-key-alias",
  "models": ["claude-sonnet-4-5-20250929"],
  "n_requests": 205,
  "total_spend": 17.07,
  "total_tokens": 19794027,
  "start_time": "2026-03-19T18:23:02.530000Z",
  "end_time": "2026-03-19T22:38:38.010000Z",
  "messages": [
    { "role": "user", "content": [{ "type": "text", "text": "..." }] },
    {
      "role": "assistant",
      "content": [
        {
          "type": "tool_use",
          "name": "...",
          "id": "...",
          "input": { "...": "..." }
        }
      ]
    }
  ]
}
```

Pass `--format parquet` for a flat table instead, one row per message block,
with session-level fields (spend, tokens, time span, ...) repeated onto every
row. Useful for tools that work better with a flat table than nested JSON.
There's no analysis notebook in this repo; new analysis and data-pipeline work
belongs in [llmoxie-analysis](https://github.com/uw-ssec/llmoxie-analysis). If
you have a notebook, try it against both formats and see which is easier to work
with.

Files written:

- Without `-o`/`--output`, the output is `sessions.jsonl` or `sessions.parquet`
  (depending on `--format`) in the current directory. The tool refuses to run if
  the output file already exists; pass a different `-o` or remove the old file.
- When the input is a single `.jsonl` file (not a directory or `.zip`), the tool
  first streams the records into an intermediate Parquet of message blocks and
  keeps it, along with a JSON file of per-session stats. By default they sit
  next to the output: for `-o sessions.jsonl` they are `sessions.blocks.parquet`
  and `sessions.blocks.parquet.stats.json`. `--parquet-cache PATH` puts the
  Parquet at `PATH` and the stats at `PATH.stats.json`. The flag has no effect
  for other inputs, which are loaded straight into memory and leave no cache.
- If that Parquet already exists, the tool skips reading the input and reuses
  the Parquet and its stats file, without checking that they came from the same
  input. It stops with an error if the Parquet exists but the stats file is
  missing. Delete both files, or pass a different `--parquet-cache`, whenever
  the input changes.

Notes:

- Each request re-sends the _entire_ conversation so far, so a session's
  messages are reconstructed from its single longest/most-recent request rather
  than merged across requests.
- `total_spend`/`total_tokens` are summed across every request in the session,
  so they reflect total resources consumed (including the resent-history
  overhead), not the length of the final conversation.
- Requests with no `session_id` (in `end_user` for the spend-log format, or
  `kwargs.standard_logging_object.end_user` for ADLS) can't be grouped and are
  skipped — the script logs how many.
- ADLS records from non-chat-completions API calls (e.g. GitHub Copilot traffic
  through OpenAI's Responses API) have their reply under `response.output`
  rather than `response.choices`, which isn't parsed yet — reader.py logs a
  warning and that request's final reply is simply missing from the session.
  Parsing that shape is follow-up work for
  [llmoxie-analysis](https://github.com/uw-ssec/llmoxie-analysis) if that
  traffic needs to be included.

On the Jan–Mar 2026 dump: 11,992 requests → 279 sessions in ~10s.
