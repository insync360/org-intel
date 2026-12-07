"""The live trace (M8): each step of answering a question reports what it did, so a page can draw the route.

The pipeline calls `trace.emit("routed", route="sql")` and so on. `/ask` passes `NoTrace` (nothing happens);
`/ask/stream` passes a listener that sends each event to the browser at once. Same code answers both, so the
trace can never describe a different path from the one that produced the answer.

A listener is passed per question, never stored on the shared pipeline: two users asking at once can't mix traces.
"""

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

# The steps, in the order they can happen. Not every question passes every step.
UNDERSTOOD, REWRITTEN, ROUTED = "understood", "rewritten", "routed"
SQL_WRITTEN, GUARDED, ROWS_FOUND = "sql_written", "guarded", "rows_found"
FALLBACK, PASSAGES_FOUND, RERANKED = "fallback", "passages_found", "reranked"
ANSWERED, DECLINED, ERROR = "answered", "declined", "error"
SUGGESTED = "suggested"  # M12: after the final step, follow-up questions for the chips (only when asked for)
FINAL_STEPS = (ANSWERED, DECLINED, ERROR)


class TraceListener(Protocol):
    def emit(self, step: str, **detail: Any) -> None: ...


class NoTrace:
    """Used by /ask: the steps report, nobody listens."""

    def emit(self, step: str, **detail: Any) -> None:
        return None


@dataclass
class TraceEvent:
    step: str
    detail: dict[str, Any]
    elapsed_ms: int  # since the question arrived

    def to_dict(self) -> dict[str, Any]:
        return {"step": self.step, "elapsed_ms": self.elapsed_ms, **self.detail}


@dataclass
class CallbackTrace:
    """Calls `send` with each event as it happens (the stream uses this). `RecordingTrace` keeps them instead."""

    send: Callable[[TraceEvent], None]
    started: float = field(default_factory=time.perf_counter)

    def emit(self, step: str, **detail: Any) -> None:
        self.send(TraceEvent(step, detail, round((time.perf_counter() - self.started) * 1000)))


class RecordingTrace(CallbackTrace):
    """Keeps every event in a list (tests, and anywhere the whole trace is wanted at the end)."""

    def __init__(self) -> None:
        self.events: list[TraceEvent] = []
        super().__init__(self.events.append)

    @property
    def steps(self) -> list[str]:
        return [e.step for e in self.events]

    def last(self, step: str) -> dict[str, Any]:
        return next(e.detail for e in reversed(self.events) if e.step == step)
