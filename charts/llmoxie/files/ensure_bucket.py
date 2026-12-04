"""Create a consumer's bucket if it is missing, then exit 0.

An init container runs it in the consumer's own image, so nothing creates a
bucket unless a consumer that uses it does. It speaks the storage protocol,
never a cloud's management API:

  STORAGE_PROTOCOL  s3 or azureBlob
  BUCKET            the bucket (an Azure Blob container) to make
  s3                AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION,
                    and AWS_ENDPOINT_URL for a server other than AWS (boto3)
  azureBlob         AZURE_STORAGE_CONNECTION_STRING (azure-storage-blob)
  WAIT_SECONDS      how long a store that is not up yet is waited for
                    (default 300)

Only "missing" is a reason to create; any other answer, such as a 403, is
raised. Each SDK is imported only on its own path, so an image needs only the
one its protocol uses. No key or connection string is printed.
"""

from __future__ import annotations

import os
import re
import sys
import time

PROTOCOLS = ("s3", "azureBlob")
SECRET_VARIABLES = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AZURE_STORAGE_CONNECTION_STRING",
)


class NotUpYet(Exception):
    """The store did not answer, or answered that it cannot serve yet."""


def _redact(text: str) -> str:
    for name in SECRET_VARIABLES:
        value = os.environ.get(name)
        if value:
            text = text.replace(value, f"<{name}>")
    return re.sub(r"(AccountKey|SharedAccessSignature)=[^;\s]+", r"\1=<redacted>", text)


def _reason(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    return _redact(lines[0] if lines else type(exc).__name__)


def _ensure_s3(bucket: str) -> str:
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError, ConnectionError, HTTPClientError

    region = os.environ.get("AWS_DEFAULT_REGION", "")
    s3 = boto3.client(
        "s3",
        endpoint_url=os.environ.get("AWS_ENDPOINT_URL") or None,
        config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 1}),
    )

    def call(method, **kwargs):
        try:
            return method(**kwargs)
        except (ConnectionError, HTTPClientError) as exc:
            raise NotUpYet(_reason(exc)) from exc
        except ClientError as exc:
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status >= 500:
                raise NotUpYet(_reason(exc)) from exc
            raise

    try:
        call(s3.head_bucket, Bucket=bucket)
        return "exists"
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in ("404", "NoSuchBucket"):
            raise
    kwargs: dict = {"Bucket": bucket}
    # AWS refuses a LocationConstraint of us-east-1, and needs one elsewhere.
    if region and region != "us-east-1":
        kwargs["CreateBucketConfiguration"] = {"LocationConstraint": region}
    try:
        call(s3.create_bucket, **kwargs)
    except ClientError as exc:
        # A sibling replica made it first.
        if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
        return "exists"
    return "created"


def _ensure_azure_blob(bucket: str) -> str:
    from azure.core.exceptions import (
        HttpResponseError,
        ResourceExistsError,
        ServiceRequestError,
        ServiceResponseError,
    )
    from azure.storage.blob import ContainerClient

    container = ContainerClient.from_connection_string(
        os.environ["AZURE_STORAGE_CONNECTION_STRING"],
        bucket,
        connection_timeout=5,
        read_timeout=10,
        retry_total=0,
    )
    try:
        container.create_container()
    except ResourceExistsError:
        return "exists"
    except (ServiceRequestError, ServiceResponseError) as exc:
        raise NotUpYet(_reason(exc)) from exc
    except HttpResponseError as exc:
        if (exc.status_code or 0) >= 500:
            raise NotUpYet(_reason(exc)) from exc
        raise
    return "created"


def main() -> int:
    protocol = os.environ.get("STORAGE_PROTOCOL", "")
    bucket = os.environ.get("BUCKET", "")
    if protocol not in PROTOCOLS:
        print(
            f"STORAGE_PROTOCOL must be one of {', '.join(PROTOCOLS)}, not {protocol!r}",
            file=sys.stderr,
        )
        return 2
    if not bucket:
        print("BUCKET must name the bucket to make", file=sys.stderr)
        return 2
    ensure = _ensure_s3 if protocol == "s3" else _ensure_azure_blob
    target = f"{protocol} bucket {bucket}"
    deadline = time.monotonic() + int(os.environ.get("WAIT_SECONDS", "300"))
    while True:
        try:
            outcome = ensure(bucket)
        except NotUpYet as exc:
            if time.monotonic() >= deadline:
                print(
                    f"gave up waiting for the store of {target}: {exc}", file=sys.stderr
                )
                return 1
            print(f"waiting for the store of {target}: {exc}", flush=True)
            time.sleep(3)
        else:
            print(f"{target} {outcome}")
            return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - print it without a key, then fail
        print(
            f"could not make the bucket: {type(exc).__name__}: {_reason(exc)}",
            file=sys.stderr,
        )
        sys.exit(1)
