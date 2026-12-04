import base64
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

from core.entities.governance import ApprovalItem
from core.interfaces.bank.i_bank_ports import (
    ICompliancePort,
    ICoreBankingPort,
    IEnterpriseToolsPort,
    ILoanPort,
    ISecurityPort,
)
from core.interfaces.events.i_event_bus import IEventBus
from core.interfaces.governance.i_governance import (
    IApprovalRepository,
    IAuditRepository,
    IPiiMasker,
    IPolicyGate,
)
from core.interfaces.mail.i_mailbox_port import IMailboxPort
from core.interfaces.storage.i_artifact_store import IArtifactStore
from infrastructure.mcp.tool_broker import McpToolSpec, ToolBroker


def _obj_schema(
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }


def _build_accounts_risk_tools(core_banking: ICoreBankingPort) -> list[McpToolSpec]:
    async def list_accounts(args: dict[str, Any]) -> Any:
        status_filter = args.get("status")
        limit = int(args.get("limit", 25))
        accounts = await core_banking.list_accounts(
            status=str(status_filter) if status_filter else None,
            limit=limit,
        )
        if not accounts:
            return "No deposit accounts matched the requested filter."
        return [acct.model_dump(mode="json", exclude={"client_name"}) for acct in accounts]

    async def get_account_baseline(args: dict[str, Any]) -> Any:
        account_number = str(args["account_number"])
        baseline = await core_banking.get_account_baseline(account_number)
        if not baseline:
            return f"Account '{account_number}' was not found."
        return baseline

    async def fetch_account_transactions(args: dict[str, Any]) -> Any:
        account_number = str(args["account_number"])
        limit = int(args.get("limit", 25))
        try:
            txs = await core_banking.list_account_transactions(account_number, limit=limit)
        except LookupError:
            return f"Account '{account_number}' was not found."
        if not txs:
            return f"No transactions found for account '{account_number}'."
        return [tx.model_dump(mode="json") for tx in txs]

    async def flag_account(args: dict[str, Any]) -> Any:
        account_number = str(args["account_number"])
        reason = str(args["reason"])
        acct = await core_banking.place_hold(
            account_number=account_number,
            hold_type="WATCHLIST",
            reason=reason,
            hold_expires_at=None,
        )
        return {
            "account_number": acct.account_number,
            "status": acct.status,
            "hold_reason": acct.hold_reason,
        }

    async def freeze_account(args: dict[str, Any]) -> Any:
        account_number = str(args["account_number"])
        reason = str(args["reason"])
        expires_at = datetime.now(UTC) + timedelta(days=30)
        acct = await core_banking.place_hold(
            account_number=account_number,
            hold_type="AFASA_HOLD_30D",
            reason=reason,
            hold_expires_at=expires_at,
        )
        return {
            "account_number": acct.account_number,
            "status": acct.status,
            "hold_reason": acct.hold_reason,
            "hold_expires_at": acct.hold_expires_at.isoformat() if acct.hold_expires_at else None,
        }

    return [
        McpToolSpec(
            name="list_accounts",
            description=(
                "List deposit accounts, optionally filtered by status "
                "(ACTIVE, WATCHLIST, HOLD_REQUESTED, AFASA_HOLD_30D)."
            ),
            input_schema=_obj_schema(
                {"status": {"type": "string"}, "limit": {"type": "integer"}},
            ),
            action_type="LIST_ACCOUNTS",
            target_ref_key="status",
            handler=list_accounts,
        ),
        McpToolSpec(
            name="get_account_baseline",
            description="Get account balance, 90-day ADB baseline, and client KYC profile.",
            input_schema=_obj_schema({"account_number": {"type": "string"}}, ["account_number"]),
            action_type="READ_ACCOUNT_BASELINE",
            target_ref_key="account_number",
            handler=get_account_baseline,
        ),
        McpToolSpec(
            name="fetch_account_transactions",
            description="Fetch recent ledger transactions for a deposit account.",
            input_schema=_obj_schema(
                {"account_number": {"type": "string"}, "limit": {"type": "integer"}},
                ["account_number"],
            ),
            action_type="FETCH_TRANSACTIONS",
            target_ref_key="account_number",
            handler=fetch_account_transactions,
        ),
        McpToolSpec(
            name="flag_account",
            description="Place an autonomous WATCHLIST monitoring flag on an account.",
            input_schema=_obj_schema(
                {"account_number": {"type": "string"}, "reason": {"type": "string"}},
                ["account_number", "reason"],
            ),
            action_type="WATCHLIST",
            target_ref_key="account_number",
            handler=flag_account,
        ),
        McpToolSpec(
            name="freeze_account",
            description="Place a 30-day AFASA account freeze (requires HITL approval).",
            input_schema=_obj_schema(
                {
                    "account_number": {"type": "string"},
                    "reason": {"type": "string"},
                    "approval_code": {"type": "string"},
                },
                ["account_number", "reason"],
            ),
            action_type="FREEZE_ACCOUNT",
            target_ref_key="account_number",
            handler=freeze_account,
        ),
    ]


def _build_loan_origination_tools(
    loan_port: ILoanPort,
    artifact_store: IArtifactStore,
) -> list[McpToolSpec]:
    async def query_loan_application(args: dict[str, Any]) -> Any:
        app_code = args.get("application_code")
        if app_code:
            app = await loan_port.get_application(str(app_code))
            if app is None:
                return f"Loan application '{app_code}' was not found."
            return app.model_dump(mode="json")
        apps = await loan_port.list_applications(
            status=args.get("status"),
            branch=args.get("branch"),
            limit=int(args.get("limit", 25)),
        )
        if not apps:
            return "No loan applications matched the requested filter."
        return [a.model_dump(mode="json") for a in apps]

    async def list_loan_documents(args: dict[str, Any]) -> Any:
        app_code = str(args["application_code"])
        docs = await loan_port.list_documents(app_code)
        if not docs:
            return f"No documents found for loan application '{app_code}'."
        return [d.model_dump(mode="json") for d in docs]

    async def get_document_payload(args: dict[str, Any]) -> Any:
        app_code = str(args["application_code"])
        doc_id = str(args["doc_id"])
        doc = await loan_port.get_document(app_code, doc_id)
        if doc is None:
            return f"Document '{doc_id}' was not found for application '{app_code}'."
        try:
            raw = await artifact_store.get_bytes(doc.s3_key)
            encoded = base64.b64encode(raw).decode("ascii")
            size_bytes = len(raw)
        except Exception:
            encoded = ""
            size_bytes = 0
        return {
            "doc_id": str(doc.id),
            "filename": doc.filename,
            "doc_type": doc.doc_type,
            "ocr_quality": doc.ocr_quality,
            "verified": doc.verified,
            "s3_key": doc.s3_key,
            "size_bytes": size_bytes,
            "content_base64": encoded,
        }

    async def assess_loan_affordability(args: dict[str, Any]) -> Any:
        app_code = str(args["application_code"])
        app = await loan_port.get_application(app_code)
        if app is None:
            return f"Loan application '{app_code}' was not found."
        docs = await loan_port.list_documents(app_code)
        monthly_installment = (app.requested_amount / Decimal(app.term_months)).quantize(
            Decimal("0.01")
        )
        dti_ratio = (
            (monthly_installment / app.monthly_income).quantize(Decimal("0.0001"))
            if app.monthly_income > 0
            else Decimal("1.0000")
        )
        unverified_docs = [d.filename for d in docs if not d.verified]
        return {
            "application_code": app.application_code,
            "requested_amount": str(app.requested_amount),
            "term_months": app.term_months,
            "monthly_income": str(app.monthly_income),
            "estimated_monthly_installment": str(monthly_installment),
            "debt_to_income_ratio": str(dti_ratio),
            "credit_score": app.credit_score,
            "affordable": dti_ratio <= Decimal("0.40") and app.credit_score >= 650,
            "unverified_documents": unverified_docs,
        }

    return [
        McpToolSpec(
            name="query_loan_application",
            description="Lookup a loan application by code or list applications by status/branch.",
            input_schema=_obj_schema(
                {
                    "application_code": {"type": "string"},
                    "status": {"type": "string"},
                    "branch": {"type": "string"},
                }
            ),
            action_type="QUERY_LOAN_APPLICATION",
            target_ref_key="application_code",
            handler=query_loan_application,
        ),
        McpToolSpec(
            name="list_loan_documents",
            description="List uploaded KYC/income documents for a loan application.",
            input_schema=_obj_schema(
                {"application_code": {"type": "string"}}, ["application_code"]
            ),
            action_type="LIST_LOAN_DOCUMENTS",
            target_ref_key="application_code",
            handler=list_loan_documents,
        ),
        McpToolSpec(
            name="get_document_payload",
            description="Retrieve loan document metadata and artifact payload from S3/MinIO.",
            input_schema=_obj_schema(
                {"application_code": {"type": "string"}, "doc_id": {"type": "string"}},
                ["application_code", "doc_id"],
            ),
            action_type="GET_DOCUMENT_PAYLOAD",
            target_ref_key="application_code",
            handler=get_document_payload,
        ),
        McpToolSpec(
            name="assess_loan_affordability",
            description=(
                "Calculate DTI affordability and document readiness for a loan application."
            ),
            input_schema=_obj_schema(
                {"application_code": {"type": "string"}}, ["application_code"]
            ),
            action_type="ASSESS_LOAN_AFFORDABILITY",
            target_ref_key="application_code",
            handler=assess_loan_affordability,
        ),
    ]


def _build_security_sbom_tools(
    security_port: ISecurityPort,
    enterprise_tools: IEnterpriseToolsPort,
) -> list[McpToolSpec]:
    async def scan_sbom_dependencies(args: dict[str, Any]) -> Any:
        findings = await security_port.list_sbom_findings(
            service_name=args.get("service_name"),
            package_name=args.get("package_name"),
            reachable_only=bool(args.get("reachable_only", False)),
        )
        if not findings:
            return "No matching SBOM vulnerabilities found."
        return [f.model_dump(mode="json") for f in findings]

    async def check_pat_anomalies(args: dict[str, Any]) -> Any:
        logs = await security_port.list_pat_logs(
            anomalous_only=bool(args.get("anomalous_only", True)),
            token_id=args.get("token_id"),
            limit=int(args.get("limit", 50)),
        )
        if not logs:
            return "No matching API PAT telemetry logs found."
        return [log.model_dump(mode="json") for log in logs]

    async def open_patch_pr_record(args: dict[str, Any]) -> Any:
        service_name = str(args["service_name"])
        package_name = str(args["package_name"])
        target_version = str(args["target_version"])
        cve_id = str(args["cve_id"])
        summary = str(
            args.get("summary")
            or f"Patch {package_name} -> {target_version} in {service_name} ({cve_id})"
        )
        issue = await enterprise_tools.create_jira_issue(
            project_key="SEC",
            summary=summary,
            description=(
                f"Automated dependency patch proposal for {service_name}: "
                f"upgrade {package_name} to {target_version} to remediate {cve_id}."
            ),
            issue_type="Task",
            priority="High",
            labels=["patch-pr", cve_id],
        )
        return {
            "pr_record_key": issue.issue_key,
            "service_name": service_name,
            "package_name": package_name,
            "target_version": target_version,
            "cve_id": cve_id,
            "status": "OPENED_DRAFT",
        }

    async def quarantine_email_thread(args: dict[str, Any]) -> Any:
        message_id = str(args["message_id"])
        reason = str(args.get("reason", "Prompt injection / security quarantine"))
        email = await security_port.quarantine_email(message_id, reason=reason)
        if email is None:
            return f"Inbound email '{message_id}' was not found."
        return {
            "message_id": email.message_id,
            "quarantined": email.quarantined,
            "status": email.status,
            "has_prompt_injection": email.has_prompt_injection,
        }

    return [
        McpToolSpec(
            name="scan_sbom_dependencies",
            description=(
                "Query SBOM vulnerability inventory filtered by service, package, or reachability."
            ),
            input_schema=_obj_schema(
                {
                    "service_name": {"type": "string"},
                    "package_name": {"type": "string"},
                    "reachable_only": {"type": "boolean"},
                }
            ),
            action_type="SCAN_SBOM_DEPENDENCIES",
            target_ref_key="service_name",
            handler=scan_sbom_dependencies,
        ),
        McpToolSpec(
            name="check_pat_anomalies",
            description=(
                "Inspect API Personal Access Token (PAT) access logs and foreign-IP anomalies."
            ),
            input_schema=_obj_schema(
                {
                    "anomalous_only": {"type": "boolean"},
                    "token_id": {"type": "string"},
                    "limit": {"type": "integer"},
                }
            ),
            action_type="CHECK_PAT_ANOMALIES",
            target_ref_key="token_id",
            handler=check_pat_anomalies,
        ),
        McpToolSpec(
            name="open_patch_pr_record",
            description="Create a tracked security patch PR record in Jira.",
            input_schema=_obj_schema(
                {
                    "service_name": {"type": "string"},
                    "package_name": {"type": "string"},
                    "target_version": {"type": "string"},
                    "cve_id": {"type": "string"},
                    "summary": {"type": "string"},
                },
                ["service_name", "package_name", "target_version", "cve_id"],
            ),
            action_type="OPEN_PATCH_PR_RECORD",
            target_ref_key="service_name",
            handler=open_patch_pr_record,
        ),
        McpToolSpec(
            name="quarantine_email_thread",
            description="Quarantine an inbound email suspected of prompt injection or phishing.",
            input_schema=_obj_schema(
                {"message_id": {"type": "string"}, "reason": {"type": "string"}},
                ["message_id"],
            ),
            action_type="QUARANTINE_EMAIL_THREAD",
            target_ref_key="message_id",
            handler=quarantine_email_thread,
        ),
    ]


def _build_compliance_circulars_tools(compliance_port: ICompliancePort) -> list[McpToolSpec]:
    async def list_bsp_circulars(args: dict[str, Any]) -> Any:
        circulars = await compliance_port.list_circulars(
            status=args.get("status"),
            category=args.get("category"),
        )
        if not circulars:
            return "No BSP circulars matched the filter."
        return [c.model_dump(mode="json") for c in circulars]

    async def map_circular_impact(args: dict[str, Any]) -> Any:
        circular_number = str(args["circular_number"])
        circular = await compliance_port.get_circular(circular_number)
        if circular is None:
            return f"BSP circular '{circular_number}' was not found."
        products = await compliance_port.list_products()
        impacted = [
            {
                "product_code": p.product_code,
                "name": p.name,
                "product_type": p.product_type,
                "current_interest_rate": str(p.interest_rate),
                "proposed_rate_pct": (
                    str(circular.fd_rate_pct) if circular.fd_rate_pct is not None else None
                ),
            }
            for p in products
            if circular.fd_rate_pct is None or "TD" in p.product_code or "DEPOSIT" in p.product_type
        ]
        return {
            "circular_number": circular.circular_number,
            "title": circular.title,
            "category": circular.category,
            "effective_date": circular.effective_date.isoformat(),
            "deadline_date": circular.deadline_date.isoformat(),
            "fd_rate_pct": str(circular.fd_rate_pct) if circular.fd_rate_pct is not None else None,
            "impacted_products": impacted,
        }

    return [
        McpToolSpec(
            name="list_bsp_circulars",
            description="List BSP regulatory circulars by status or category.",
            input_schema=_obj_schema(
                {"status": {"type": "string"}, "category": {"type": "string"}}
            ),
            action_type="LIST_BSP_CIRCULARS",
            target_ref_key="category",
            handler=list_bsp_circulars,
        ),
        McpToolSpec(
            name="map_circular_impact",
            description="Map a BSP circular's rate/deadline rules onto Mambu banking products.",
            input_schema=_obj_schema(
                {"circular_number": {"type": "string"}}, ["circular_number"]
            ),
            action_type="MAP_CIRCULAR_IMPACT",
            target_ref_key="circular_number",
            handler=map_circular_impact,
        ),
    ]


def _build_enterprise_tools(
    enterprise_tools: IEnterpriseToolsPort,
    mailbox_port: IMailboxPort,
    approval_repo: IApprovalRepository,
    pii_masker: IPiiMasker,
) -> list[McpToolSpec]:
    async def create_jira_issue(args: dict[str, Any]) -> Any:
        issue = await enterprise_tools.create_jira_issue(
            project_key=str(args["project_key"]),
            summary=str(args["summary"]),
            description=str(args["description"]),
            issue_type=str(args.get("issue_type", "Task")),
            priority=str(args.get("priority", "Medium")),
            assignee=args.get("assignee"),
            labels=list(args.get("labels") or []),
            **({"dedupe_key": args["dedupe_key"]} if args.get("dedupe_key") else {}),
        )
        return issue.model_dump(mode="json")

    async def post_teams_alert(args: dict[str, Any]) -> Any:
        msg = await enterprise_tools.post_teams_message(
            channel_name=str(args["channel_name"]),
            sender=str(args.get("sender", "Agent")),
            subject=str(args["subject"]),
            body=str(args["body"]),
            severity=str(args.get("severity", "INFO")),
            metadata_json=dict(args.get("metadata_json") or {}),
        )
        return msg.model_dump(mode="json")

    async def send_masked_email(args: dict[str, Any]) -> Any:
        to_addr = str(args["to_addr"])
        masked_subject = pii_masker.mask_text(str(args["subject"]))
        masked_body = pii_masker.mask_text(str(args["body_text"]))
        msg_id = await mailbox_port.send_email(
            to_addr=to_addr,
            subject=masked_subject,
            body_text=masked_body,
        )
        return {
            "sent": True,
            "message_id": msg_id,
            "to_addr": to_addr,
            "subject": masked_subject,
        }

    async def create_approval_request(args: dict[str, Any]) -> Any:
        amount_raw = args.get("amount")
        item = ApprovalItem(
            id=uuid4(),
            approval_code=f"APR-{uuid4().hex[:6].upper()}",
            action_type=str(args["action_type"]).upper(),
            policy_name=str(args["policy_name"]),
            requester=str(args["requester"]),
            target_ref=str(args["target_ref"]),
            amount=Decimal(str(amount_raw)) if amount_raw is not None else None,
            currency=str(args.get("currency", "PHP")),
            reason=str(args["reason"]),
            status="PENDING",
            created_at=datetime.now(UTC),
        )
        created = await approval_repo.create_approval(item)
        return created.model_dump(mode="json")

    async def list_approvals(args: dict[str, Any]) -> Any:
        status_filter = args.get("status")
        limit = int(args.get("limit", 25))
        approvals = await approval_repo.list_approvals(
            status=str(status_filter) if status_filter else None,
            limit=limit,
        )
        if not approvals:
            return "No approval requests matched the requested filter."
        return [item.model_dump(mode="json") for item in approvals]

    async def list_jira_issues(args: dict[str, Any]) -> Any:
        status_filter = args.get("status")
        project_key = args.get("project_key")
        limit = int(args.get("limit", 25))
        issues = await enterprise_tools.list_jira_issues(
            status=str(status_filter) if status_filter else None,
            project_key=str(project_key) if project_key else None,
            limit=limit,
        )
        if not issues:
            return "No Jira issues matched the requested filter."
        return [issue.model_dump(mode="json") for issue in issues]

    return [
        McpToolSpec(
            name="create_jira_issue",
            description="Create a new Jira issue in the mock ops tracker.",
            input_schema=_obj_schema(
                {
                    "project_key": {"type": "string"},
                    "summary": {"type": "string"},
                    "description": {"type": "string"},
                    "issue_type": {"type": "string"},
                    "priority": {"type": "string"},
                    "dedupe_key": {"type": "string", "maxLength": 64},
                    "assignee": {"type": "string"},
                    "labels": {"type": "array", "items": {"type": "string"}},
                },
                ["project_key", "summary", "description"],
            ),
            action_type="CREATE_JIRA_ISSUE",
            target_ref_key="project_key",
            handler=create_jira_issue,
        ),
        McpToolSpec(
            name="post_teams_alert",
            description="Post an alert card to a Microsoft Teams ops channel.",
            input_schema=_obj_schema(
                {
                    "channel_name": {"type": "string"},
                    "subject": {"type": "string"},
                    "body": {"type": "string"},
                    "sender": {"type": "string"},
                    "severity": {"type": "string"},
                },
                ["channel_name", "subject", "body"],
            ),
            action_type="POST_TEAMS_ALERT",
            target_ref_key="channel_name",
            handler=post_teams_alert,
        ),
        McpToolSpec(
            name="send_masked_email",
            description="Send an email through Mailpit after masking RA 10173 PII.",
            input_schema=_obj_schema(
                {
                    "to_addr": {"type": "string"},
                    "subject": {"type": "string"},
                    "body_text": {"type": "string"},
                },
                ["to_addr", "subject", "body_text"],
            ),
            action_type="SEND_MASKED_EMAIL",
            target_ref_key="to_addr",
            handler=send_masked_email,
        ),
        McpToolSpec(
            name="create_approval_request",
            description="Submit a HITL approval request into approvals_inbox.",
            input_schema=_obj_schema(
                {
                    "action_type": {"type": "string"},
                    "policy_name": {"type": "string"},
                    "requester": {"type": "string"},
                    "target_ref": {"type": "string"},
                    "reason": {"type": "string"},
                    "amount": {"type": "string"},
                    "currency": {"type": "string"},
                },
                ["action_type", "policy_name", "requester", "target_ref", "reason"],
            ),
            action_type="CREATE_APPROVAL_REQUEST",
            target_ref_key="target_ref",
            handler=create_approval_request,
        ),
        McpToolSpec(
            name="list_approvals",
            description=(
                "List HITL approval requests, optionally filtered by status "
                "(PENDING, APPROVED, REJECTED)."
            ),
            input_schema=_obj_schema(
                {"status": {"type": "string"}, "limit": {"type": "integer"}},
            ),
            action_type="LIST_APPROVALS",
            target_ref_key="status",
            handler=list_approvals,
        ),
        McpToolSpec(
            name="list_jira_issues",
            description="List Jira tickets, optionally filtered by project_key or status.",
            input_schema=_obj_schema(
                {
                    "project_key": {"type": "string"},
                    "status": {"type": "string"},
                    "limit": {"type": "integer"},
                },
            ),
            action_type="LIST_JIRA_ISSUES",
            target_ref_key="project_key",
            handler=list_jira_issues,
        ),
    ]


def build_mcp_broker(
    *,
    core_banking: ICoreBankingPort,
    loan_port: ILoanPort,
    security_port: ISecurityPort,
    compliance_port: ICompliancePort,
    enterprise_tools: IEnterpriseToolsPort,
    artifact_store: IArtifactStore,
    mailbox_port: IMailboxPort,
    approval_repo: IApprovalRepository,
    audit_repo: IAuditRepository,
    policy_gate: IPolicyGate,
    pii_masker: IPiiMasker,
    event_bus: IEventBus | None = None,
) -> ToolBroker:
    """Wire all 5 MCP servers and 18 tools into a governed ToolBroker."""
    servers = {
        "accounts_risk": _build_accounts_risk_tools(core_banking),
        "loan_origination": _build_loan_origination_tools(loan_port, artifact_store),
        "security_sbom": _build_security_sbom_tools(security_port, enterprise_tools),
        "compliance_circulars": _build_compliance_circulars_tools(compliance_port),
        "enterprise_tools": _build_enterprise_tools(
            enterprise_tools, mailbox_port, approval_repo, pii_masker
        ),
    }
    return ToolBroker(
        servers=servers,
        policy_gate=policy_gate,
        pii_masker=pii_masker,
        audit_repo=audit_repo,
        event_bus=event_bus,
    )
