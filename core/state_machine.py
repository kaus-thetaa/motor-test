"""
core/state_machine.py
─────────────────────
Two-state interlock:  DISARMED → ARMED → LAUNCH (BURN → COMPLETE)

Exact interactions required at each transition
───────────────────────────────────────────────
DISARMED → ARMED
  User must:
    1. Click the physical-style ARM toggle (not a button — a toggle widget
       that stays in position, so an accidental brush won't fire it).
    2. A modal confirmation dialog appears: "Arm the system? This enables the
       LAUNCH control."  User must click "CONFIRM ARM" — a non-default button
       so pressing Enter doesn't accidentally confirm.
  Why this resists accidents: two distinct physical interactions on separate
  widgets, plus an explicit confirmation step. A single misclick cannot arm.

ARMED → LAUNCH (then automatically → BURN)
  User must:
    1. Press AND HOLD the LAUNCH button for 1.5 seconds (hold-to-fire).
       A progress indicator fills while held — releasing early cancels.
    2. On hold completion, a final 1-second countdown overlay renders.
       No further action required; it fires automatically after countdown.
  Why this resists accidents: requires sustained intentional pressure (not a
  tap), plus a visual countdown that makes the action impossible to miss.

ANYWHERE → DISARMED (ABORT)
  Single prominent ABORT button OR keyboard shortcut Escape.
  No confirmation dialog — speed matters for a live motor abort.
  Logs the abort with timestamp.

BURN → COMPLETE
  Automatic after expected_burn_duration_s (from config) + tail-off period,
  OR manual early ABORT.

COMPLETE → DISARMED
  Single click "RESET FOR NEXT TEST" button.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Callable, List, Optional


class State(Enum):
    DISARMED = auto()
    ARMED = auto()
    BURN = auto()
    COMPLETE = auto()


@dataclass
class StateTransition:
    from_state: State
    to_state: State
    timestamp: float
    triggered_by: str      # "ui" | "auto" | "abort" | "reset"
    operator: str = "operator"


class StateMachine:
    def __init__(self, expected_burn_s: float = 5.0):
        self._state = State.DISARMED
        self._expected_burn_s = expected_burn_s
        self._burn_start: Optional[float] = None
        self._history: List[StateTransition] = []
        self._callbacks: List[Callable[[State, State], None]] = []

    # ── Public API ───────────────────────────────────────────────

    @property
    def state(self) -> State:
        return self._state

    @property
    def burn_elapsed(self) -> float:
        if self._burn_start is None:
            return 0.0
        return time.time() - self._burn_start

    @property
    def burn_progress(self) -> float:
        """0.0 – 1.0 progress through expected burn."""
        if self._burn_start is None:
            return 0.0
        return min(1.0, self.burn_elapsed / self._expected_burn_s)

    @property
    def history(self) -> List[StateTransition]:
        return list(self._history)

    def on_state_change(self, cb: Callable[[State, State], None]) -> None:
        self._callbacks.append(cb)

    # ── Transitions ──────────────────────────────────────────────

    def arm(self) -> bool:
        """DISARMED → ARMED.  Returns True if transition succeeded."""
        if self._state != State.DISARMED:
            return False
        self._transition(State.ARMED, "ui")
        return True

    def launch(self) -> bool:
        """ARMED → BURN.  Returns True if transition succeeded."""
        if self._state != State.ARMED:
            return False
        self._burn_start = time.time()
        self._transition(State.BURN, "ui")
        return True

    def abort(self) -> bool:
        """Any state → DISARMED immediately."""
        if self._state == State.DISARMED:
            return False
        prev = self._state
        self._burn_start = None
        self._transition(State.DISARMED, "abort")
        return True

    def complete(self) -> bool:
        """BURN → COMPLETE (called automatically by GUI timer)."""
        if self._state != State.BURN:
            return False
        self._transition(State.COMPLETE, "auto")
        return True

    def reset(self) -> bool:
        """COMPLETE → DISARMED."""
        if self._state != State.COMPLETE:
            return False
        self._burn_start = None
        self._transition(State.DISARMED, "reset")
        return True

    # ── Internal ─────────────────────────────────────────────────

    def _transition(self, to: State, triggered_by: str) -> None:
        from_state = self._state
        self._state = to
        tr = StateTransition(
            from_state=from_state,
            to_state=to,
            timestamp=time.time(),
            triggered_by=triggered_by,
        )
        self._history.append(tr)
        for cb in self._callbacks:
            try:
                cb(from_state, to)
            except Exception:
                pass

    def export_log(self) -> List[dict]:
        return [
            {
                "timestamp": tr.timestamp,
                "from": tr.from_state.name,
                "to": tr.to_state.name,
                "triggered_by": tr.triggered_by,
            }
            for tr in self._history
        ]
