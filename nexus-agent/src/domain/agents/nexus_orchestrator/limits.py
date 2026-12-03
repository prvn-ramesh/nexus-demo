from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class NexusLimits:
    """Tool-call and token budget limits for NexusOrchestrator."""

    max_tool_calls: int = 8
    estimated_tokens: int = 6000
