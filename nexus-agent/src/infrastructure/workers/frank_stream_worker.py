import json
import logging
from dataclasses import dataclass
from typing import Any

from core.entities.fraud import AnomalyTriggerEvent, FraudDecision, FraudEventInput
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from domain.services.fraud_scorer import FraudScoringEngine

logger = logging.getLogger(__name__)

STREAM_TX_EVENTS = "bank.tx.events"
STREAM_OTP_EVENTS = "bank.otp.events"
STREAM_MAIL_INBOUND = "bank.mail.inbound"
FRANK_CONSUMER_GROUP = "cg-frank-worker"


@dataclass(frozen=True, slots=True)
class StreamProcessingResult:
    """Outcome of processing a single Redis Stream event."""

    stream: str
    event_id: str
    decision: FraudDecision | None = None
    llm_invoked: bool = False
    agent_summary: str | None = None
    skipped_reason: str | None = None


def _unwrap_envelope(raw: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Extract inner payload dict and correlation_id from DomainEvent envelopes or flat dicts."""
    corr = str(raw.get("correlation_id") or "")
    payload = raw.get("payload")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            payload = None
    if isinstance(payload, dict) and "account_number" not in raw and "mailbox" not in raw:
        merged = dict(payload)
        if corr and "correlation_id" not in merged:
            merged["correlation_id"] = corr
        if "event_id" not in merged and "event_id" in raw:
            merged["event_id"] = raw["event_id"]
        return merged, corr
    return raw, corr


class FrankStreamProcessor:
    """Stream worker evaluating fraud telemetry and FRAUD_BSF notices before invoking Frank."""

    def __init__(
        self,
        *,
        scorer: FraudScoringEngine,
        frank_agent: IFrankAgent,
        actor: str = "frank-worker",
    ) -> None:
        self._scorer = scorer
        self._frank_agent = frank_agent
        self._actor = actor

    async def process_fraud_event(
        self,
        raw_event: FraudEventInput | dict[str, Any],
        *,
        stream: str = STREAM_TX_EVENTS,
        correlation_id: str = "",
    ) -> StreamProcessingResult:
        """Score FraudEventInput deterministically; invoke Frank only on CRITICAL_TRIGGER."""
        if isinstance(raw_event, FraudEventInput):
            event = raw_event
            corr = correlation_id or event.event_id
        else:
            unwrapped, envelope_corr = _unwrap_envelope(raw_event)
            corr = correlation_id or envelope_corr or str(unwrapped.get("event_id") or "")
            normalized = dict(unwrapped)
            if "event_id" not in normalized:
                normalized["event_id"] = str(
                    normalized.get("tx_ref")
                    or normalized.get("otp_id")
                    or corr
                    or "stream-event"
                )
            if "account_number" not in normalized and "client_code" in normalized:
                normalized["account_number"] = str(normalized["client_code"])
            event = FraudEventInput.model_validate(normalized)

        decision = await self._scorer.evaluate(event)
        if decision.suppressed_by_cooldown:
            return StreamProcessingResult(
                stream=stream,
                event_id=decision.event_id,
                decision=decision,
                llm_invoked=False,
                skipped_reason="suppressed_by_cooldown",
            )
        if decision.decision != "CRITICAL_TRIGGER":
            return StreamProcessingResult(
                stream=stream,
                event_id=decision.event_id,
                decision=decision,
                llm_invoked=False,
                skipped_reason=decision.decision,
            )

        trigger = AnomalyTriggerEvent(
            event_id=decision.event_id,
            account_number=decision.account_number,
            score=decision.score,
            decision=decision.decision,
            reason_codes=decision.reason_codes,
            detector_scores=decision.detector_scores,
            source=stream,
            timestamp=event.timestamp,
            session_observations=event.session_observations(),
        )
        summary = await self._frank_agent.investigate_trigger(
            trigger,
            actor=self._actor,
            correlation_id=corr or decision.event_id,
        )
        return StreamProcessingResult(
            stream=stream,
            event_id=decision.event_id,
            decision=decision,
            llm_invoked=True,
            agent_summary=summary,
        )

    async def process_mail_event(
        self,
        raw_notice: dict[str, Any],
        *,
        stream: str = STREAM_MAIL_INBOUND,
        correlation_id: str = "",
    ) -> StreamProcessingResult:
        """Dispatch FRAUD_BSF inbound mail notices to Frank's 4-hour AFASA workflow."""
        notice, envelope_corr = _unwrap_envelope(raw_notice)
        mailbox = str(notice.get("mailbox") or "").strip().upper()
        event_id = str(
            notice.get("message_id")
            or notice.get("email_id")
            or correlation_id
            or envelope_corr
            or "mail-event"
        )
        if mailbox != "FRAUD_BSF":
            return StreamProcessingResult(
                stream=stream,
                event_id=event_id,
                llm_invoked=False,
                skipped_reason=f"ignored_mailbox:{mailbox or 'UNKNOWN'}",
            )

        summary = await self._frank_agent.handle_bsf_notice(
            notice,
            actor=self._actor,
            correlation_id=correlation_id or envelope_corr or event_id,
        )
        return StreamProcessingResult(
            stream=stream,
            event_id=event_id,
            llm_invoked=True,
            agent_summary=summary,
        )

    async def process_message(
        self,
        stream: str,
        payload: dict[str, Any],
        *,
        correlation_id: str = "",
    ) -> StreamProcessingResult:
        """Route a stream message by stream name."""
        if stream == STREAM_MAIL_INBOUND:
            return await self.process_mail_event(
                payload, stream=stream, correlation_id=correlation_id
            )
        return await self.process_fraud_event(
            payload, stream=stream, correlation_id=correlation_id
        )

    async def consume_once(
        self,
        redis_client: Any,
        *,
        streams: tuple[str, ...] = (STREAM_TX_EVENTS, STREAM_OTP_EVENTS, STREAM_MAIL_INBOUND),
        group: str = FRANK_CONSUMER_GROUP,
        consumer: str = "frank-worker-1",
        count: int = 20,
        block_ms: int = 50,
    ) -> list[StreamProcessingResult]:
        """Read one batch from Redis Streams via XREADGROUP, process, and XACK."""
        for stream_name in streams:
            try:
                await redis_client.xgroup_create(stream_name, group, id="0", mkstream=True)
            except Exception as exc:
                if "BUSYGROUP" not in str(exc):
                    raise

        entries = await redis_client.xreadgroup(
            groupname=group,
            consumername=consumer,
            streams=dict.fromkeys(streams, ">"),
            count=count,
            block=block_ms,
        )
        results: list[StreamProcessingResult] = []
        for stream_name, messages in entries or []:
            s_name = stream_name.decode() if isinstance(stream_name, bytes) else str(stream_name)
            for msg_id, fields in messages:
                decoded = {
                    (k.decode() if isinstance(k, bytes) else str(k)): (
                        v.decode() if isinstance(v, bytes) else v
                    )
                    for k, v in fields.items()
                }
                raw_json = decoded.get("data") or decoded.get("event")
                if isinstance(raw_json, str):
                    try:
                        decoded = json.loads(raw_json)
                    except json.JSONDecodeError:
                        logger.warning("Malformed JSON in stream %s msg %s", s_name, msg_id)
                result = await self.process_message(s_name, decoded)
                await redis_client.xack(s_name, group, msg_id)
                results.append(result)
        return results
