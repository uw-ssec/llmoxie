"""ensure_bucket.py, the init container that makes a consumer's bucket, run
against stub boto3 and Azure modules instead of a store."""

from __future__ import annotations

import importlib.util
import sys
import types

import pytest

from .helm import CHART

SCRIPT = CHART / "files" / "ensure_bucket.py"
SECRET_KEY = "s3cr3t-key-never-printed"
CONNECTION_STRING = (
    "DefaultEndpointsProtocol=https;AccountName=siteaccount;"
    "AccountKey=YWNjb3VudC1rZXktbmV2ZXItcHJpbnRlZA==;EndpointSuffix=core.windows.net"
)


class ClientError(Exception):
    def __init__(self, error_response: dict, operation_name: str) -> None:
        super().__init__(f"{operation_name}: {error_response['Error']['Code']}")
        self.response = error_response


class BotoConnectionError(Exception):
    pass


class EndpointConnectionError(BotoConnectionError):
    pass


class HTTPClientError(Exception):
    pass


def client_error(code: str, status: int, op: str = "HeadBucket") -> ClientError:
    return ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, op
    )


class FakeS3:
    """Answers head_bucket and create_bucket from scripted outcomes."""

    def __init__(self) -> None:
        self.head: list = []  # each an exception to raise, or None for success
        self.create: list = []
        self.calls: list[tuple[str, dict]] = []

    def _answer(self, outcomes: list, name: str, kwargs: dict):
        self.calls.append((name, kwargs))
        outcome = outcomes.pop(0) if outcomes else None
        if outcome is not None:
            raise outcome
        return {}

    def head_bucket(self, **kwargs):
        return self._answer(self.head, "head_bucket", kwargs)

    def create_bucket(self, **kwargs):
        return self._answer(self.create, "create_bucket", kwargs)

    def made(self, name: str) -> list[dict]:
        return [kwargs for call, kwargs in self.calls if call == name]


@pytest.fixture
def s3(monkeypatch: pytest.MonkeyPatch) -> FakeS3:
    """Stub boto3 and botocore; Azure's SDK is not importable."""
    fake = FakeS3()
    clients: list[dict] = []
    boto3 = types.ModuleType("boto3")

    def client(service, **kwargs):
        clients.append({"service": service, **kwargs})
        return fake

    boto3.client = client
    botocore = types.ModuleType("botocore")
    config = types.ModuleType("botocore.config")
    config.Config = lambda **kwargs: kwargs
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = ClientError
    exceptions.ConnectionError = BotoConnectionError
    exceptions.EndpointConnectionError = EndpointConnectionError
    exceptions.HTTPClientError = HTTPClientError
    for name, module in {
        "boto3": boto3,
        "botocore": botocore,
        "botocore.config": config,
        "botocore.exceptions": exceptions,
        "azure": None,  # an import of it fails
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv("STORAGE_PROTOCOL", "s3")
    monkeypatch.setenv("BUCKET", "mlflow")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "access")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", SECRET_KEY)
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://llmoxie-object-storage:9000")
    fake.clients = clients
    return fake


class ResourceExistsError(Exception):
    pass


class HttpResponseError(Exception):
    def __init__(self, message: str = "", status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class ServiceRequestError(Exception):
    pass


class ServiceResponseError(Exception):
    pass


class FakeContainer:
    def __init__(self) -> None:
        self.outcomes: list = []
        self.created: list[str] = []
        self.opened: list[tuple[str, str]] = []

    def from_connection_string(self, conn_str, container_name, **kwargs):
        self.opened.append((conn_str, container_name))
        self.name = container_name
        return self

    def create_container(self):
        outcome = self.outcomes.pop(0) if self.outcomes else None
        if outcome is not None:
            raise outcome
        self.created.append(self.name)


@pytest.fixture
def azure(monkeypatch: pytest.MonkeyPatch) -> FakeContainer:
    """Stub the Azure Blob SDK; boto3 is not importable."""
    fake = FakeContainer()
    modules = {
        name: types.ModuleType(name)
        for name in (
            "azure",
            "azure.core",
            "azure.core.exceptions",
            "azure.storage",
            "azure.storage.blob",
        )
    }
    exc = modules["azure.core.exceptions"]
    exc.ResourceExistsError = ResourceExistsError
    exc.HttpResponseError = HttpResponseError
    exc.ServiceRequestError = ServiceRequestError
    exc.ServiceResponseError = ServiceResponseError
    modules["azure.storage.blob"].ContainerClient = fake
    for name, module in {**modules, "boto3": None, "botocore": None}.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv("STORAGE_PROTOCOL", "azureBlob")
    monkeypatch.setenv("BUCKET", "mlflow")
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", CONNECTION_STRING)
    return fake


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch):
    """The script as a module, with sleeps that return at once."""
    spec = importlib.util.spec_from_file_location("ensure_bucket", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.slept = []
    monkeypatch.setattr(module.time, "sleep", module.slept.append)
    monkeypatch.setenv("WAIT_SECONDS", "600")
    return module


# --- S3 ----------------------------------------------------------------------------


def test_existing_bucket_is_left_alone(s3, script):
    assert script.main() == 0
    assert s3.made("head_bucket") == [{"Bucket": "mlflow"}]
    assert s3.made("create_bucket") == []


def test_missing_bucket_is_created_once(s3, script):
    s3.head = [client_error("404", 404)]
    assert script.main() == 0
    assert s3.made("create_bucket") == [{"Bucket": "mlflow"}]


def test_missing_bucket_by_its_s3_code_is_created(s3, script):
    s3.head = [client_error("NoSuchBucket", 404)]
    assert script.main() == 0
    assert len(s3.made("create_bucket")) == 1


def test_any_other_error_is_raised(s3, script):
    s3.head = [client_error("403", 403)]
    with pytest.raises(ClientError):
        script.main()
    assert s3.made("create_bucket") == []


def test_a_bucket_made_meanwhile_by_a_sibling_counts_as_made(s3, script):
    s3.head = [client_error("404", 404)]
    s3.create = [client_error("BucketAlreadyOwnedByYou", 409, "CreateBucket")]
    assert script.main() == 0


def test_a_bucket_someone_else_owns_is_raised(s3, script):
    s3.head = [client_error("404", 404)]
    s3.create = [client_error("BucketAlreadyExists", 409, "CreateBucket")]
    with pytest.raises(ClientError):
        script.main()


def test_store_not_up_yet_is_retried(s3, script):
    s3.head = [EndpointConnectionError("no route"), EndpointConnectionError("no route")]
    assert script.main() == 0
    assert len(s3.made("head_bucket")) == 3
    assert len(script.slept) == 2


def test_a_store_still_starting_is_retried(s3, script):
    s3.head = [client_error("503", 503), HTTPClientError("connection closed")]
    assert script.main() == 0
    assert len(s3.made("head_bucket")) == 3


def test_a_store_that_never_comes_up_is_given_up_on(s3, script, monkeypatch, capsys):
    monkeypatch.setenv("WAIT_SECONDS", "0")
    s3.head = [EndpointConnectionError("no route")] * 5
    assert script.main() == 1
    assert len(s3.made("head_bucket")) == 1
    assert "gave up" in capsys.readouterr().err


def test_the_endpoint_and_region_come_from_the_environment(s3, script, monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-1")
    s3.head = [client_error("404", 404)]
    assert script.main() == 0
    [client] = s3.clients
    assert client["service"] == "s3"
    assert client["endpoint_url"] == "http://llmoxie-object-storage:9000"
    assert s3.made("create_bucket") == [
        {
            "Bucket": "mlflow",
            "CreateBucketConfiguration": {"LocationConstraint": "eu-west-1"},
        }
    ]


def test_aws_itself_has_no_endpoint(s3, script, monkeypatch):
    monkeypatch.delenv("AWS_ENDPOINT_URL")
    assert script.main() == 0
    assert s3.clients[0]["endpoint_url"] is None


def test_no_key_is_printed(s3, script, monkeypatch, capsys):
    # Even when an SDK puts a credential into its message.
    monkeypatch.setenv("WAIT_SECONDS", "0")
    s3.head = [EndpointConnectionError(f"failed with {SECRET_KEY}")]
    assert script.main() == 1
    out = capsys.readouterr()
    assert SECRET_KEY not in out.out + out.err


# --- Azure Blob --------------------------------------------------------------------


def test_azure_missing_container_is_created(azure, script):
    assert script.main() == 0
    assert azure.created == ["mlflow"]
    assert azure.opened == [(CONNECTION_STRING, "mlflow")]


def test_azure_container_exists(azure, script):
    azure.outcomes = [ResourceExistsError("ContainerAlreadyExists")]
    assert script.main() == 0
    assert azure.created == []


def test_azure_any_other_error_is_raised(azure, script):
    azure.outcomes = [HttpResponseError("AuthorizationFailure", status_code=403)]
    with pytest.raises(HttpResponseError):
        script.main()


def test_azure_store_not_up_yet_is_retried(azure, script):
    azure.outcomes = [
        ServiceRequestError("connection refused"),
        HttpResponseError("ServerBusy", status_code=503),
    ]
    assert script.main() == 0
    assert azure.created == ["mlflow"]
    assert len(script.slept) == 2


def test_azure_connection_string_is_never_printed(azure, script, monkeypatch, capsys):
    monkeypatch.setenv("WAIT_SECONDS", "0")
    azure.outcomes = [ServiceRequestError(f"bad: {CONNECTION_STRING}")]
    assert script.main() == 1
    out = capsys.readouterr()
    assert "AccountKey" not in out.out + out.err
    assert CONNECTION_STRING not in out.out + out.err


# --- Inputs ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "protocol,bucket", [("gcs", "mlflow"), ("", "mlflow"), ("s3", "")]
)
def test_bad_inputs_stop_before_any_call(
    s3, script, monkeypatch, capsys, protocol, bucket
):
    monkeypatch.setenv("STORAGE_PROTOCOL", protocol)
    monkeypatch.setenv("BUCKET", bucket)
    assert script.main() == 2
    assert s3.calls == []
    assert capsys.readouterr().err
