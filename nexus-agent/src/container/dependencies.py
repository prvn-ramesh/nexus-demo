from functools import lru_cache

from core.config import settings
from core.interfaces.agents.bridges.i_peer_bridges import (
    IDataPrismBridgePort,
    IUnaBridgePort,
)
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.nexus_orchestrator.i_nexus_orchestrator import INexusOrchestrator
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from core.interfaces.auth.i_identity_provider import IIdentityProvider
from core.interfaces.fraud.i_fraud_state_store import IFraudStateStore
from core.interfaces.governance.i_sop_and_learning import (
    ILearningRepository,
    ILearningService,
    ISopLifecycleService,
    ISopRepository,
)
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from core.interfaces.repositories.i_nexus_thread_repo import INexusThreadRepository
from domain.agents.charlie_compliance.agent import CharlieAgent
from domain.agents.frank_fraud.agent import FrankAgent
from domain.agents.louis_underwriting.agent import LouisAgent
from domain.agents.nexus_orchestrator.agent import NexusOrchestrator
from domain.agents.sarah_security.agent import SarahAgent
from domain.services.fraud_scorer import FraudScoringEngine
from domain.services.learning_service import LearningService
from domain.services.sop_service import SopLifecycleService
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.bridges.peer_bridges import HttpDataPrismBridge, HttpUnaBridge
from infrastructure.fraud.fraud_state_store import InMemoryFraudStateStore
from infrastructure.governance.redis_token_budget import TokenBudgetService
from infrastructure.mcp.http_mcp_client import HttpMcpClient
from infrastructure.postgresql.repositories.nexus_thread_repo import InMemoryNexusThreadRepository
from infrastructure.postgresql.repositories.sop_learning_repo import (
    InMemoryLearningRepository,
    InMemorySopRepository,
)
from infrastructure.voice.livekit_bridge import LiveKitVoiceBridge
from infrastructure.workers.frank_stream_worker import FrankStreamProcessor


@lru_cache
def get_fraud_state_store() -> IFraudStateStore:
    """Provide the fraud cooldown deduplication store."""
    return InMemoryFraudStateStore()


@lru_cache
def get_fraud_scoring_engine() -> FraudScoringEngine:
    """Provide the deterministic Noisy-OR fraud scoring engine."""
    return FraudScoringEngine(
        state_store=get_fraud_state_store(),
        cooldown_seconds=settings.FRAUD_DEDUP_COOLDOWN_SECONDS,
    )


@lru_cache
def get_mcp_client() -> IMcpClientPort:
    """Provide the mock-bank HTTP MCP JSON-RPC 2.0 client."""
    return HttpMcpClient(
        base_url=settings.MOCK_BANK_BASE_URL,
        timeout_seconds=settings.MCP_TIMEOUT_SECONDS,
    )


@lru_cache
def get_token_budget_service() -> ITokenBudgetService:
    """Provide the PHP token budget service."""
    return TokenBudgetService(
        daily_cap_php=settings.TOKEN_BUDGET_DAILY_PHP_CAP,
        warn_ratio=settings.TOKEN_BUDGET_WARN_RATIO,
    )


@lru_cache
def get_identity_provider() -> IIdentityProvider:
    """Provide the fail-closed caller identity provider."""
    return IdentityProvider(
        dev_auth_bypass=settings.DEV_AUTH_BYPASS,
        api_auth_token=settings.API_AUTH_TOKEN,
        entra_tenant_id=settings.ENTRA_TENANT_ID,
        entra_client_id=settings.ENTRA_CLIENT_ID,
    )


@lru_cache
def get_frank_agent() -> IFrankAgent:
    """Provide the Frank Pre-Factor & Post-Factor fraud agent."""
    return FrankAgent(
        mcp_client=get_mcp_client(),
        token_budget=get_token_budget_service(),
    )


@lru_cache
def get_louis_agent() -> ILouisAgent:
    """Provide the Louis Credit Underwriting & Loan Origination agent."""
    return LouisAgent(
        mcp_client=get_mcp_client(),
        token_budget=get_token_budget_service(),
    )


@lru_cache
def get_sarah_agent() -> ISarahAgent:
    """Provide the Sarah SecOps & SBOM Threat Investigation agent."""
    return SarahAgent(
        mcp_client=get_mcp_client(),
        token_budget=get_token_budget_service(),
    )


@lru_cache
def get_charlie_agent() -> ICharlieAgent:
    """Provide the Charlie BSP Regulatory Compliance agent."""
    return CharlieAgent(
        mcp_client=get_mcp_client(),
        token_budget=get_token_budget_service(),
    )


@lru_cache
def get_una_bridge() -> IUnaBridgePort:
    """Provide the Una CX peer bridge."""
    return HttpUnaBridge(
        base_url=settings.UNA_BASE_URL,
        timeout_seconds=settings.PEER_BRIDGE_TIMEOUT_SECONDS,
    )


@lru_cache
def get_dataprism_bridge() -> IDataPrismBridgePort:
    """Provide the Data Prism BI & Analytics peer bridge."""
    return HttpDataPrismBridge(
        base_url=settings.DATAPRISM_BASE_URL,
        timeout_seconds=settings.PEER_BRIDGE_TIMEOUT_SECONDS,
    )


@lru_cache
def get_nexus_thread_repository() -> INexusThreadRepository:
    """Provide the Nexus thread, message, and run repository."""
    return InMemoryNexusThreadRepository()


@lru_cache
def get_nexus_orchestrator() -> INexusOrchestrator:
    """Provide Nexus, the CXO Executive Orchestrator."""
    return NexusOrchestrator(
        frank=get_frank_agent(),
        louis=get_louis_agent(),
        sarah=get_sarah_agent(),
        charlie=get_charlie_agent(),
        una=get_una_bridge(),
        dataprism=get_dataprism_bridge(),
        mcp_client=get_mcp_client(),
        token_budget=get_token_budget_service(),
        thread_repo=get_nexus_thread_repository(),
    )


@lru_cache
def get_livekit_voice_bridge() -> LiveKitVoiceBridge:
    """Provide the LiveKit voice token & transcript gateway."""
    return LiveKitVoiceBridge(
        orchestrator=get_nexus_orchestrator(),
        livekit_url=settings.LIVEKIT_URL,
        api_key=settings.LIVEKIT_API_KEY,
        api_secret=settings.LIVEKIT_API_SECRET,
    )


@lru_cache
def get_sop_repository() -> ISopRepository:
    """Provide the SOP lifecycle repository."""
    return InMemorySopRepository()


@lru_cache
def get_learning_repository() -> ILearningRepository:
    """Provide the scoped Learning repository."""
    return InMemoryLearningRepository()


@lru_cache
def get_sop_service() -> ISopLifecycleService:
    """Provide the Maker-Checker SOP lifecycle service."""
    return SopLifecycleService(repo=get_sop_repository())


@lru_cache
def get_learning_service() -> ILearningService:
    """Provide the scoped & PII-checked Learning service."""
    return LearningService(repo=get_learning_repository())


@lru_cache
def get_frank_stream_processor() -> FrankStreamProcessor:
    """Provide the Redis Stream fraud & FRAUD_BSF processor."""
    return FrankStreamProcessor(
        scorer=get_fraud_scoring_engine(),
        frank_agent=get_frank_agent(),
    )
