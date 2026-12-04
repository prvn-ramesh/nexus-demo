"""Recent specialist activity in this API process, without prompts or model output."""

from collections import Counter, deque
from contextvars import ContextVar
from datetime import UTC, datetime
from uuid import uuid4

current_specialist: ContextVar[tuple[str, str] | None] = ContextVar("specialist", default=None)


class RuntimeActivity:
    def __init__(self) -> None:
        self._events: deque[dict[str, str]] = deque(maxlen=160)
        self._active: Counter[str] = Counter()

    def record(self, source: str, message: str, correlation_id: str) -> None:
        self._events.appendleft(
            {
                "source": source,
                "message": message,
                "correlation_id": correlation_id,
                "time": datetime.now(UTC).isoformat(),
            }
        )

    def start(self, agent: str, correlation_id: str) -> str:
        run_id = correlation_id or str(uuid4())
        self._active[agent] += 1
        self.record(agent, "Run started", run_id)
        return run_id

    def finish(self, agent: str, outcome: str, run_id: str) -> None:
        self._active[agent] -= 1
        self.record(agent, outcome, run_id)

    def snapshot(self) -> dict:
        return {
            "active": {name: self._active[name] for name in ("Frank", "Louis", "Sarah", "Charlie")},
            "events": list(self._events),
        }


activity = RuntimeActivity()
