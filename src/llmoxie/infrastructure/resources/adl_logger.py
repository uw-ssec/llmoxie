"""Custom LiteLLM callback that writes request/response JSON to Azure Blob or S3.

S3, when LLMOXIE_LOG_BUCKET is set:
  LLMOXIE_LOG_BUCKET               - Bucket name
  LLMOXIE_LOG_ENDPOINT_URL         - An S3-compatible server's URL
  LLMOXIE_LOG_REGION               - The bucket's region
  LLMOXIE_LOG_ACCESS_KEY_ID        - Access key id
  LLMOXIE_LOG_SECRET_ACCESS_KEY    - Secret access key
  Each one left unset is boto3's own to resolve (a pod identity, for the
  keys). The logger never reads the standard AWS_* variables itself: in the
  LiteLLM process they belong to the model providers, such as Bedrock.
Azure Blob (Azure Data Lake Storage Gen2) otherwise:
  AZURE_STORAGE_CONNECTION_STRING  - Full connection string (required)
  ADLS_CONTAINER                   - Blob container name (default: litellm-logs)

Log path layout: <container or bucket>/logs/<yyyy>/<mm>/<dd>/<request_id>.json

Both stores get the same bytes under the same key. Each SDK is imported only
on the path that uses it, so an image with only one of them still loads this.

One file per request, written atomically via BlobClient.upload_blob() or
put_object().
The filename is the standard_logging_object["id"] (e.g. "chatcmpl-abc123"),
guaranteeing uniqueness without any coordination across workers or replicas.

Credentials are removed from each record before it is written: LiteLLM's
callback kwargs carry the provider key it called the model with (which, with
the console, an organization enters itself) and the caller's key in the
request headers. Prompts and LiteLLM's hashed key ids are kept.
"""

import asyncio
import json
import logging
import os
import sys
from datetime import datetime
from typing import Any

import litellm
from litellm.integrations.custom_logger import CustomLogger

# Configure logger with a StreamHandler so output appears in `docker compose logs`
_handler = logging.StreamHandler(sys.stderr)
_handler.setFormatter(logging.Formatter("[AdlLogger] %(levelname)s - %(message)s"))
logger = logging.getLogger(__name__)
logger.addHandler(_handler)
logger.setLevel(logging.INFO)
logger.propagate = False  # Don't propagate to root logger


# Field names that hold a credential in LiteLLM's callback kwargs.
_SECRET_NAMES = {
    "api_key",
    "authorization",
    "api-key",
    "x-api-key",
    "password",
    "client_secret",
    "vertex_credentials",
    "aws_access_key_id",
    "aws_secret_access_key",
    "master_key",
}
# LiteLLM's own hashed key ids, kept so records can be grouped by key.
_HASHED_ALREADY = ("user_api_key",)


def _is_secret(name: str) -> bool:
    name = name.lower()
    if name.startswith(_HASHED_ALREADY):
        return False
    return name in _SECRET_NAMES or name.endswith(
        ("api_key", "_secret", "_token", "_credentials")
    )


def _redact(value: Any, found: set[str]) -> Any:
    """Copy `value` with credential fields blanked, collecting their values in `found`."""
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            if isinstance(key, str) and _is_secret(key) and item:
                if isinstance(item, str) and len(item) >= 8:
                    found.add(item)
                clean[key] = "[redacted]"
            else:
                clean[key] = _redact(item, found)
        return clean
    if isinstance(value, (list, tuple)):
        return [_redact(item, found) for item in value]
    return value


def _serialize(record: dict) -> bytes:
    """JSON for one record, with no credential in it."""
    found: set[str] = set()
    text = json.dumps(_redact(record, found), default=str)
    # Also where a credential was copied into another field or an object's repr.
    for secret in found:
        text = text.replace(secret, "[redacted]")
    return text.encode("utf-8")


class AdlLogger(CustomLogger):
    """
    CustomLogger implementation that writes logs to Azure Data Lake Storage Gen2.
    """

    def __init__(self) -> None:
        self._bucket = os.environ.get("LLMOXIE_LOG_BUCKET")
        if self._bucket:
            self._target = "S3"
            self._init_s3()
            return

        self._target = "ADLS"
        self._container = os.environ.get("ADLS_CONTAINER", "litellm-logs")
        self._connection_string = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")

        if not self._connection_string:
            raise ValueError(
                "AZURE_STORAGE_CONNECTION_STRING (Azure Blob) or LLMOXIE_LOG_BUCKET (S3)"
                " must be set for AdlLogger to write request logs"
            )
        # Local dev: Azurite with connection string
        logger.info("AdlLogger initialized with AZURE_STORAGE_CONNECTION_STRING")
        # Create container synchronously on startup (not in async context)
        self._ensure_container_sync(self._connection_string)

    def _ensure_container_sync(self, connection_string: str) -> None:
        """Create container if it doesn't exist (sync, called during __init__)."""
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import ContainerClient

        try:
            container_client = ContainerClient.from_connection_string(
                connection_string, self._container
            )
            container_client.create_container()
            logger.info("Container '%s' created", self._container)
        except ResourceExistsError:
            pass  # Already exists — fine
        except Exception as e:
            logger.error("Could not create container '%s': %s", self._container, e)

    def _record_path(self, request_id: str, start_time: datetime) -> str:
        return (
            f"logs/{start_time.year}/{start_time.month:02d}"
            f"/{start_time.day:02d}/{request_id}.json"
        )

    async def _get_blob_client(self, blob_name: str):
        """Get a BlobClient for the given blob name using the configured auth method."""
        from azure.storage.blob.aio import BlobClient

        return BlobClient.from_connection_string(
            self._connection_string,
            container_name=self._container,
            blob_name=blob_name,
        )

    def _init_s3(self) -> None:
        import boto3
        from botocore.config import Config

        # Loaded while LiteLLM starts: give up on a dead endpoint in seconds,
        # not after botocore's default minutes of retries.
        self._endpoint = os.environ.get("LLMOXIE_LOG_ENDPOINT_URL") or None
        self._s3 = boto3.client(
            "s3",
            endpoint_url=self._endpoint,
            region_name=os.environ.get("LLMOXIE_LOG_REGION") or None,
            aws_access_key_id=os.environ.get("LLMOXIE_LOG_ACCESS_KEY_ID") or None,
            aws_secret_access_key=(
                os.environ.get("LLMOXIE_LOG_SECRET_ACCESS_KEY") or None
            ),
            config=Config(
                connect_timeout=5,
                read_timeout=10,
                retries={"max_attempts": 3, "mode": "standard"},
            ),
        )
        logger.info("AdlLogger initialized with S3 bucket '%s'", self._bucket)
        try:
            self._ensure_bucket()
        except Exception as e:
            # The store may still be starting; _put_s3 makes the bucket later.
            logger.error("Could not check bucket '%s': %s", self._bucket, e)

    def _ensure_bucket(self) -> None:
        """Create the bucket only when it is missing (sync)."""
        from botocore.exceptions import ClientError

        try:
            self._s3.head_bucket(Bucket=self._bucket)
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
                raise
            kwargs: dict = {"Bucket": self._bucket}
            # AWS refuses a LocationConstraint of us-east-1, and needs one
            # elsewhere; an S3-compatible server is given none. The region is
            # the one the client talks to.
            region = self._s3.meta.region_name or ""
            if region and region != "us-east-1" and not self._endpoint:
                kwargs["CreateBucketConfiguration"] = {"LocationConstraint": region}
            try:
                self._s3.create_bucket(**kwargs)
            except ClientError as e:
                # Another request created it first; someone else's still raises.
                if e.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                    raise
                return
            logger.info("Bucket '%s' created", self._bucket)

    def _put_s3(self, key: str, body: bytes) -> None:
        """Write one object (sync: run it off the event loop)."""
        from botocore.exceptions import ClientError

        def put() -> None:
            self._s3.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=body,
                ContentType="application/json",
            )

        try:
            put()
        except ClientError as e:
            if e.response["Error"]["Code"] != "NoSuchBucket":
                raise
            self._ensure_bucket()
            put()

    async def async_log_success_event(
        self,
        kwargs: dict,
        response_obj: Any,
        start_time: datetime,
        end_time: datetime,
    ) -> None:
        try:
            slo = kwargs.get("standard_logging_object") or {}
            request_id = (
                slo.get("id") or f"{os.getpid()}_{start_time.strftime('%H%M%S%f')}"
            )
            logger.info("Logging request_id '%s' to %s", request_id, self._target)
            record = {
                "timestamp_start": start_time.isoformat(),
                "timestamp_end": end_time.isoformat(),
                "kwargs": kwargs,
                "response": (
                    response_obj.model_dump()
                    if hasattr(response_obj, "model_dump")
                    else None
                ),
                "cost": litellm.completion_cost(completion_response=response_obj),
            }
            blob_data = _serialize(record)

            if self._bucket:
                # boto3 is synchronous; keep the upload off the event loop.
                await asyncio.to_thread(
                    self._put_s3, self._record_path(request_id, start_time), blob_data
                )
                return
            async with await self._get_blob_client(
                self._record_path(request_id, start_time)
            ) as blob_client:
                await blob_client.upload_blob(blob_data, overwrite=True)
        except Exception as exc:
            logger.error("Failed to write to %s: %s", self._target, exc)


proxy_handler_instance = AdlLogger()
