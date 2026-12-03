import base64
import hmac
import json
import time

from core.entities.auth import AuthenticatedIdentity
from core.interfaces.auth.i_identity_provider import (
    AuthenticationError,
    IIdentityProvider,
)


def _decode_jwt_payload(token: str) -> dict[str, object]:
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthenticationError("Malformed bearer JWT.")
    payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Invalid bearer JWT payload.") from exc
    if not isinstance(data, dict):
        raise AuthenticationError("Invalid bearer JWT claims.")
    return data


class IdentityProvider(IIdentityProvider):
    """Fail-closed bearer authentication with explicit DEV_AUTH_BYPASS support."""

    def __init__(
        self,
        *,
        dev_auth_bypass: bool = False,
        api_auth_token: str | None = None,
        entra_tenant_id: str | None = None,
        entra_client_id: str | None = None,
    ) -> None:
        self._dev_auth_bypass = dev_auth_bypass
        self._api_auth_token = (api_auth_token or "").strip() or None
        self._entra_tenant_id = (entra_tenant_id or "").strip() or None
        self._entra_client_id = (entra_client_id or "").strip() or None

    async def authenticate(
        self,
        *,
        authorization: str | None,
        dev_role: str | None = None,
        dev_user: str | None = None,
    ) -> AuthenticatedIdentity:
        if self._dev_auth_bypass:
            roles = [
                r.strip() for r in (dev_role or "SOC_ANALYST").split(",") if r.strip()
            ] or ["SOC_ANALYST"]
            return AuthenticatedIdentity(
                user_id=(dev_user or "dev-operator").strip() or "dev-operator",
                roles=roles,
                tenant_id=self._entra_tenant_id,
                auth_mode="dev_bypass",
            )

        if not authorization or not authorization.startswith("Bearer "):
            raise AuthenticationError("Missing or invalid Authorization Bearer header.")

        token = authorization.removeprefix("Bearer ").strip()
        if not token:
            raise AuthenticationError("Empty Bearer token.")

        if self._api_auth_token and hmac.compare_digest(token, self._api_auth_token):
            return AuthenticatedIdentity(
                user_id="service-caller",
                roles=["SERVICE"],
                tenant_id=self._entra_tenant_id,
                auth_mode="bearer_token",
            )

        if self._entra_tenant_id and self._entra_client_id:
            claims = _decode_jwt_payload(token)
            exp = claims.get("exp")
            if not isinstance(exp, (int, float)) or exp <= time.time():
                raise AuthenticationError("Bearer token is expired or missing 'exp'.")
            if claims.get("tid") != self._entra_tenant_id:
                raise AuthenticationError("Token tenant mismatch.")
            if claims.get("aud") != self._entra_client_id:
                raise AuthenticationError("Token audience mismatch.")
            sub = str(claims.get("sub") or "").strip()
            if not sub:
                raise AuthenticationError("Token missing subject claim.")
            raw_roles = claims.get("roles")
            roles = [str(r) for r in raw_roles] if isinstance(raw_roles, list) else ["USER"]
            return AuthenticatedIdentity(
                user_id=sub,
                roles=roles,
                tenant_id=self._entra_tenant_id,
                auth_mode="entra_jwt",
            )

        raise AuthenticationError("Invalid or unverified Bearer token.")
