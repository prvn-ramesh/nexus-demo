import asyncio
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid
from typing import Any

import httpx

from core.config import Settings, get_settings
from core.interfaces.mail.i_mailbox_port import IMailboxPort


class MailpitClient(IMailboxPort):
    """SMTP sender and Mailpit HTTP API v1 reader implementing IMailboxPort."""

    def __init__(self, settings: Settings | None = None, timeout: float = 10.0) -> None:
        self._settings = settings or get_settings()
        self._timeout = timeout

    @property
    def _base_url(self) -> str:
        return self._settings.mailpit_api_url.rstrip("/")

    def _send_smtp_sync(self, msg: EmailMessage) -> None:
        with smtplib.SMTP(
            self._settings.smtp_host,
            self._settings.smtp_port,
            timeout=self._timeout,
        ) as smtp:
            smtp.send_message(msg)

    async def send_email(
        self,
        *,
        to_addr: str,
        subject: str,
        body_text: str,
        from_addr: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> str:
        recipient = to_addr.strip()
        clean_subject = subject.strip()
        if not recipient:
            raise ValueError("Recipient address must not be empty.")
        if not clean_subject:
            raise ValueError("Email subject must not be empty.")

        msg = EmailMessage()
        msg_id = make_msgid(domain="unobank-demo.ph")
        msg["Message-ID"] = msg_id
        msg["From"] = (from_addr or "mock-bank@unobank-demo.ph").strip()
        msg["To"] = recipient
        msg["Subject"] = clean_subject
        for name, value in (headers or {}).items():
            msg[name] = value
        msg.set_content(body_text)

        await asyncio.to_thread(self._send_smtp_sync, msg)
        return msg_id

    async def list_messages(
        self,
        *,
        query: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        path = "/api/v1/search" if query else "/api/v1/messages"
        params: dict[str, Any] = {"limit": limit}
        if query:
            params["query"] = query

        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            resp = await client.get(path, params=params)
            resp.raise_for_status()
            payload = resp.json()
        return list(payload.get("messages") or [])

    async def get_message(self, message_id: str) -> dict[str, Any]:
        clean_id = message_id.strip()
        if not clean_id:
            raise ValueError("message_id must not be empty.")

        async with httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout) as client:
            resp = await client.get(f"/api/v1/message/{clean_id}")
            resp.raise_for_status()
            return dict(resp.json())
