from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BudgetReservationResult:
    """Outcome of an atomic token budget reservation."""

    allowed: bool
    reserved_php: float
    used_php: float
    cap_php: float
    warn_triggered: bool
    reason: str = ""


class ITokenBudgetService(ABC):
    """Port for atomic LLM spend reservation and reconciliation in PHP."""

    @abstractmethod
    async def reserve(
        self,
        *,
        tenant_id: str,
        model_name: str,
        estimated_input_tokens: int,
        estimated_output_tokens: int,
        cached_tokens: int = 0,
    ) -> BudgetReservationResult:
        """Atomically reserve estimated PHP spend before an LLM call."""

    @abstractmethod
    async def reconcile(
        self,
        *,
        tenant_id: str,
        model_name: str,
        reserved_php: float,
        actual_input_tokens: int,
        actual_output_tokens: int,
        cached_tokens: int = 0,
    ) -> float:
        """Reconcile actual PHP spend after an LLM call completes; returns final used PHP."""

    @abstractmethod
    async def get_used_php(self, tenant_id: str) -> float:
        """Return current daily spend in PHP for the tenant."""
