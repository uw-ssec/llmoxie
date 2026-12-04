"""Rules every rendered object keeps, in every mode the chart supports."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from .helm import CHART, MODE_MATRIX, PRODUCTION, pod_specs, render

CLUSTER_SCOPED = {
    "ClusterRole",
    "ClusterRoleBinding",
    "CustomResourceDefinition",
    "Namespace",
    "StorageClass",
    "PersistentVolume",
}
HOOK_ANNOTATION_PREFIXES = ("helm.sh/hook", "argocd.argoproj.io/hook")
# (workload, container) pairs that cannot run as non-root; each needs a comment
# naming the image limit that forces it.
ROOT_EXCEPTIONS: set[tuple[str, str]] = set()


@pytest.mark.parametrize("values", MODE_MATRIX)
def test_every_pod_meets_the_workload_rules(values: dict) -> None:
    docs = render(values)
    # The Barman Cloud plugin adds a sidecar to the operator's PostgreSQL pods,
    # with the resources the ObjectStore names.
    for store in [d for d in docs if d["kind"] == "ObjectStore"]:
        resources = store["spec"]["instanceSidecarConfiguration"]["resources"]
        assert resources["requests"] and resources["limits"], store["metadata"]
    for name, spec in pod_specs(docs):
        assert spec["enableServiceLinks"] is False, name
        for c in [*spec.get("initContainers", []), *spec["containers"]]:
            assert c["resources"]["requests"] and c["resources"]["limits"], (
                name,
                c["name"],
            )
            sc = c["securityContext"]
            assert sc["allowPrivilegeEscalation"] is False
            assert sc["capabilities"]["drop"] == ["ALL"]
            assert sc["runAsNonRoot"] is True or (name, c["name"]) in ROOT_EXCEPTIONS


@pytest.mark.parametrize("values", MODE_MATRIX)
def test_nothing_cluster_wide_and_everything_in_the_namespace(values: dict) -> None:
    for doc in render(values):
        assert doc["kind"] not in CLUSTER_SCOPED
        assert doc["metadata"].get("namespace", "llmoxie") == "llmoxie"


@pytest.mark.parametrize("values", MODE_MATRIX)
def test_no_hooks(values: dict) -> None:
    for doc in render(values):
        annotations = doc["metadata"].get("annotations") or {}
        hooks = [key for key in annotations if key.startswith(HOOK_ANNOTATION_PREFIXES)]
        assert not hooks, (doc["kind"], doc["metadata"]["name"], hooks)


def test_production_render_is_deterministic() -> None:
    assert render(base=PRODUCTION) == render(base=PRODUCTION)


def _pod_templates(docs: list[dict]) -> dict[tuple[str, str], dict]:
    """Each workload's pod template, by (kind, name)."""
    templates = {}
    for doc in docs:
        spec = doc.get("spec", {})
        if doc["kind"] == "CronJob":
            spec = spec["jobTemplate"]["spec"]
        if "template" in spec:
            templates[(doc["kind"], doc["metadata"]["name"])] = spec["template"]
    return templates


@pytest.mark.parametrize("values", MODE_MATRIX)
def test_a_chart_version_bump_alone_changes_no_pod(
    values: dict, tmp_path: Path
) -> None:
    # A pod template carrying the chart version restarts every pod on every
    # chart release, and renames and re-runs the hashed Jobs.
    bumped = tmp_path / "llmoxie"
    shutil.copytree(CHART, bumped)
    chart_yaml = bumped / "Chart.yaml"
    text = chart_yaml.read_text()
    assert "\nversion: 0.0.0\n" in text
    chart_yaml.write_text(text.replace("\nversion: 0.0.0\n", "\nversion: 9.9.9\n"))
    before = render(values)
    after = render(values, chart=bumped)
    assert _pod_templates(after) == _pod_templates(before)
    # The objects themselves still say which chart made them.
    for doc in after:
        assert doc["metadata"]["labels"]["helm.sh/chart"] == "llmoxie-9.9.9", doc
