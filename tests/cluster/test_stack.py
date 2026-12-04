"""The cluster holds what every later test relies on: Ready nodes, the
prerequisites, a route to the off-site stand-ins, and the release itself."""

from __future__ import annotations

from chart.helm import API_VERSIONS

from .conftest import Kube

# A small image with a shell, nslookup and wget, pinned by its multi-arch index.
BUSYBOX = "docker.io/library/busybox:1.37.0@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
OFFSITE_HOST = "offsite.llmoxie.internal"
BACKUP_STORE_PORT = 30900


def test_nodes_are_ready(kube: Kube) -> None:
    nodes = kube.json("get", "nodes")["items"]
    assert nodes, "the cluster has no nodes"
    for node in nodes:
        ready = [c for c in node["status"]["conditions"] if c["type"] == "Ready"]
        assert ready and ready[0]["status"] == "True", (
            f"node {node['metadata']['name']} is not Ready: {ready}"
        )


def test_prerequisites_are_installed(kube: Kube) -> None:
    served = {
        f"{crd['spec']['group']}/{version['name']}/{crd['spec']['names']['kind']}"
        for crd in kube.json("get", "crds")["items"]
        for version in crd["spec"]["versions"]
        if version["served"]
    }
    missing = [api for api in API_VERSIONS if api not in served]
    assert not missing, f"the cluster serves none of {missing}"


def test_bundled_traefik_is_off(kube: Kube) -> None:
    deployments = kube.json("get", "deployments", "-n", "kube-system")["items"]
    names = [d["metadata"]["name"] for d in deployments]
    assert "traefik" not in names, f"kube-system runs {names}"


def test_pods_reach_the_offsite_cluster(kube: Kube, values: dict) -> None:
    # The backup destination is off-site in every configuration.
    destination = values["backup"]["destination"]
    if destination["protocol"] == "azureBlob":
        # The site's Azure Blob (Azurite) wants a signed request, and any HTTP
        # answer shows the route.
        settings = kube.secret(destination["existingSecret"], "connection-string")
        url = dict(p.split("=", 1) for p in settings.split(";") if p)["BlobEndpoint"]
        fetch = f"wget -S -T 10 -O /dev/null {url} 2>&1 | grep 'HTTP/1.1'"
    else:
        # The backup store's readiness endpoint answers without credentials.
        url = f"http://{OFFSITE_HOST}:{BACKUP_STORE_PORT}/health/ready"
        fetch = f"wget -q -T 10 -O - {url}"
    log = kube.run_once(
        BUSYBOX, ["sh", "-c", f"nslookup {OFFSITE_HOST} && {fetch}"], {}
    )
    assert OFFSITE_HOST in log, log


def test_release_is_installed(values: dict) -> None:
    # `--all` merges the chart's defaults, so every top-level value is present.
    assert {"litellm", "postgres", "backup"} <= values.keys(), sorted(values)
