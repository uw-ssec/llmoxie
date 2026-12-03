"""Tools for reading raw LiteLLM request logs and grouping them into sessions.

[`reader`][llmoxie.data.reader] flattens spend-log records into a tidy
DataFrame, and [`group_sessions`][llmoxie.data.group_sessions] turns the
records from an `llmoxie infra extract` export or the ADLS request logs into
one conversation per session.
"""
