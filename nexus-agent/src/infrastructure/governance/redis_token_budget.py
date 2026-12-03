import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from core.interfaces.governance.i_token_budget import (
    BudgetReservationResult,
    ITokenBudgetService,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ModelPhpRate:
    """PHP cost per 1M tokens (approximate USD->PHP 58.0 conversion)."""

    input_per_1m_php: float
    output_per_1m_php: float
    cached_per_1m_php: float


PHP_RATE_CARD: dict[str, ModelPhpRate] = {
    "claude-sonnet": ModelPhpRate(174.0, 870.0, 17.4),
    "claude-haiku": ModelPhpRate(58.0, 290.0, 5.8),
    "gemini": ModelPhpRate(17.4, 145.0, 4.35),
    "llama": ModelPhpRate(34.2, 45.8, 17.1),
    "nova-micro": ModelPhpRate(2.03, 8.12, 0.51),
    "default": ModelPhpRate(174.0, 870.0, 17.4),
}

_RESERVE_LUA = """
local key = KEYS[1]
local amount = tonumber(ARGV[1])
local cap = tonumber(ARGV[2])
local warn_threshold = tonumber(ARGV[3])
local ttl = tonumber(ARGV[4])
local current = tonumber(redis.call('GET', key) or '0')
if current + amount > cap then
    local warn = current >= warn_threshold and 1 or 0
    return {0, tostring(current), warn}
end
local next_val = redis.call('INCRBYFLOAT', key, amount)
if redis.call('TTL', key) == -1 then
    redis.call('EXPIRE', key, ttl)
end
local next_num = tonumber(next_val)
local warn = next_num >= warn_threshold and 1 or 0
return {1, tostring(next_num), warn}
"""

_RECONCILE_LUA = """
local key = KEYS[1]
local delta = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local current = tonumber(redis.call('GET', key) or '0')
local next_num = math.max(0, current + delta)
redis.call('SET', key, tostring(next_num), 'EX', ttl)
return tostring(next_num)
"""


def lookup_php_rate(model_name: str) -> ModelPhpRate:
    lowered = model_name.lower()
    for prefix, rate in PHP_RATE_CARD.items():
        if prefix != "default" and prefix in lowered:
            return rate
    return PHP_RATE_CARD["default"]


def estimate_cost_php(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    rate = lookup_php_rate(model_name)
    billable_input = max(0, input_tokens - cached_tokens)
    cost = (
        (billable_input * rate.input_per_1m_php)
        + (max(0, output_tokens) * rate.output_per_1m_php)
        + (max(0, cached_tokens) * rate.cached_per_1m_php)
    ) / 1_000_000.0
    return round(cost, 6)


class TokenBudgetService(ITokenBudgetService):
    """Atomic daily PHP token budget reservation & reconciliation (Redis Lua + memory fallback)."""

    def __init__(
        self,
        *,
        daily_cap_php: float = 5000.0,
        warn_ratio: float = 0.80,
        redis_client: Any | None = None,
        ttl_seconds: int = 86400,
    ) -> None:
        self._daily_cap_php = daily_cap_php
        self._warn_ratio = warn_ratio
        self._redis = redis_client
        self._ttl_seconds = ttl_seconds
        self._lock = asyncio.Lock()
        self._memory_ledger: dict[str, float] = {}

    @staticmethod
    def _ledger_key(tenant_id: str) -> str:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        return f"nexus:budget:{tenant_id}:{day}"

    async def reserve(
        self,
        *,
        tenant_id: str,
        model_name: str,
        estimated_input_tokens: int,
        estimated_output_tokens: int,
        cached_tokens: int = 0,
    ) -> BudgetReservationResult:
        estimated_php = estimate_cost_php(
            model_name, estimated_input_tokens, estimated_output_tokens, cached_tokens
        )
        warn_threshold = self._daily_cap_php * self._warn_ratio
        key = self._ledger_key(tenant_id)

        if self._redis is not None:
            allowed_int, used_str, warn_int = await self._redis.eval(
                _RESERVE_LUA,
                1,
                key,
                str(estimated_php),
                str(self._daily_cap_php),
                str(warn_threshold),
                str(self._ttl_seconds),
            )
            allowed = bool(int(allowed_int))
            used_php = round(float(used_str), 6)
            warn_triggered = bool(int(warn_int))
        else:
            async with self._lock:
                current = self._memory_ledger.get(key, 0.0)
                if current + estimated_php > self._daily_cap_php:
                    allowed = False
                    used_php = round(current, 6)
                    warn_triggered = current >= warn_threshold
                else:
                    used_php = round(current + estimated_php, 6)
                    self._memory_ledger[key] = used_php
                    allowed = True
                    warn_triggered = used_php >= warn_threshold

        if warn_triggered and allowed:
            logger.warning(
                "Token budget >= %.0f%% for tenant=%s (used=%.4f PHP / cap=%.2f PHP)",
                self._warn_ratio * 100,
                tenant_id,
                used_php,
                self._daily_cap_php,
            )

        return BudgetReservationResult(
            allowed=allowed,
            reserved_php=estimated_php if allowed else 0.0,
            used_php=used_php,
            cap_php=self._daily_cap_php,
            warn_triggered=warn_triggered,
            reason="" if allowed else "Daily PHP token budget hard cap exceeded.",
        )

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
        actual_php = estimate_cost_php(
            model_name, actual_input_tokens, actual_output_tokens, cached_tokens
        )
        delta = round(actual_php - reserved_php, 6)
        key = self._ledger_key(tenant_id)

        if self._redis is not None:
            next_str = await self._redis.eval(
                _RECONCILE_LUA, 1, key, str(delta), str(self._ttl_seconds)
            )
            return round(float(next_str), 6)

        async with self._lock:
            next_val = max(0.0, round(self._memory_ledger.get(key, 0.0) + delta, 6))
            self._memory_ledger[key] = next_val
            return next_val

    async def get_used_php(self, tenant_id: str) -> float:
        key = self._ledger_key(tenant_id)
        if self._redis is not None:
            raw = await self._redis.get(key)
            return round(float(raw), 6) if raw is not None else 0.0
        async with self._lock:
            return round(self._memory_ledger.get(key, 0.0), 6)
