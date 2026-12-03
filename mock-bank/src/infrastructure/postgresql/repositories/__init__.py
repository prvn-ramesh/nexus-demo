from infrastructure.postgresql.repositories.governance_repo import (
    PostgresApprovalRepository,
    PostgresAuditRepository,
)
from infrastructure.postgresql.repositories.los_repo import PostgresLoanRepository
from infrastructure.postgresql.repositories.mambu_repo import PostgresCoreBankingRepository
from infrastructure.postgresql.repositories.ops_repo import (
    PostgresComplianceRepository,
    PostgresEnterpriseToolsRepository,
    PostgresSecurityRepository,
)

__all__ = [
    "PostgresApprovalRepository",
    "PostgresAuditRepository",
    "PostgresComplianceRepository",
    "PostgresCoreBankingRepository",
    "PostgresEnterpriseToolsRepository",
    "PostgresLoanRepository",
    "PostgresSecurityRepository",
]
