from abc import ABC, abstractmethod
from typing import Any


class IMailboxPort(ABC):
    """Port for sending emails via SMTP and inspecting mailbox messages."""

    @abstractmethod
    async def send_email(
        self,
        *,
        to_addr: str,
        subject: str,
        body_text: str,
        from_addr: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        """Send a plain-text email and return its Message-ID."""

    @abstractmethod
    async def list_messages(
        self,
        *,
        query: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List mailbox messages, optionally filtered by a search query."""

    @abstractmethod
    async def get_message(self, message_id: str) -> dict[str, Any]:
        """Fetch full message details by Mailpit message ID."""
