from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from container.dependencies import get_identity_provider
from core.entities.auth import AuthenticatedIdentity
from core.interfaces.auth.i_identity_provider import (
    AuthenticationError,
    IIdentityProvider,
)


async def require_identity(
    identity_provider: Annotated[IIdentityProvider, Depends(get_identity_provider)],
    authorization: Annotated[str | None, Header()] = None,
    x_dev_role: Annotated[str | None, Header()] = None,
    x_dev_user: Annotated[str | None, Header()] = None,
) -> AuthenticatedIdentity:
    """Enforce fail-closed caller authentication on protected routes."""
    try:
        return await identity_provider.authenticate(
            authorization=authorization,
            dev_role=x_dev_role,
            dev_user=x_dev_user,
        )
    except AuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc


def require_roles(
    allowed_roles: frozenset[str],
    *,
    detail: str = "Insufficient role permissions.",
) -> Callable[[AuthenticatedIdentity], AuthenticatedIdentity]:
    """Build a FastAPI RBAC dependency enforcing that the caller holds an allowed role."""

    def _checker(
        identity: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    ) -> AuthenticatedIdentity:
        caller_roles = {role.strip().upper() for role in identity.roles if role.strip()}
        if not (caller_roles & allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=detail,
            )
        return identity

    return _checker
