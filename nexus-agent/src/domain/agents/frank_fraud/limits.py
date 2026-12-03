from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FrankLimits:
    """Tool-call and token budget limits for FrankAgent."""

    max_tool_calls: int = 8
    estimated_tokens: int = 4000
