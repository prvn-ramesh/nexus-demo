from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AuthenticatedIdentity:
    """Authenticated caller identity produced by IIdentityProvider."""

    user_id: str
    roles: list[str] = field(default_factory=list)
    tenant_id: str | None = None
    auth_mode: str = "bearer"
