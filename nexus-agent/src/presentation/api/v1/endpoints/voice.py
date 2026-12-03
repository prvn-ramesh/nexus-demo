from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import AliasChoices, BaseModel, Field

from container.dependencies import get_livekit_voice_bridge
from core.entities.auth import AuthenticatedIdentity
from core.entities.nexus import VoiceTurnResult
from infrastructure.voice.livekit_bridge import LiveKitVoiceBridge
from presentation.api.v1.deps import require_roles
from presentation.api.v1.endpoints.nexus import NEXUS_ASK_ALLOWED_ROLES

router = APIRouter(prefix="/voice", tags=["voice"])


class VoiceTokenRequest(BaseModel):
    """Request to mint a LiveKit voice room JWT for an authenticated caller."""

    room_name: str = Field(default="nexus-cxo-room", min_length=1, max_length=128)
    identity: str | None = None


class VoiceTokenResponse(BaseModel):
    """Signed LiveKit room access token response."""

    token: str
    room_name: str
    identity: str
    livekit_url: str | None = None


class VoiceTurnRequest(BaseModel):
    """Transcribed voice turn submitted to Nexus voice gateway."""

    transcript: str = Field(
        min_length=1,
        validation_alias=AliasChoices("transcript", "text", "prompt"),
    )
    thread_id: UUID | str | None = None
    correlation_id: str = ""


@router.post("/token", response_model=VoiceTokenResponse)
async def mint_voice_token(
    body: VoiceTokenRequest,
    caller: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                NEXUS_ASK_ALLOWED_ROLES,
                detail="Insufficient role to mint LiveKit voice tokens.",
            )
        ),
    ],
    voice_bridge: Annotated[LiveKitVoiceBridge, Depends(get_livekit_voice_bridge)],
) -> VoiceTokenResponse:
    """Mint a LiveKit room JWT (fails closed when LiveKit credentials are unconfigured)."""
    participant_identity = (body.identity or caller.user_id).strip()
    try:
        token = voice_bridge.mint_room_token(participant_identity, body.room_name)
    except ValueError as exc:
        err_status = (
            status.HTTP_503_SERVICE_UNAVAILABLE
            if "configured" in str(exc).lower()
            else status.HTTP_400_BAD_REQUEST
        )
        raise HTTPException(status_code=err_status, detail=str(exc)) from exc

    return VoiceTokenResponse(
        token=token,
        room_name=body.room_name.strip(),
        identity=participant_identity,
        livekit_url=voice_bridge.livekit_url,
    )


@router.post("/turn", response_model=VoiceTurnResult)
async def handle_voice_turn(
    body: VoiceTurnRequest,
    caller: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                NEXUS_ASK_ALLOWED_ROLES,
                detail="Insufficient role to invoke Nexus voice turn.",
            )
        ),
    ],
    voice_bridge: Annotated[LiveKitVoiceBridge, Depends(get_livekit_voice_bridge)],
) -> VoiceTurnResult:
    """Process one transcribed voice turn through NexusOrchestrator (channel='voice')."""
    return await voice_bridge.handle_voice_transcript(
        actor=caller.user_id,
        roles=caller.roles,
        transcript=body.transcript,
        thread_id=body.thread_id,
        correlation_id=body.correlation_id,
    )
