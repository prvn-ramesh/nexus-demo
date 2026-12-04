from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

FraudDecisionLevel = Literal["ALLOW", "STEP_UP_WATCHLIST", "CRITICAL_TRIGGER"]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class FraudEventInput(BaseModel):
    """Raw transaction / OTP / session telemetry scored by FraudScoringEngine."""

    event_id: str
    account_number: str
    amount: float = 0.0
    currency: str = "PHP"
    timestamp: datetime = Field(default_factory=_utcnow)
    counterparty: str | None = None
    is_outbound: bool = True

    # Historical baselines for AMOUNT_SPIKE
    median_tx_amount: float | None = None
    mad_tx_amount: float | None = None
    avg_bal_90d: float | None = None
    known_payroll_counterparties: list[str] = Field(default_factory=list)

    # 15m velocity features for MULE_VELOCITY
    inflow_15m: float = 0.0
    outflow_15m: float = 0.0
    dwell_time_sec: int | None = None
    balance_after: float | None = None
    unique_counterparties_15m: int = 0

    # Account takeover / IMSI / phishing features
    new_device: bool = False
    otp_fail_10m: int = 0
    verified_debit_ref: str = Field(default="", max_length=64)
    sim_swap: bool = False
    geo_jump: bool = False
    wifi_network_changed: bool = False
    device_mac_changed: bool = False

    # Mule ring & dormant awakening
    accounts_per_device_24h: int = 1
    days_since_last_tx: int = 0
    profile_updated_24h: bool = False

    # AMLC structuring (24h window)
    near_threshold_transfers_24h: int = 0
    daily_cumulative_php: float = 0.0
    recent_transfers_24h: list[float] = Field(default_factory=list)
    dispatch_agent: bool = False

    def session_observations(self) -> list[str]:
        observations = [
            label
            for detected, label in (
                (self.geo_jump, "Location jump"),
                (self.wifi_network_changed, "Wi-Fi access point changed"),
                (self.device_mac_changed, "Device Wi-Fi MAC changed"),
                (self.sim_swap, "SIM profile changed"),
                (self.new_device, "New device"),
            )
            if detected
        ]
        if self.otp_fail_10m:
            observations.append(f"{self.otp_fail_10m} failed OTPs in 10 minutes")
        if self.verified_debit_ref:
            observations.append(f"OTP verified before posted debit {self.verified_debit_ref}")
        return observations


class AnomalyTriggerEvent(BaseModel):
    """Pre-scored anomaly trigger emitted by a bank-side Edge Trigger."""

    event_id: str
    account_number: str
    score: float = Field(ge=0.0, le=100.0)
    decision: FraudDecisionLevel
    reason_codes: list[str] = Field(default_factory=list)
    detector_scores: dict[str, float] = Field(default_factory=dict)
    verified_debit_ref: str = Field(default="", max_length=64)
    session_observations: list[str] = Field(default_factory=list)
    source: str = "edge_trigger"
    timestamp: datetime = Field(default_factory=_utcnow)
    dispatch_agent: bool = False


class FraudDecision(BaseModel):
    """Scored fraud decision returned by FraudScoringEngine and trigger API."""

    event_id: str
    account_number: str
    score: float
    decision: FraudDecisionLevel
    reason_codes: list[str] = Field(default_factory=list)
    detector_scores: dict[str, float] = Field(default_factory=dict)
    suppressed_by_cooldown: bool = False
    source: str = "algorithmic_engine"
    agent_summary: str | None = None
    ticket_key: str | None = None
    ticket_unconfirmed: bool = False
