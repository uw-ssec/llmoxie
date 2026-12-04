"""Every secret comes from a Secret that may already exist, or is generated on request."""

from __future__ import annotations

from base64 import b64decode

import pytest

from .helm import (
    PRODUCTION,
    REQUIRED_SECRETS,
    find,
    merge,
    render,
    render_error,
    without,
)


# The Secrets the chart can never make: a site's own servers and stores, and
# the backup destination outside the release.
NEVER_GENERATED = {
    "postgres.external",
    "redis.external",
    "objectStorage.s3",
    "objectStorage.azureBlob",
    "backup.destination",
}


@pytest.mark.parametrize("path,needs", REQUIRED_SECRETS)
def test_a_missing_secret_stops_the_render_and_is_named(path, needs):
    values = without(merge(PRODUCTION, needs), path)  # generation off
    err = render_error(values, base={})
    assert path in err
    if path in NEVER_GENERATED:
        # secrets.generate cannot produce it, so it is not offered.
        assert "secrets.generate" not in err and "cannot generate" in err, err
    else:
        assert "secrets.generate" in err


def test_generation_creates_the_litellm_keys_and_keeps_them():
    s = find(render(), "Secret", "litellm-keys")
    assert set(s["data"]) == {"master-key", "salt-key"}
    assert s["metadata"]["annotations"]["helm.sh/resource-policy"] == "keep"
    master_key = b64decode(s["data"]["master-key"])
    assert master_key.startswith(b"sk-") and len(master_key) == len("sk-") + 48


def test_no_salt_key_when_the_operator_says_so():
    s = find(
        render({"litellm": {"keys": {"noSaltKey": True}}}), "Secret", "litellm-keys"
    )
    assert set(s["data"]) == {"master-key"}


def test_an_existing_secret_is_never_rendered():
    assert not [d for d in render(base=PRODUCTION) if d["kind"] == "Secret"]


@pytest.mark.parametrize(
    "release,values,prefix",
    [
        ("prod", {}, "prod"),
        ("prod", {"fullnameOverride": "site-llm"}, "site-llm"),
    ],
)
def test_generated_secret_names_follow_the_release(release, values, prefix):
    secrets = [d for d in render(values, release=release) if d["kind"] == "Secret"]
    assert [s["metadata"]["name"] for s in secrets] == [
        f"{prefix}-{suffix}"
        for suffix in (
            "litellm-keys",
            "db-litellm",
            "db-mlflow",
            "redis",
            "object-storage",
        )
    ]


def test_an_existing_secret_wins_when_generation_is_on():
    docs = render({"litellm": {"keys": {"existingSecret": "site-litellm-keys"}}})
    names = [d["metadata"]["name"] for d in docs if d["kind"] == "Secret"]
    assert names  # generation is on: the logins are still generated
    assert "llmoxie-litellm-keys" not in names
