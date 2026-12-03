"""CLI for the LLMoxie AI platform (LiteLLM gateway + MLflow observability)."""

from __future__ import annotations

from importlib.metadata import version

# Set at build time by hatch-vcs from the git tag (see pyproject.toml).
__version__ = version("llmoxie")

__all__ = ["__version__", "cli"]
