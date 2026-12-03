from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LouisLimits:
    """Tool-call and token budget limits for LouisAgent."""

    max_tool_calls: int = 10
    estimated_tokens: int = 5000
