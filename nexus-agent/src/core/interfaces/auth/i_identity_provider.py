from abc import ABC, abstractmethod

from core.entities.auth import AuthenticatedIdentity


class AuthenticationError(Exception):
    """Raised when caller authentication fails (fail-closed)."""


class IIdentityProvider(ABC):
    """Port for validating caller credentials into an AuthenticatedIdentity."""

    @abstractmethod
    async def authenticate(
        self,
        *,
        authorization: str | None,
        dev_role: str | None = None,
        dev_user: str | None = None,
    ) -> AuthenticatedIdentity:
        """Authenticate an incoming request or raise AuthenticationError."""
