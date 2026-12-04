from datetime import UTC, datetime

import pytest

from core.entities.fraud import FraudEventInput
from domain.services.fraud_scorer import FraudScoringEngine
from infrastructure.fraud.fraud_state_store import (
    InMemoryFraudStateStore,
    RedisFraudStateStore,
)

NON_PAYDAY_TS = datetime(2026, 12, 8, 14, 30, tzinfo=UTC)


def test_all_six_detectors_fire_critical_trigger() -> None:
    engine = FraudScoringEngine()

    cases = [
        (
            "AMOUNT_SPIKE",
            FraudEventInput(
                event_id="evt-spike",
                account_number="ACC-001",
                amount=150_000.0,
                timestamp=NON_PAYDAY_TS,
                median_tx_amount=2_000.0,
                mad_tx_amount=500.0,
                avg_bal_90d=25_000.0,
            ),
        ),
        (
            "MULE_VELOCITY",
            FraudEventInput(
                event_id="evt-mule",
                account_number="ACC-002",
                amount=48_000.0,
                timestamp=NON_PAYDAY_TS,
                inflow_15m=50_000.0,
                outflow_15m=48_000.0,
                dwell_time_sec=120,
                balance_after=500.0,
            ),
        ),
        (
            "ATO_IMSI_PHISHING",
            FraudEventInput(
                event_id="evt-ato",
                account_number="ACC-003",
                amount=12_000.0,
                timestamp=NON_PAYDAY_TS,
                is_outbound=True,
                new_device=True,
                otp_fail_10m=4,
                sim_swap=True,
            ),
        ),
        (
            "RENT_A_MULE_RING",
            FraudEventInput(
                event_id="evt-ring",
                account_number="ACC-004",
                amount=2_500.0,
                timestamp=NON_PAYDAY_TS,
                accounts_per_device_24h=4,
            ),
        ),
        (
            "DORMANT_AWAKENING",
            FraudEventInput(
                event_id="evt-dormant",
                account_number="ACC-005",
                amount=25_000.0,
                timestamp=NON_PAYDAY_TS,
                days_since_last_tx=180,
                profile_updated_24h=True,
            ),
        ),
        (
            "AMLC_STRUCTURING",
            FraudEventInput(
                event_id="evt-amlc",
                account_number="ACC-006",
                amount=460_000.0,
                timestamp=NON_PAYDAY_TS,
                recent_transfers_24h=[450_000.0, 460_000.0],
                daily_cumulative_php=910_000.0,
            ),
        ),
    ]

    for expected_code, event in cases:
        decision = engine.score_event(event)
        assert expected_code in decision.reason_codes, (
            f"{expected_code} missing for {event.event_id}"
        )
        assert decision.score >= 75.0
        assert decision.decision == "CRITICAL_TRIGGER"


@pytest.mark.parametrize("payday_day", [1, 15, 30])
def test_payday_date_suppression_stays_allow(payday_day: int) -> None:
    engine = FraudScoringEngine()
    event = FraudEventInput(
        event_id=f"evt-payday-{payday_day}",
        account_number="ACC-PAY-1",
        amount=120_000.0,
        timestamp=datetime(2026, 12, payday_day, 9, 0, tzinfo=UTC),
        is_outbound=False,
        median_tx_amount=2_000.0,
        mad_tx_amount=500.0,
        avg_bal_90d=15_000.0,
    )
    decision = engine.score_event(event)
    assert "AMOUNT_SPIKE" not in decision.reason_codes
    assert decision.score < 50.0
    assert decision.decision == "ALLOW"


def test_outbound_spike_on_payday_is_not_suppressed() -> None:
    engine = FraudScoringEngine()
    event = FraudEventInput(
        event_id="evt-payday-outbound",
        account_number="ACC-PAY-OUT",
        amount=120_000.0,
        timestamp=datetime(2026, 12, 15, 9, 0, tzinfo=UTC),
        is_outbound=True,
        median_tx_amount=2_000.0,
        mad_tx_amount=500.0,
        avg_bal_90d=15_000.0,
    )
    decision = engine.score_event(event)
    assert "AMOUNT_SPIKE" in decision.reason_codes
    assert decision.decision == "CRITICAL_TRIGGER"


def test_known_payroll_counterparty_suppression_stays_allow() -> None:
    engine = FraudScoringEngine()
    event = FraudEventInput(
        event_id="evt-payroll-cp",
        account_number="ACC-PAY-2",
        amount=95_000.0,
        timestamp=NON_PAYDAY_TS,
        is_outbound=False,
        counterparty="ACME CORP PAYROLL",
        known_payroll_counterparties=["Acme Corp Payroll"],
        median_tx_amount=1_500.0,
        mad_tx_amount=300.0,
        avg_bal_90d=10_000.0,
    )
    decision = engine.score_event(event)
    assert "AMOUNT_SPIKE" not in decision.reason_codes
    assert decision.score < 50.0
    assert decision.decision == "ALLOW"


def test_noisy_or_does_not_dilute_single_critical_signal() -> None:
    engine = FraudScoringEngine()
    single = engine.score_event(
        FraudEventInput(
            event_id="evt-single",
            account_number="ACC-NOISY-1",
            amount=5_000.0,
            timestamp=NON_PAYDAY_TS,
            accounts_per_device_24h=3,
        )
    )
    assert single.reason_codes == ["RENT_A_MULE_RING"]
    assert single.score == 88.0
    assert single.decision == "CRITICAL_TRIGGER"

    combined = engine.score_event(
        FraudEventInput(
            event_id="evt-combined",
            account_number="ACC-NOISY-1",
            amount=15_000.0,
            timestamp=NON_PAYDAY_TS,
            accounts_per_device_24h=3,
            days_since_last_tx=120,
        )
    )
    assert combined.score > single.score
    assert set(combined.reason_codes) == {"RENT_A_MULE_RING", "DORMANT_AWAKENING"}


async def test_ten_minute_cooldown_deduplicates_triggers() -> None:
    store = InMemoryFraudStateStore()
    engine = FraudScoringEngine(state_store=store, cooldown_seconds=600)

    event = FraudEventInput(
        event_id="evt-dup-1",
        account_number="ACC-DEDUP-1",
        amount=10_000.0,
        timestamp=NON_PAYDAY_TS,
        accounts_per_device_24h=3,
    )
    first = await engine.evaluate(event)
    assert first.decision == "CRITICAL_TRIGGER"
    assert first.suppressed_by_cooldown is False

    second = await engine.evaluate(event.model_copy(update={"event_id": "evt-dup-2"}))
    assert second.decision == "CRITICAL_TRIGGER"
    assert second.suppressed_by_cooldown is True


async def test_redis_fraud_state_store_cooldown() -> None:
    class FakeRedis:
        def __init__(self) -> None:
            self.data: dict[str, tuple[str, int]] = {}

        async def exists(self, key: str) -> int:
            return 1 if key in self.data else 0

        async def set(self, key: str, value: str, ex: int) -> bool:
            self.data[key] = (value, ex)
            return True

    fake_redis = FakeRedis()
    store = RedisFraudStateStore(fake_redis)
    assert await store.is_in_cooldown("ACC-R1", "MULE_VELOCITY") is False
    await store.mark_triggered("ACC-R1", "MULE_VELOCITY", ttl_seconds=600)
    assert await store.is_in_cooldown("ACC-R1", "MULE_VELOCITY") is True
    assert fake_redis.data["nexus:fraud:cooldown:ACC-R1:MULE_VELOCITY"] == ("1", 600)


def test_network_changes_need_corroboration_for_account_takeover() -> None:
    engine = FraudScoringEngine()
    roaming = FraudEventInput(
        event_id="network-change",
        account_number="ACC-TEST",
        wifi_network_changed=True,
        device_mac_changed=True,
    )
    assert engine.score_event(roaming).decision == "ALLOW"
    spike = roaming.model_copy(update={"sim_swap": True, "geo_jump": True, "otp_fail_10m": 5})
    decision = engine.score_event(spike)
    assert decision.decision == "CRITICAL_TRIGGER"
    assert decision.reason_codes == ["ATO_IMSI_PHISHING"]
    assert "Device Wi-Fi MAC changed" in spike.session_observations()
