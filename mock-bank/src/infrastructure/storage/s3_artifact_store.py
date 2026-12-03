import asyncio
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from core.config import Settings, get_settings
from core.interfaces.storage.i_artifact_store import IArtifactStore

_NOT_FOUND_CODES = {"404", "NoSuchBucket", "NoSuchKey", "NotFound"}


def _error_code(exc: ClientError) -> str:
    err = exc.response.get("Error", {})
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return str(err.get("Code") or status or "")


class S3ArtifactStore(IArtifactStore):
    """Boto3 S3 / MinIO implementation of IArtifactStore."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client or boto3.client(
            "s3",
            endpoint_url=self._settings.s3_endpoint_url,
            aws_access_key_id=self._settings.s3_access_key,
            aws_secret_access_key=self._settings.s3_secret_key,
            region_name=self._settings.s3_region,
            config=Config(signature_version="s3v4"),
        )

    def _bucket(self, bucket: str | None) -> str:
        target = (bucket or self._settings.s3_bucket).strip()
        if not target:
            raise ValueError("S3 bucket name must not be empty.")
        return target

    @staticmethod
    def _clean_key(key: str) -> str:
        cleaned = key.lstrip("/").strip()
        if not cleaned:
            raise ValueError("S3 object key must not be empty.")
        return cleaned

    def _ensure_bucket_sync(self, target_bucket: str) -> None:
        try:
            self._client.head_bucket(Bucket=target_bucket)
        except ClientError as exc:
            if _error_code(exc) not in _NOT_FOUND_CODES:
                raise
            try:
                self._client.create_bucket(Bucket=target_bucket)
            except ClientError as create_exc:
                already_exists = {"BucketAlreadyOwnedByYou", "BucketAlreadyExists"}
                if _error_code(create_exc) not in already_exists:
                    raise

    async def ensure_bucket(self, bucket: str | None = None) -> None:
        target = self._bucket(bucket)
        await asyncio.to_thread(self._ensure_bucket_sync, target)

    async def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        bucket: str | None = None,
    ) -> str:
        target = self._bucket(bucket)
        clean_key = self._clean_key(key)
        await asyncio.to_thread(
            self._client.put_object,
            Bucket=target,
            Key=clean_key,
            Body=data,
            ContentType=content_type,
        )
        return clean_key

    async def get_bytes(self, key: str, bucket: str | None = None) -> bytes:
        target = self._bucket(bucket)
        clean_key = self._clean_key(key)

        def _read() -> bytes:
            resp = self._client.get_object(Bucket=target, Key=clean_key)
            return bytes(resp["Body"].read())

        return await asyncio.to_thread(_read)

    async def object_exists(self, key: str, bucket: str | None = None) -> bool:
        target = self._bucket(bucket)
        clean_key = self._clean_key(key)

        def _head() -> bool:
            try:
                self._client.head_object(Bucket=target, Key=clean_key)
                return True
            except ClientError as exc:
                if _error_code(exc) in _NOT_FOUND_CODES:
                    return False
                raise

        return await asyncio.to_thread(_head)
