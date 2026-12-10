"""Private object storage; S3/R2 compatible, with a local development adapter."""

import os
import re
from pathlib import Path
from typing import Protocol

from app.auth.security import AuthError, Settings


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes, content_type: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
MAX_DOCUMENT_STORED_BYTES = 28 * 1024 * 1024


def object_limit(key: str):
    return (
        MAX_DOCUMENT_STORED_BYTES
        if key.startswith(("reimbursement-documents/", "signature-documents/", "bank-evidence/"))
        else 256 * 1024
    )


def checked_key(key: str):
    if not re.fullmatch(
        r"(?:project-icons/[a-f0-9]{32}\.(png|svg)|"
        r"(?:reimbursement-documents|signature-documents|bank-evidence)/[a-f0-9]{32}\.bin)",
        key,
    ):
        raise ValueError("Invalid object key")
    return key


class UnconfiguredStore:
    def put(self, key, data, content_type):
        raise AuthError("storage_unavailable", 503)

    def get(self, key):
        raise AuthError("storage_unavailable", 503)

    def delete(self, key):
        pass


class FileObjectStore:
    def __init__(self, root: Path):
        self.root = root

    def put(self, key, data, content_type):
        path = self.root / checked_key(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open("xb") as stream:
            stream.write(data)
        path.chmod(0o600)

    def get(self, key):
        try:
            with (self.root / checked_key(key)).open("rb") as stream:
                return stream.read(object_limit(key) + 1)
        except FileNotFoundError as error:
            raise AuthError(
                "attachment_not_found"
                if key.startswith(
                    ("reimbursement-documents/", "signature-documents/", "bank-evidence/")
                )
                else "icon_not_found",
                404,
            ) from error

    def delete(self, key):
        (self.root / checked_key(key)).unlink(missing_ok=True)


class S3ObjectStore:
    def __init__(self, bucket: str, client):
        self.bucket, self.client = bucket, client

    def put(self, key, data, content_type):
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=checked_key(key), Body=data, ContentType=content_type
            )
        except Exception as error:
            raise AuthError("storage_unavailable", 503) from error

    def get(self, key):
        try:
            result = self.client.get_object(Bucket=self.bucket, Key=checked_key(key))
            with result["Body"] as body:
                return body.read(object_limit(key) + 1)
        except Exception as error:
            raise AuthError("storage_unavailable", 503) from error

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=checked_key(key))


def object_store(settings: Settings) -> ObjectStore:
    if os.environ.get("S3_BUCKET"):
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "s3",
            endpoint_url=os.environ.get("S3_ENDPOINT_URL"),
            region_name=os.environ.get("S3_REGION")
            or ("auto" if os.environ.get("S3_ENDPOINT_URL") else None),
            config=Config(connect_timeout=5, read_timeout=10, retries={"max_attempts": 2}),
        )
        return S3ObjectStore(os.environ["S3_BUCKET"], client)
    if not settings.secure_cookies:
        return FileObjectStore(
            Path(
                os.environ.get("ASSET_STORAGE_ROOT")
                or os.environ.get("ICON_STORAGE_ROOT", ".local/assets")
            )
        )
    return UnconfiguredStore()
