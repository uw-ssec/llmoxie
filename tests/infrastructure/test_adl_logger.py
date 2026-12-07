"""Tests for the ADLS request logger callback (loaded without LiteLLM or Azure SDKs)."""

import asyncio
import importlib.util
import json
import logging
import re
import sys
import types
from datetime import datetime
from types import SimpleNamespace
from pathlib import Path

import pytest

LOGGER_PATH = (
    Path(__file__).parents[2] / "src/llmoxie/infrastructure/resources/adl_logger.py"
)
PROVIDER_KEY = "sk-provider-secret-0123456789"
VIRTUAL_KEY = "sk-litellm-virtual-key-abcdef"
HASHED_KEY = "a" * 64

# The S3 settings the logger reads, and the standard ones it leaves to boto3.
LOG_S3_VARIABLES = (
    "LLMOXIE_LOG_ENDPOINT_URL",
    "LLMOXIE_LOG_REGION",
    "LLMOXIE_LOG_ACCESS_KEY_ID",
    "LLMOXIE_LOG_SECRET_ACCESS_KEY",
)
STANDARD_AWS_VARIABLES = (
    "AWS_ENDPOINT_URL",
    "AWS_DEFAULT_REGION",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
)


@pytest.fixture(autouse=True)
def _no_store_settings_from_the_host(monkeypatch):
    for name in (*LOG_S3_VARIABLES, *STANDARD_AWS_VARIABLES):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def adl_logger(monkeypatch):
    """The module, with its uploads captured in `module.uploaded`."""
    uploaded: dict[str, bytes] = {}

    class BlobClient:
        def __init__(self, name):
            self.name = name

        @classmethod
        def from_connection_string(cls, conn, container_name, blob_name):
            return cls(blob_name)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def upload_blob(self, data, overwrite):
            uploaded[self.name] = data

    class ContainerClient:
        @classmethod
        def from_connection_string(cls, conn, container):
            return cls()

        def create_container(self):
            pass

    stubs = {
        "litellm": types.ModuleType("litellm"),
        "litellm.integrations": types.ModuleType("litellm.integrations"),
        "litellm.integrations.custom_logger": types.ModuleType(
            "litellm.integrations.custom_logger"
        ),
        "azure": types.ModuleType("azure"),
        "azure.core": types.ModuleType("azure.core"),
        "azure.core.exceptions": types.ModuleType("azure.core.exceptions"),
        "azure.storage": types.ModuleType("azure.storage"),
        "azure.storage.blob": types.ModuleType("azure.storage.blob"),
        "azure.storage.blob.aio": types.ModuleType("azure.storage.blob.aio"),
    }
    stubs["litellm"].completion_cost = lambda completion_response: 0.0
    stubs["litellm.integrations.custom_logger"].CustomLogger = type(
        "CustomLogger", (), {}
    )
    stubs["azure.core.exceptions"].ResourceExistsError = type(
        "ResourceExistsError", (Exception,), {}
    )
    stubs["azure.storage.blob"].ContainerClient = ContainerClient
    stubs["azure.storage.blob.aio"].BlobClient = BlobClient
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", "UseDevelopmentStorage=true")
    monkeypatch.delenv("LLMOXIE_LOG_BUCKET", raising=False)

    module = _load()
    module.uploaded = uploaded
    return module


def _load():
    spec = importlib.util.spec_from_file_location("adl_logger", LOGGER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _log(module, kwargs) -> str:
    start = datetime(2026, 11, 18, 12, 0, 0)
    # A private loop: asyncio.run() would leave no current loop behind, which
    # breaks the Pulumi tests that run after this file.
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(
            module.proxy_handler_instance.async_log_success_event(
                kwargs, None, start, start
            )
        )
    finally:
        loop.close()
    (data,) = module.uploaded.values()
    return data.decode("utf-8")


def _kwargs():
    """The parts of LiteLLM's callback kwargs that carry credentials, after a real call."""
    return {
        "model": "openai/gpt-x",
        "messages": [{"role": "user", "content": "PROMPT-MARKER"}],
        "api_key": PROVIDER_KEY,
        "litellm_params": {
            "api_key": PROVIDER_KEY,
            "api_base": "https://api.example.org/v1",
            "metadata": {
                "user_api_key": HASHED_KEY,
                "user_api_key_hash": HASHED_KEY,
                "user_api_key_alias": "alice-key",
                "headers": {"authorization": f"Bearer {VIRTUAL_KEY}"},
            },
        },
        "optional_params": {"extra_headers": {"x-api-key": PROVIDER_KEY}},
        "proxy_server_request": {
            "headers": {"Authorization": f"Bearer {VIRTUAL_KEY}"},
            "body": {"model": "gpt-x"},
        },
        # A credential that also ends up inside a field with an innocent name.
        "original_response": f"request sent with api_key='{PROVIDER_KEY}'",
        "standard_logging_object": {"id": "chatcmpl-1"},
        "usage": {"total_tokens": 12, "completion_tokens": 4},
    }


def test_record_holds_no_credential(adl_logger):
    text = _log(adl_logger, _kwargs())
    assert PROVIDER_KEY not in text
    assert VIRTUAL_KEY not in text
    assert "[redacted]" in text


def test_record_keeps_what_the_logs_are_for(adl_logger):
    record = json.loads(_log(adl_logger, _kwargs()))
    kwargs = record["kwargs"]
    assert kwargs["messages"][0]["content"] == "PROMPT-MARKER"
    assert kwargs["litellm_params"]["api_base"] == "https://api.example.org/v1"
    # LiteLLM's own hashed key ids stay, so records can still be grouped by key.
    metadata = kwargs["litellm_params"]["metadata"]
    assert metadata["user_api_key_hash"] == HASHED_KEY
    assert metadata["user_api_key"] == HASHED_KEY
    assert metadata["user_api_key_alias"] == "alice-key"
    assert kwargs["usage"] == {"total_tokens": 12, "completion_tokens": 4}


def test_record_path_is_unchanged(adl_logger):
    _log(adl_logger, _kwargs())
    assert list(adl_logger.uploaded) == ["logs/2026/11/18/chatcmpl-1.json"]


# --- S3 -------------------------------------------------------------------------

BUCKET = "litellm-logs"
START = datetime(2026, 11, 18, 12, 0, 0)


class ClientError(Exception):
    """botocore's ClientError: the error code is in `response`."""

    def __init__(self, code, operation):
        super().__init__(f"An error occurred ({code}) when calling {operation}")
        self.response = {"Error": {"Code": code}}


class EndpointConnectionError(Exception):
    pass


class FakeS3:
    """An S3 store that can be down, and whose bucket may not exist yet."""

    def __init__(self, bucket_exists=True):
        self.bucket_exists = bucket_exists
        self.down = False
        # Set to make another creator win: "BucketAlreadyOwnedByYou" (another
        # request of ours) or "BucketAlreadyExists" (someone else's bucket).
        self.created_first_by: str | None = None
        self.objects: dict[str, bytes] = {}
        self.calls: list[tuple[str, dict]] = []

    def _call(self, name, kwargs):
        self.calls.append((name, kwargs))
        if self.down:
            raise EndpointConnectionError(
                'Could not connect to the endpoint URL: "http://store:9000/"'
            )

    def head_bucket(self, **kwargs):
        self._call("head_bucket", kwargs)
        if not self.bucket_exists:
            raise ClientError("404", "HeadBucket")
        return {}

    def create_bucket(self, **kwargs):
        self._call("create_bucket", kwargs)
        self.bucket_exists = True
        if self.created_first_by:
            raise ClientError(self.created_first_by, "CreateBucket")

    def put_object(self, **kwargs):
        self._call("put_object", kwargs)
        if not self.bucket_exists:
            raise ClientError("NoSuchBucket", "PutObject")
        self.objects[kwargs["Key"]] = kwargs["Body"]

    def count(self, name):
        return sum(1 for call, _ in self.calls if call == name)


def stub_boto3(monkeypatch, client):
    """Stub boto3 and botocore; `boto3.client` returns `client` and records its arguments."""
    created: list[tuple[tuple, dict]] = []

    def make_client(*args, **kwargs):
        created.append((args, kwargs))
        # boto3 would resolve a missing region from its own chain; here, none.
        client.meta = SimpleNamespace(region_name=kwargs.get("region_name"))
        return client

    class Config:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    stubs = {
        "boto3": types.ModuleType("boto3"),
        "botocore": types.ModuleType("botocore"),
        "botocore.config": types.ModuleType("botocore.config"),
        "botocore.exceptions": types.ModuleType("botocore.exceptions"),
    }
    stubs["boto3"].client = make_client
    stubs["botocore.config"].Config = Config
    stubs["botocore.exceptions"].ClientError = ClientError
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)
    return created


def stub_litellm(monkeypatch):
    stubs = {
        "litellm": types.ModuleType("litellm"),
        "litellm.integrations": types.ModuleType("litellm.integrations"),
        "litellm.integrations.custom_logger": types.ModuleType(
            "litellm.integrations.custom_logger"
        ),
    }
    stubs["litellm"].completion_cost = lambda completion_response: 0.0
    stubs["litellm.integrations.custom_logger"].CustomLogger = type(
        "CustomLogger", (), {}
    )
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)


def no_azure_sdk(monkeypatch):
    """Make any import of the Azure SDK fail, as in an image without it."""
    for name in (
        "azure",
        "azure.core",
        "azure.core.exceptions",
        "azure.storage",
        "azure.storage.blob",
        "azure.storage.blob.aio",
    ):
        monkeypatch.setitem(sys.modules, name, None)


@pytest.fixture
def log_lines():
    """What the logger writes, captured before the module is loaded."""
    lines: list[str] = []

    class Collect(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())

    handler = Collect()
    target = logging.getLogger("adl_logger")
    target.addHandler(handler)
    yield lines
    target.removeHandler(handler)


@pytest.fixture
def no_boto3(monkeypatch):
    """Make any import of boto3 or botocore fail, as in an image without them."""
    for name in ("boto3", "botocore", "botocore.config", "botocore.exceptions"):
        monkeypatch.setitem(sys.modules, name, None)


def load_s3(monkeypatch, store, *, connection_string=None, block_azure=True):
    stub_litellm(monkeypatch)
    if block_azure:
        no_azure_sdk(monkeypatch)
    created = stub_boto3(monkeypatch, store)
    monkeypatch.setenv("LLMOXIE_LOG_BUCKET", BUCKET)
    if connection_string:
        monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", connection_string)
    else:
        monkeypatch.delenv("AZURE_STORAGE_CONNECTION_STRING", raising=False)
    module = _load()
    module.uploaded = store.objects
    module.s3 = store
    module.created = created
    return module


@pytest.fixture
def s3_logger(monkeypatch):
    """The module in S3 mode, with its uploads captured in `module.uploaded`."""
    # The Azure SDK stays importable, so the Azure module can run beside it.
    return load_s3(monkeypatch, FakeS3(), block_azure=False)


@pytest.fixture
def azure_logger(adl_logger):
    return adl_logger


def _run(coro):
    # A private loop, for the reason given in _log.
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _log_request(module):
    _run(
        module.proxy_handler_instance.async_log_success_event(
            _kwargs(), None, START, START
        )
    )


def test_both_protocols_write_the_same_key_and_body(azure_logger, s3_logger):
    _log_request(azure_logger)
    _log_request(s3_logger)
    assert azure_logger.uploaded == s3_logger.uploaded  # {key: bytes}
    (key,) = s3_logger.uploaded
    assert re.fullmatch(r"logs/\d{4}/\d{2}/\d{2}/[^/]+\.json", key)
    assert PROVIDER_KEY.encode() not in s3_logger.uploaded[key]
    assert VIRTUAL_KEY.encode() not in s3_logger.uploaded[key]


def test_azure_is_used_when_only_the_connection_string_is_set(no_boto3, adl_logger):
    # boto3 cannot be imported here, so the module loaded without touching it.
    _log_request(adl_logger)
    assert list(adl_logger.uploaded) == ["logs/2026/11/18/chatcmpl-1.json"]


def test_s3_is_used_when_the_log_bucket_is_set(monkeypatch):
    # The connection string is set too, and the Azure SDK cannot be imported:
    # the bucket wins, and the Azure path is never entered.
    store = FakeS3()
    module = load_s3(monkeypatch, store, connection_string="UseDevelopmentStorage=true")
    _log_request(module)
    assert list(store.objects) == ["logs/2026/11/18/chatcmpl-1.json"]
    assert module.created[0][0] == ("s3",)


def test_s3_client_is_configured_from_the_loggers_own_variables(monkeypatch, log_lines):
    monkeypatch.setenv("LLMOXIE_LOG_ENDPOINT_URL", "http://store:9000")
    monkeypatch.setenv("LLMOXIE_LOG_REGION", "us-east-1")
    monkeypatch.setenv("LLMOXIE_LOG_ACCESS_KEY_ID", "store-access-key")
    monkeypatch.setenv("LLMOXIE_LOG_SECRET_ACCESS_KEY", "store-secret-key-0123")
    # A model provider's credentials and endpoint, in the standard variables.
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://bedrock.example")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "provider-access-key")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "provider-secret-key")
    module = load_s3(monkeypatch, FakeS3())
    ((_, kwargs),) = module.created
    assert kwargs["endpoint_url"] == "http://store:9000"
    assert kwargs["region_name"] == "us-east-1"
    assert kwargs["aws_access_key_id"] == "store-access-key"
    assert kwargs["aws_secret_access_key"] == "store-secret-key-0123"
    assert not any("store-secret-key-0123" in line for line in log_lines)


def test_s3_without_its_own_variables_leaves_everything_to_boto3(monkeypatch):
    # A pod identity on AWS: no keys, no endpoint, no region from the logger.
    module = load_s3(monkeypatch, FakeS3())
    ((_, kwargs),) = module.created
    for name in ("endpoint_url", "region_name", "aws_access_key_id"):
        assert kwargs.get(name) is None, name
    assert kwargs.get("aws_secret_access_key") is None


def test_s3_does_not_read_the_standard_endpoint_or_region_itself(monkeypatch):
    # They belong to the model providers; boto3's own chain may still apply.
    monkeypatch.setenv("AWS_ENDPOINT_URL", "https://bedrock.example")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-west-2")
    module = load_s3(monkeypatch, FakeS3())
    ((_, kwargs),) = module.created
    assert kwargs.get("endpoint_url") is None
    assert kwargs.get("region_name") is None


def test_neither_setting_names_both(monkeypatch):
    stub_litellm(monkeypatch)
    no_azure_sdk(monkeypatch)
    monkeypatch.delenv("AZURE_STORAGE_CONNECTION_STRING", raising=False)
    monkeypatch.delenv("LLMOXIE_LOG_BUCKET", raising=False)
    with pytest.raises(
        ValueError, match="AZURE_STORAGE_CONNECTION_STRING.*LLMOXIE_LOG_BUCKET"
    ):
        _load()


def test_s3_store_down_at_start_does_not_stop_litellm(monkeypatch, log_lines):
    # Review Focus: the object store is down when LiteLLM starts.
    store = FakeS3(bucket_exists=False)
    store.down = True
    module = load_s3(monkeypatch, store)  # no exception
    assert any("Could not connect" in line for line in log_lines)
    # The store comes back: the next request is written, its bucket made first.
    store.down = False
    _log_request(module)
    assert store.count("create_bucket") == 1
    assert list(store.objects) == ["logs/2026/11/18/chatcmpl-1.json"]


def test_s3_store_down_at_write_is_logged_not_raised(s3_logger, log_lines):
    s3_logger.s3.down = True
    _log_request(s3_logger)  # no exception into LiteLLM
    assert s3_logger.uploaded == {}
    assert any("Failed to write to S3" in line for line in log_lines)


def test_s3_client_gives_up_quickly_on_a_store_that_is_down(s3_logger):
    # Load runs while LiteLLM starts; botocore's defaults would retry a dead
    # endpoint for minutes before the proxy serves.
    ((_, kwargs),) = s3_logger.created
    config = kwargs["config"].kwargs
    assert config["connect_timeout"] <= 10
    assert config["retries"]["max_attempts"] <= 3


def test_s3_client_gives_up_on_a_store_that_stops_answering(s3_logger):
    # A store that accepts the connection and then hangs must not hold a
    # request's log write (or LiteLLM's start) for botocore's default minute.
    ((_, kwargs),) = s3_logger.created
    assert kwargs["config"].kwargs["read_timeout"] <= 30


@pytest.mark.parametrize(
    ("region", "endpoint", "configuration"),
    [
        ("eu-west-2", None, {"LocationConstraint": "eu-west-2"}),
        ("us-east-1", None, None),
        ("eu-west-2", "http://store:9000", None),
        (None, None, None),
    ],
)
def test_s3_creates_the_bucket_in_its_region(
    monkeypatch, region, endpoint, configuration
):
    # AWS refuses a create_bucket outside us-east-1 that names no region, and
    # one in us-east-1 that does; an S3-compatible server is given none.
    for name, value in (
        ("LLMOXIE_LOG_REGION", region),
        ("LLMOXIE_LOG_ENDPOINT_URL", endpoint),
    ):
        if value:
            monkeypatch.setenv(name, value)
    store = FakeS3(bucket_exists=False)
    load_s3(monkeypatch, store)
    ((_, kwargs),) = [call for call in store.calls if call[0] == "create_bucket"]
    expected = {"Bucket": BUCKET}
    if configuration:
        expected["CreateBucketConfiguration"] = configuration
    assert kwargs == expected


@pytest.mark.parametrize(("exists", "created"), [(False, 1), (True, 0)])
def test_s3_creates_the_bucket_only_when_missing(monkeypatch, exists, created):
    store = FakeS3(bucket_exists=exists)
    module = load_s3(monkeypatch, store)
    _log_request(module)
    _log_request(module)
    assert store.count("create_bucket") == created
    assert all(
        kw == {"Bucket": BUCKET} for name, kw in store.calls if name != "put_object"
    )


def _store_whose_bucket_another_creator_makes(monkeypatch, code):
    """The bucket is missing when a request is logged, and another creator
    makes it between this request's check and its create_bucket."""
    store = FakeS3(bucket_exists=False)
    store.down = True  # so loading makes no bucket
    module = load_s3(monkeypatch, store)
    store.down = False
    store.created_first_by = code
    return module


def test_s3_a_bucket_another_request_just_created_still_gets_the_log(monkeypatch):
    # Two requests that find the bucket missing both create it; outside
    # us-east-1, AWS answers the later one BucketAlreadyOwnedByYou.
    module = _store_whose_bucket_another_creator_makes(
        monkeypatch, "BucketAlreadyOwnedByYou"
    )
    _log_request(module)
    assert list(module.uploaded) == ["logs/2026/11/18/chatcmpl-1.json"]


def test_s3_a_bucket_someone_else_owns_is_not_written_to(monkeypatch, log_lines):
    module = _store_whose_bucket_another_creator_makes(
        monkeypatch, "BucketAlreadyExists"
    )
    _log_request(module)
    assert module.uploaded == {}
    assert module.s3.count("put_object") == 1  # only the first, refused
    assert any(
        "Failed to write to S3" in line and "BucketAlreadyExists" in line
        for line in log_lines
    )


def test_s3_put_is_json(s3_logger):
    _log_request(s3_logger)
    ((_, put),) = [call for call in s3_logger.s3.calls if call[0] == "put_object"]
    assert put["Bucket"] == BUCKET
    assert put["ContentType"] == "application/json"
    json.loads(put["Body"])
