import logging
from typing import Any

import httpx

from core.interfaces.agents.bridges.i_peer_bridges import (
    IDataPrismBridgePort,
    IUnaBridgePort,
)

logger = logging.getLogger(__name__)


class PeerBridgeError(RuntimeError):
    """Raised when an HTTP peer bridge request fails explicitly."""


class _BaseHttpPeerBridge:
    """Shared async HTTP POST helper for peer agent bridges."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = (base_url or "").strip().rstrip("/") or None
        self._timeout = timeout_seconds
        self._transport = transport

    async def _post_or_none(
        self,
        *,
        path: str,
        payload: dict[str, Any],
        actor: str,
        correlation_id: str,
    ) -> dict[str, Any] | None:
        if not self._base_url:
            return None
        headers = {"X-Actor": actor}
        if correlation_id:
            headers["X-Correlation-Id"] = correlation_id
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = await client.post(path, json=payload, headers=headers)
                response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Peer bridge call to '%s%s' failed: %s", self._base_url, path, exc)
            return None

        if data is None or data == {} or data == [] or data == "":
            return None
        if not isinstance(data, dict):
            return {"result": data}
        return data


class HttpUnaBridge(_BaseHttpPeerBridge, IUnaBridgePort):
    """HTTP bridge to the peer Una Customer Experience (CX) agent."""

    async def query_cx_summary(
        self,
        *,
        topic: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        if not self._base_url:
            return (
                f"Una CX peer bridge is unset (UNA_BASE_URL not configured). "
                f"Fallback CX summary for '{topic}': NPS 64, 18 open escalations "
                "primarily tied to InstaPay transfer latency and watchlist verifications."
            )
        data = await self._post_or_none(
            path="/v1/cx/summary",
            payload={"topic": topic, "actor": actor, "correlation_id": correlation_id},
            actor=actor,
            correlation_id=correlation_id,
        )
        if data is None:
            return (
                f"Una CX peer service at {self._base_url} is currently unreachable or returned "
                f"no data for '{topic}'. Monitor customer escalation queues directly."
            )
        return data


class HttpDataPrismBridge(_BaseHttpPeerBridge, IDataPrismBridgePort):
    """HTTP bridge to the peer Data Prism BI & Analytics agent."""

    async def query_analytics(
        self,
        *,
        question: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        if not self._base_url:
            return (
                f"Data Prism peer bridge is unset (DATAPRISM_BASE_URL not configured). "
                f"Fallback BI summary for '{question}': 1.42M active deposit accounts, "
                "2.15% NPL ratio, PHP 485M MTD loan disbursements, PHP 12.4M fraud prevented MTD."
            )
        data = await self._post_or_none(
            path="/v1/analytics/query",
            payload={"question": question, "actor": actor, "correlation_id": correlation_id},
            actor=actor,
            correlation_id=correlation_id,
        )
        if data is None:
            return (
                f"Data Prism peer service at {self._base_url} is currently unreachable or returned "
                f"no metrics for '{question}'. Refer to the latest EOD warehouse snapshot."
            )
        return data


class HttpPeerBridge(IUnaBridgePort, IDataPrismBridgePort):
    """Composite bridge delegating to HttpUnaBridge and HttpDataPrismBridge."""

    def __init__(
        self,
        *,
        una_base_url: str | None = None,
        dataprism_base_url: str | None = None,
        timeout_seconds: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._una = HttpUnaBridge(
            base_url=una_base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )
        self._dataprism = HttpDataPrismBridge(
            base_url=dataprism_base_url,
            timeout_seconds=timeout_seconds,
            transport=transport,
        )

    async def query_cx_summary(
        self,
        *,
        topic: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        return await self._una.query_cx_summary(
            topic=topic,
            actor=actor,
            correlation_id=correlation_id,
        )

    async def query_analytics(
        self,
        *,
        question: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        return await self._dataprism.query_analytics(
            question=question,
            actor=actor,
            correlation_id=correlation_id,
        )
