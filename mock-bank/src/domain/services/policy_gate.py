from core.entities.governance import PolicyDecision
from core.interfaces.governance.i_governance import IApprovalRepository, IPolicyGate

HITL_ACTION_FAMILIES: dict[str, tuple[str, set[str]]] = {
    "AFASA_HOLD_30D": (
        "Human Approval for Account Freezes",
        {"AFASA_HOLD_30D", "FREEZE_ACCOUNT"},
    ),
    "FREEZE_ACCOUNT": (
        "Human Approval for Account Freezes",
        {"AFASA_HOLD_30D", "FREEZE_ACCOUNT"},
    ),
    "LOAN_DECISION": (
        "Human Approval for Loan Decisions",
        {"LOAN_DECISION"},
    ),
    "SEC_PR_MERGE": (
        "Human Approval for Security PR Merges",
        {"SEC_PR_MERGE"},
    ),
    "BSP_FILING": (
        "Human Approval for BSP Regulatory Filings",
        {"BSP_FILING"},
    ),
}


class PolicyGate(IPolicyGate):
    """Enforces Autonomous vs. HITL_REQUIRED governance with Maker != Checker."""

    def __init__(self, approval_repo: IApprovalRepository) -> None:
        self._approval_repo = approval_repo

    async def evaluate(
        self,
        *,
        action_type: str,
        target_ref: str,
        actor: str,
        approval_code: str | None = None,
    ) -> PolicyDecision:
        del actor
        normalized = action_type.strip().upper()
        family = HITL_ACTION_FAMILIES.get(normalized)
        if family is None:
            return PolicyDecision(
                allowed=True,
                mode="AUTONOMOUS",
                policy_name="Autonomous Standard Operation",
                reason=f"Action '{action_type}' is permitted autonomously.",
            )

        policy_name, accepted_types = family
        if not target_ref.strip():
            return PolicyDecision(
                allowed=False,
                mode="HITL_REQUIRED",
                policy_name=policy_name,
                reason="target_ref is required for HITL-gated actions.",
            )

        approval = await self._approval_repo.get_approved_for_target(
            action_types=accepted_types,
            target_ref=target_ref,
            approval_code=approval_code,
        )
        if approval is None:
            return PolicyDecision(
                allowed=False,
                mode="HITL_REQUIRED",
                policy_name=policy_name,
                reason=(
                    f"No APPROVED HITL record found for action '{normalized}' "
                    f"on target '{target_ref}'."
                ),
            )

        if approval.status != "APPROVED":
            return PolicyDecision(
                allowed=False,
                mode="HITL_REQUIRED",
                policy_name=policy_name,
                reason=f"Approval '{approval.approval_code}' has status '{approval.status}'.",
                approval_code=approval.approval_code,
            )

        if not approval.decided_by or not approval.decided_by.strip():
            return PolicyDecision(
                allowed=False,
                mode="HITL_REQUIRED",
                policy_name=policy_name,
                reason=f"Approval '{approval.approval_code}' is missing decided_by.",
                approval_code=approval.approval_code,
            )

        if approval.decided_by.strip().lower() == approval.requester.strip().lower():
            return PolicyDecision(
                allowed=False,
                mode="HITL_REQUIRED",
                policy_name=policy_name,
                reason=(
                    "Maker-checker violation: requester and approver "
                    f"('{approval.decided_by}') must be distinct."
                ),
                approval_code=approval.approval_code,
            )

        return PolicyDecision(
            allowed=True,
            mode="HITL_REQUIRED",
            policy_name=policy_name,
            reason=f"Approved by '{approval.decided_by}' via '{approval.approval_code}'.",
            approval_code=approval.approval_code,
        )
