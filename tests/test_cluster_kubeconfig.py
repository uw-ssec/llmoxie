"""The cluster suite's guard on `KUBECONFIG`.

The suite creates and deletes pods, so it must refuse to start unless
`KUBECONFIG` names the cluster. Its conftest is loaded by path, so the suite
itself stays skipped here.
"""

import importlib.util
from pathlib import Path

import pytest

CONFTEST = Path(__file__).resolve().parent / "cluster" / "conftest.py"


def _require_kubeconfig():
    spec = importlib.util.spec_from_file_location("cluster_conftest", CONFTEST)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module._require_kubeconfig


@pytest.mark.parametrize("value", [None, "", ":"])
def test_a_kubeconfig_naming_no_path_is_refused(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("KUBECONFIG", raising=False)
    else:
        monkeypatch.setenv("KUBECONFIG", value)
    with pytest.raises(AssertionError, match="set KUBECONFIG"):
        _require_kubeconfig()()


def test_a_kubeconfig_naming_a_missing_file_is_refused(monkeypatch, tmp_path):
    monkeypatch.setenv("KUBECONFIG", str(tmp_path / "absent.yaml"))
    with pytest.raises(AssertionError, match="names no file"):
        _require_kubeconfig()()


def test_a_kubeconfig_naming_a_file_is_accepted(monkeypatch, tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text("apiVersion: v1\n")
    monkeypatch.setenv("KUBECONFIG", str(config))
    _require_kubeconfig()()
