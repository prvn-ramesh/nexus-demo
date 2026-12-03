import time
from typing import Any

from core.interfaces.fraud.i_fraud_state_store import IFraudStateStore


class InMemoryFraudStateStore(IFraudStateStore):
    """In-process TTL state store for fraud cooldown deduplication."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], float] = {}

    def _prune(self, key: tuple[str, str]) -> None:
        expires_at = self._entries.get(key)
        if expires_at is not None and time.monotonic() >= expires_at:
            self._entries.pop(key, None)

    async def is_in_cooldown(self, account_number: str, reason_key: str) -> bool:
        key = (account_number, reason_key)
        self._prune(key)
        return key in self._entries

    async def mark_triggered(
        self,
        account_number: str,
        reason_key: str,
        *,
        ttl_seconds: int = 600,
    ) -> None:
        if ttl_seconds <= 0:
            return
        self._entries[(account_number, reason_key)] = time.monotonic() + ttl_seconds


class RedisFraudStateStore(IFraudStateStore):
    """Redis-backed TTL state store for distributed fraud cooldown deduplication."""

    def __init__(self, redis_client: Any, *, key_prefix: str = "nexus:fraud:cooldown:") -> None:
        self._redis = redis_client
        self._prefix = key_prefix

    def _key(self, account_number: str, reason_key: str) -> str:
        return f"{self._prefix}{account_number}:{reason_key}"

    async def is_in_cooldown(self, account_number: str, reason_key: str) -> bool:
        return bool(await self._redis.exists(self._key(account_number, reason_key)))

    async def mark_triggered(
        self,
        account_number: str,
        reason_key: str,
        *,
        ttl_seconds: int = 600,
    ) -> None:
        if ttl_seconds <= 0:
            return
        await self._redis.set(self._key(account_number, reason_key), "1", ex=ttl_seconds)
