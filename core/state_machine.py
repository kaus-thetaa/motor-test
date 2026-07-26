from __future__ import annotations
import time
from enum import Enum, auto
from typing import Callable, List, Optional


class State(Enum):
    SAFE     = auto()
    ARMED    = auto()
    BURN     = auto()
    COMPLETE = auto()


class StateMachine:
    def __init__(self, expected_burn_s: float = 20.0):
        self._state = State.SAFE
        self._expected_burn_s = expected_burn_s
        self._burn_start: Optional[float] = None
        self._callbacks: List[Callable[[State, State], None]] = []

    @property
    def state(self) -> State:
        return self._state

    @property
    def burn_elapsed(self) -> float:
        return time.time() - self._burn_start if self._burn_start else 0.0

    @property
    def burn_progress(self) -> float:
        return min(1.0, self.burn_elapsed / self._expected_burn_s) if self._burn_start else 0.0

    def on_change(self, cb: Callable[[State, State], None]):
        self._callbacks.append(cb)

    def arm(self) -> bool:
        if self._state != State.SAFE:
            return False
        self._transition(State.ARMED)
        return True

    def launch(self) -> bool:
        if self._state != State.ARMED:
            return False
        self._burn_start = time.time()
        self._transition(State.BURN)
        return True

    def safe(self) -> bool:
        if self._state == State.SAFE:
            return False
        self._burn_start = None
        self._transition(State.SAFE)
        return True

    def complete(self) -> bool:
        if self._state != State.BURN:
            return False
        self._transition(State.COMPLETE)
        return True

    def reset(self) -> bool:
        if self._state != State.COMPLETE:
            return False
        self._burn_start = None
        self._transition(State.SAFE)
        return True

    def _transition(self, to: State):
        prev = self._state
        self._state = to
        for cb in self._callbacks:
            try:
                cb(prev, to)
            except Exception:
                pass
