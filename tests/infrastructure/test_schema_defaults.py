"""Regression tests for default construction of LLMoxieConfig.

Covers https://github.com/uw-ssec/llmaven/issues/140: LLMoxieConfig used
``default_factory=BackupJobConfig`` while ``BackupJobConfig.database`` had no
default, so any LLMoxieConfig() without an explicit backup_job raised — which
broke ``llmaven infra init`` (via get_config_template_yaml).
"""

from __future__ import annotations

import pytest

from llmoxie.infrastructure.config.defaults import (
    generate_default_config,
    get_config_template_yaml,
)
from llmoxie.infrastructure.config.schema import (
    BackupJobConfig,
    DatabaseConfig,
    LLMoxieConfig,
)


def test_backup_job_config_constructs_with_no_args():
    job = BackupJobConfig()
    assert job.enabled is False
    assert job.database == "llmaven"


def test_llmaven_config_constructs_with_defaults():
    config = LLMoxieConfig()
    # The default backup job is present and disabled.
    assert config.backup_job.enabled is False
    assert config.backup_job.database == "llmaven"


def test_default_backup_database_is_a_valid_default_database():
    """If backups are enabled without changing the database, validation passes."""
    assert BackupJobConfig().database in DatabaseConfig().databases


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_generate_default_config_succeeds(environment):
    config = generate_default_config(environment)
    assert config.backup_job.database == "llmaven"


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_get_config_template_yaml_succeeds(environment):
    # This is the `llmaven infra init` code path; it must not raise.
    template = get_config_template_yaml(environment)
    assert isinstance(template, str)
    assert "project:" in template


def test_enabling_backup_with_default_database_passes_validation():
    config = LLMoxieConfig(backup_job=BackupJobConfig(enabled=True))
    assert config.backup_job.enabled is True


def test_validator_still_rejects_enabled_with_unknown_database():
    """The fix must not weaken the existing cross-field validation."""
    with pytest.raises(Exception) as exc:
        LLMoxieConfig(
            backup_job=BackupJobConfig(enabled=True, database="not_a_real_db")
        )
    assert "not_a_real_db" in str(exc.value)


# CI publishes ghcr.io/uw-ssec/llmoxie-<service> (build-services.yml names
# images after the repository). The llmaven-* packages stopped receiving builds
# at the repo rename, so a default pointing there deploys a frozen image.
PUBLISHED_IMAGE_PREFIX = "ghcr.io/uw-ssec/llmoxie-"


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_default_images_are_the_published_llmoxie_images(environment):
    for config in (LLMoxieConfig(), generate_default_config(environment)):
        assert config.mlflow.image.startswith(PUBLISHED_IMAGE_PREFIX)
        assert config.litellm.image.startswith(PUBLISHED_IMAGE_PREFIX)
        assert config.backup_job.image.startswith(PUBLISHED_IMAGE_PREFIX)


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_config_template_names_no_frozen_llmaven_image(environment):
    # `llmaven infra init` writes this template; it must not hand out a frozen
    # image or the never-published llmaven-api one.
    template = get_config_template_yaml(environment)
    assert "ghcr.io/uw-ssec/llmaven-" not in template
    assert "llmaven_api" not in template
