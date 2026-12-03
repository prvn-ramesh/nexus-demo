from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CharlieLimits:
    """Tool-call and token budget limits for CharlieAgent."""

    max_tool_calls: int = 8
    estimated_tokens: int = 4000
