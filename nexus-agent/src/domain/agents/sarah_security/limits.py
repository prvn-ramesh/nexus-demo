from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SarahLimits:
    """Tool-call and token budget limits for SarahAgent."""

    max_tool_calls: int = 8
    estimated_tokens: int = 4000
