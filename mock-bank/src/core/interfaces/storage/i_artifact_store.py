from abc import ABC, abstractmethod


class IArtifactStore(ABC):
    """Port for binary artifact / PDF object storage (S3 / MinIO)."""

    @abstractmethod
    async def ensure_bucket(self, bucket: str | None = None) -> None:
        """Create the target bucket if it does not already exist."""

    @abstractmethod
    async def put_bytes(
        self,
        key: str,
        data: bytes,
        content_type: str = "application/octet-stream",
        bucket: str | None = None,
    ) -> str:
        """Upload raw bytes under `key` and return the stored object key."""

    @abstractmethod
    async def get_bytes(self, key: str, bucket: str | None = None) -> bytes:
        """Retrieve raw bytes stored under `key`."""

    @abstractmethod
    async def object_exists(self, key: str, bucket: str | None = None) -> bool:
        """Return True if an object exists at `key`."""
