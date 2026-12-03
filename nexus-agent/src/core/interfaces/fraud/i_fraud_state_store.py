from abc import ABC, abstractmethod


class IFraudStateStore(ABC):
    """Port for tracking fraud trigger deduplication cooldown windows."""

    @abstractmethod
    async def is_in_cooldown(self, account_number: str, reason_key: str) -> bool:
        """Return True if an identical trigger for this account is inside cooldown."""

    @abstractmethod
    async def mark_triggered(
        self,
        account_number: str,
        reason_key: str,
        *,
        ttl_seconds: int = 600,
    ) -> None:
        """Record a trigger so duplicate alerts within ttl_seconds are deduplicated."""
