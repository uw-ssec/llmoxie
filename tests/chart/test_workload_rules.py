"""Rules every rendered object keeps, in every mode the chart supports."""

from __future__ import annotations

import pytest

from .helm import MODE_MATRIX, PRODUCTION, pod_specs, render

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
