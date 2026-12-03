import re
from typing import Any

from pydantic import BaseModel

from core.interfaces.governance.i_governance import IPiiMasker

_EMAIL_RE = re.compile(
    r"\b([A-Za-z0-9._%+-])([A-Za-z0-9._%+-]*)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b"
)
_CARD16_RE = re.compile(r"(?<![0-9a-fA-F-])(\d{4})-(\d{4})-(\d{4})-(\d{4})(?![0-9a-fA-F-])")
_PHILSYS_RE = re.compile(
    r"(?<![0-9a-fA-F-])(PSN-)?(\d{4})[-\s](\d{4})[-\s](\d{4})(?![0-9a-fA-F-])"
)
_TIN_RE = re.compile(
    r"(?<![0-9a-fA-F-])\d{3}-\d{3}-(\d{3})(?:-(\d{3}))?(?![0-9a-fA-F-])"
)
_SSS_RE = re.compile(r"(?<![0-9a-fA-F-])\d{2}-\d{7}-(\d)(?![0-9a-fA-F-])")
_MOBILE_PH_RE = re.compile(
    r"(?<![0-9a-fA-F-])(?:\+63[\s-]?9\d{2}[\s-]?\d{3}[\s-]?\d{4}|09\d{2}[\s-]?\d{3}[\s-]?\d{4})(?![0-9a-fA-F-])"
)
_LONG_ACCT_RE = re.compile(r"(?<![0-9a-fA-F-])(\d{10,16})(?![0-9a-fA-F-])")


def _mask_mobile(match: re.Match[str]) -> str:
    raw = match.group(0)
    digits = re.sub(r"\D", "", raw)
    last4 = digits[-4:]
    if raw.startswith("+63"):
        return f"+63*******{last4}"
    return f"09*******{last4}"


def _mask_tin(match: re.Match[str]) -> str:
    g1, g2 = match.group(1), match.group(2)
    if g2 is not None:
        return f"***-***-***-{g2}"
    return f"***-***-{g1}"


def _mask_long_acct(match: re.Match[str]) -> str:
    digits = match.group(1)
    return ("*" * (len(digits) - 4)) + digits[-4:]


class PiiMasker(IPiiMasker):
    """RA 10173 PII masker for Philippine identifiers, phones, emails, and account numbers."""

    def mask_text(self, text: str) -> str:
        if not text:
            return text
        masked = _EMAIL_RE.sub(lambda m: f"{m.group(1)}***@{m.group(3)}", text)
        masked = _CARD16_RE.sub(lambda m: f"****-****-****-{m.group(4)}", masked)
        masked = _PHILSYS_RE.sub(
            lambda m: f"{m.group(1) or ''}****-****-{m.group(4)}", masked
        )
        masked = _TIN_RE.sub(_mask_tin, masked)
        masked = _SSS_RE.sub(lambda m: f"**-*******-{m.group(1)}", masked)
        masked = _MOBILE_PH_RE.sub(_mask_mobile, masked)
        masked = _LONG_ACCT_RE.sub(_mask_long_acct, masked)
        return masked

    def mask_payload(self, payload: Any) -> Any:
        if isinstance(payload, str):
            return self.mask_text(payload)
        if isinstance(payload, BaseModel):
            return self.mask_payload(payload.model_dump())
        if isinstance(payload, dict):
            return {key: self.mask_payload(val) for key, val in payload.items()}
        if isinstance(payload, list):
            return [self.mask_payload(item) for item in payload]
        if isinstance(payload, tuple):
            return tuple(self.mask_payload(item) for item in payload)
        return payload
