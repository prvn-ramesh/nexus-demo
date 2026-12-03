import re
from uuid import UUID

from livekit.api import AccessToken, VideoGrants

from core.entities.nexus import VoiceTurnResult
from core.interfaces.agents.nexus_orchestrator.i_nexus_orchestrator import INexusOrchestrator

_MARKDOWN_NOISE_RE = re.compile(r"[`*_#>]+")


def _to_spoken_summary(text: str, *, max_chars: int = 420) -> str:
    cleaned = _MARKDOWN_NOISE_RE.sub("", text)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) <= max_chars:
        return cleaned
    clipped = cleaned[:max_chars]
    last_period = clipped.rfind(". ")
    if last_period >= max_chars // 2:
        return clipped[: last_period + 1]
    return clipped.rstrip(" ,;:") + "..."


class LiveKitVoiceBridge:
    """LiveKit room token issuer and voice transcript gateway to NexusOrchestrator."""

    def __init__(
        self,
        *,
        orchestrator: INexusOrchestrator,
        livekit_url: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._livekit_url = (livekit_url or "").strip() or None
        self._api_key = (api_key or "").strip()
        self._api_secret = (api_secret or "").strip()

    @property
    def livekit_url(self) -> str | None:
        return self._livekit_url

    def mint_room_token(self, identity: str, room_name: str) -> str:
        """Mint a LiveKit participant JWT; fails closed if credentials or inputs are blank."""
        if not self._api_key or not self._api_secret:
            raise ValueError("LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be configured.")
        clean_identity = identity.strip()
        clean_room = room_name.strip()
        if not clean_identity:
            raise ValueError("Participant identity must be non-empty.")
        if not clean_room:
            raise ValueError("Room name must be non-empty.")

        token = (
            AccessToken(self._api_key, self._api_secret)
            .with_identity(clean_identity)
            .with_grants(VideoGrants(room_join=True, room=clean_room))
        )
        return token.to_jwt()

    async def handle_voice_transcript(
        self,
        *,
        actor: str,
        roles: list[str] | None,
        transcript: str,
        thread_id: UUID | str | None = None,
        correlation_id: str = "",
    ) -> VoiceTurnResult:
        """Route a transcribed voice turn through NexusOrchestrator with channel='voice'."""
        result = await self._orchestrator.respond(
            actor,
            user_prompt=transcript,
            caller_roles=roles,
            channel="voice",
            thread_id=thread_id,
            correlation_id=correlation_id,
        )
        return VoiceTurnResult(
            spoken_summary=_to_spoken_summary(result.answer),
            full_answer=result.answer,
            agents_invoked=result.agents_invoked,
            evidence_cards=result.evidence_cards,
            thread_id=result.thread_id,
        )
