"""Every secret comes from a Secret that may already exist, or is generated on request."""

from __future__ import annotations

import pytest

from .helm import (
    PRODUCTION,
    REQUIRED_SECRETS,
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


def test_an_existing_secret_is_never_rendered():
    assert not [d for d in render(base=PRODUCTION) if d["kind"] == "Secret"]
