import math

from core.entities.fraud import (
    AnomalyTriggerEvent,
    FraudDecision,
    FraudDecisionLevel,
    FraudEventInput,
)
from core.interfaces.fraud.i_fraud_state_store import IFraudStateStore

PAYDAY_DAYS = frozenset({1, 15, 30})

DETECTOR_WEIGHTS: dict[str, float] = {
    "AMOUNT_SPIKE": 0.85,
    "MULE_VELOCITY": 0.88,
    "ATO_IMSI_PHISHING": 0.92,
    "RENT_A_MULE_RING": 0.88,
    "DORMANT_AWAKENING": 0.85,
    "AMLC_STRUCTURING": 0.90,
}


def _classify_score(score: float) -> FraudDecisionLevel:
    if score >= 75.0:
        return "CRITICAL_TRIGGER"
    if score >= 50.0:
        return "STEP_UP_WATCHLIST"
    return "ALLOW"


class FraudScoringEngine:
    """Algorithm-first deterministic fraud scoring engine using Noisy-OR aggregation."""

    def __init__(
        self,
        *,
        state_store: IFraudStateStore | None = None,
        cooldown_seconds: int = 600,
    ) -> None:
        self._state_store = state_store
        self._cooldown_seconds = cooldown_seconds

    @staticmethod
    def _is_payday_suppressed(event: FraudEventInput) -> bool:
        # Payroll suppression applies strictly to inbound credits, never outbound drains.
        if event.is_outbound:
            return False
        if event.timestamp.day in PAYDAY_DAYS:
            return True
        if event.counterparty:
            cp = event.counterparty.strip().lower()
            known = {p.strip().lower() for p in event.known_payroll_counterparties if p.strip()}
            if cp in known:
                return True
        return False

    def _detect_amount_spike(self, event: FraudEventInput) -> float:
        if event.amount <= 0 or self._is_payday_suppressed(event):
            return 0.0

        severity = 0.0
        if event.median_tx_amount is not None and event.mad_tx_amount is not None:
            mad_scale = max(event.mad_tx_amount * 1.4826, 1.0)
            z = (event.amount - event.median_tx_amount) / mad_scale
            if z >= 6.0:
                severity = 1.0
            elif z >= 4.0:
                severity = 0.90
            elif z >= 3.0:
                severity = 0.70

        if event.avg_bal_90d is not None and event.avg_bal_90d > 0:
            ratio = event.amount / event.avg_bal_90d
            if ratio >= 5.0:
                severity = max(severity, 1.0)
            elif ratio >= 3.0:
                severity = max(severity, 0.90)
            elif ratio >= 2.0:
                severity = max(severity, 0.65)

        return severity

    @staticmethod
    def _detect_mule_velocity(event: FraudEventInput) -> float:
        severity = 0.0
        if event.inflow_15m >= 5000.0 and (event.outflow_15m / event.inflow_15m) >= 0.80:
            rapid_dwell = event.dwell_time_sec is not None and event.dwell_time_sec <= 300
            drained = (
                event.balance_after is not None and event.balance_after < 0.05 * event.inflow_15m
            )
            if rapid_dwell or drained:
                severity = 1.0

        if event.unique_counterparties_15m >= 3:
            severity = max(severity, 0.92)

        return severity

    @staticmethod
    def _detect_ato_imsi_phishing(event: FraudEventInput) -> float:
        compromise_signal = event.otp_fail_10m >= 3 or event.sim_swap or event.geo_jump
        changed_session = event.wifi_network_changed and event.device_mac_changed
        corroborated_change = (
            changed_session and event.sim_swap and (event.geo_jump or event.otp_fail_10m >= 3)
        )
        if not ((event.new_device and compromise_signal) or corroborated_change):
            return 0.0
        return 1.0 if event.is_outbound else 0.60

    @staticmethod
    def _detect_rent_a_mule_ring(event: FraudEventInput) -> float:
        if event.accounts_per_device_24h >= 3:
            return 1.0
        if event.accounts_per_device_24h == 2:
            return 0.60
        return 0.0

    @staticmethod
    def _detect_dormant_awakening(event: FraudEventInput) -> float:
        if event.days_since_last_tx >= 90 and (
            event.amount >= 10000.0 or event.profile_updated_24h
        ):
            return 0.95
        return 0.0

    @staticmethod
    def _detect_amlc_structuring(event: FraudEventInput) -> float:
        near_from_recent = sum(
            1 for amt in event.recent_transfers_24h if 400_000.0 <= amt <= 499_999.99
        )
        near_count = max(event.near_threshold_transfers_24h, near_from_recent)
        split_cumulative = event.daily_cumulative_php >= 450_000.0 and (
            len(event.recent_transfers_24h) >= 2
            or near_count >= 1
            or 0.0 < event.amount < 500_000.0
        )
        if near_count >= 2 or split_cumulative:
            return 0.95
        return 0.0

    def score_event(self, event: FraudEventInput) -> FraudDecision:
        """Pure synchronous Noisy-OR scoring across all 6 deterministic detectors."""
        raw_severities: dict[str, float] = {
            "AMOUNT_SPIKE": self._detect_amount_spike(event),
            "MULE_VELOCITY": self._detect_mule_velocity(event),
            "ATO_IMSI_PHISHING": self._detect_ato_imsi_phishing(event),
            "RENT_A_MULE_RING": self._detect_rent_a_mule_ring(event),
            "DORMANT_AWAKENING": self._detect_dormant_awakening(event),
            "AMLC_STRUCTURING": self._detect_amlc_structuring(event),
        }

        detector_scores = {
            name: round(DETECTOR_WEIGHTS[name] * sev * 100.0, 2)
            for name, sev in raw_severities.items()
            if sev > 0.0
        }
        reason_codes = list(detector_scores.keys())

        # Noisy-OR: 100 * (1 - prod(1 - w_i * s_i))
        survival_prob = math.prod(
            1.0 - (DETECTOR_WEIGHTS[name] * sev) for name, sev in raw_severities.items()
        )
        aggregate_score = round(100.0 * (1.0 - survival_prob), 2)

        return FraudDecision(
            event_id=event.event_id,
            account_number=event.account_number,
            score=aggregate_score,
            decision=_classify_score(aggregate_score),
            reason_codes=reason_codes,
            detector_scores=detector_scores,
            suppressed_by_cooldown=False,
            source="algorithmic_engine",
        )

    async def _apply_cooldown(self, decision: FraudDecision, debit_ref: str = "") -> FraudDecision:
        if decision.decision == "ALLOW" or self._state_store is None:
            return decision

        reason_key = ",".join(sorted(decision.reason_codes)) or decision.decision
        if debit_ref:
            reason_key = f"posted-debit:{debit_ref}"
        if await self._state_store.is_in_cooldown(decision.account_number, reason_key):
            return decision.model_copy(update={"suppressed_by_cooldown": True})

        await self._state_store.mark_triggered(
            decision.account_number,
            reason_key,
            ttl_seconds=self._cooldown_seconds,
        )
        return decision

    async def evaluate(self, event: FraudEventInput) -> FraudDecision:
        """Score raw telemetry and apply cooldown deduplication."""
        decision = self.score_event(event)
        return await self._apply_cooldown(decision, event.verified_debit_ref)

    async def evaluate_edge_trigger(self, trigger: AnomalyTriggerEvent) -> FraudDecision:
        """Accept a pre-scored bank Edge Trigger event and apply cooldown deduplication."""
        decision = FraudDecision(
            event_id=trigger.event_id,
            account_number=trigger.account_number,
            score=round(trigger.score, 2),
            decision=trigger.decision,
            reason_codes=list(trigger.reason_codes),
            detector_scores=dict(trigger.detector_scores),
            suppressed_by_cooldown=False,
            source=trigger.source,
        )
        return await self._apply_cooldown(decision, trigger.verified_debit_ref)
