"""
Turn-signal intent from the raw turn-lamp levels.

No bus on this car carries the turn signals (docs/BEAN_SIGNALS.md §6,
2026-11-17 test): with IG on, left/right blinking changed no BEAN frame and
no broadcast CAN frame, and hazards with the car off did not even wake BEAN.
A source therefore has to report the raw lamp levels (a hard-wired tap of
the two lamp circuits, a satellite, or vision). This class turns those blink
levels into a steady driver intent that consumers (roadsense: which junction
arm / exit) can read without seeing the blink:

* ``vehicle.turn_lamp_left`` / ``turn_lamp_right``: raw lamp level as last
  reported (they blink); None = no source;
* ``vehicle.turn_signal``: ``"left"`` / ``"right"`` / ``"hazard"`` / None.
  A side stays signalled for :data:`HOLD_S` after its lamp was last lit, so
  neither the dark half of the blink nor one lost report drops it: the
  value is steady from the first flash until :data:`HOLD_S` after the last
  one. Both sides lit together
  (rising edges within :data:`PAIR_S`) = hazard; a left -> right change is
  not mistaken for hazards while the old side's hold runs out;
* ``vehicle.turn_signal_source``: who reported the lamps; None when no
  source has reported for :data:`STALE_S` (then everything is None:
  unknown, not "off").

Source on the car since 2026-12-09: the light satellite (RS485 id 106), whose
12 V sense inputs IN2 / IN4 tap the left / right lamp circuits
(:class:`LightSatelliteTurnSignals`). Measured there: 0.33 s lit, 0.34 s dark,
both inputs in one event for hazards, and about 1 change event in 15 lost on
the way to the host. A lost event makes one phase look 1.0 s long, which sets
:data:`HOLD_S` and :data:`LIT_MAX_S`.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ..state.actions import Action, SetPassiveSignalsAction

#: A side counts as signalled for this long after its lamp was last known
#: lit (the falling edge, or the last lit report). ECE R6/R48: 90 +- 30
#: flashes/min, so the dark phase is at most ~0.7 s (60/min, 30 % duty). On
#: the car the dark phase is 0.34 s and a lost "lit" event stretches it to
#: 1.01 s; 1.5 s bridges that with margin.
HOLD_S = 1.5
#: A "lit" level is trusted for this long without a new report. A flash lasts
#: 0.33 s here (at most ~0.7 s by ECE); a level that stays lit longer is a lost
#: "dark" event, so it must not hold the signal until the next status report.
LIT_MAX_S = 0.8
#: Both lamps switching on within this window = hazard (one flasher drives
#: both sides at once for hazards).
PAIR_S = 0.25
#: No lamp report for this long -> the whole signal is unknown (None).
STALE_S = 2.0


class TurnSignalTracker:
    def __init__(self, hold_s: float = HOLD_S, pair_s: float = PAIR_S,
                 stale_s: float = STALE_S, lit_max_s: float = LIT_MAX_S) -> None:
        self.hold_s = hold_s
        self.lit_max_s = lit_max_s
        self.pair_s = pair_s
        self.stale_s = stale_s
        self._lamp: Dict[str, Optional[bool]] = {"left": None, "right": None}
        self._lit_t: Dict[str, Optional[float]] = {"left": None, "right": None}
        self._rise_t: Dict[str, Optional[float]] = {"left": None, "right": None}
        self._seen: Optional[float] = None
        self._source: Optional[str] = None
        self._sent: Dict[str, Any] = {}

    # ── inputs ───────────────────────────────────────────────────────────
    def observe(self, left: Optional[bool], right: Optional[bool], t: float,
                source: str) -> List[Action]:
        """One report of the lamp levels at time ``t`` (monotonic s)."""
        for side, lit in (("left", left), ("right", right)):
            if lit is None:
                continue
            if lit:
                if not self._lamp[side]:
                    self._rise_t[side] = t
                self._lit_t[side] = t
            elif self._lamp[side]:
                # falling edge: lit until now, but no longer than a flash can
                # last (a late "dark" after a lost one must not re-signal)
                last = self._lit_t[side]
                self._lit_t[side] = t if last is None else min(t, last + self.lit_max_s)
            self._lamp[side] = bool(lit)
        self._seen = t
        self._source = source
        return self._emit(t)

    def tick(self, t: float) -> List[Action]:
        """Let holds run out and a silent source go stale."""
        return self._emit(t)

    # ── derived ──────────────────────────────────────────────────────────
    def _active(self, side: str, t: float) -> bool:
        lit = self._lit_t[side]
        if lit is None:
            return False
        return t - lit <= self.hold_s + (self.lit_max_s if self._lamp[side] else 0.0)

    def intent(self, t: float) -> Optional[str]:
        """``"left"`` / ``"right"`` / ``"hazard"`` / None at time ``t``."""
        if self._seen is None or t - self._seen > self.stale_s:
            return None
        left, right = self._active("left", t), self._active("right", t)
        if left and right:
            rl, rr = self._rise_t["left"], self._rise_t["right"]
            if rl is not None and rr is not None and abs(rl - rr) <= self.pair_s:
                return "hazard"
            # a side change: the newer side wins while the old hold runs out
            return "left" if (rl or 0.0) >= (rr or 0.0) else "right"
        if left:
            return "left"
        if right:
            return "right"
        return None

    def _emit(self, t: float) -> List[Action]:
        if self._seen is None or t - self._seen > self.stale_s:
            fields = {"turn_signal": None, "turn_lamp_left": None,
                      "turn_lamp_right": None, "turn_signal_source": None}
        else:
            fields = {"turn_signal": self.intent(t), "turn_lamp_left": self._lamp["left"],
                      "turn_lamp_right": self._lamp["right"], "turn_signal_source": self._source}
        changed = {k: v for k, v in fields.items() if k not in self._sent or self._sent[k] != v}
        if not changed:
            return []
        self._sent.update(changed)
        return [SetPassiveSignalsAction(vehicle=changed)]


#: The light satellite sends STATUS every 5 s; two missed ones = no source.
LIGHT_SATELLITE_STALE_S = 12.0
LIGHT_SATELLITE_SOURCE = "light_satellite"


class LightSatelliteTurnSignals:
    """Turn-lamp levels from the light satellite's 12 V sense inputs.

    The satellite (gateway repo ``satellites/light``) reports its four inputs
    as ``inputs`` in the 5 s STATUS and as ``{"evt":"INPUTS","val":[...]}`` on
    every change (50 ms debounce, ``true`` = 12 V = lamp lit). ``left_in`` /
    ``right_in`` are the 1-based input numbers of the two lamp circuits
    (car, 2026-12-09: IN2 = left, IN4 = right).
    """

    def __init__(self, left_in: int = 2, right_in: int = 4,
                 clock: Callable[[], float] = time.monotonic,
                 tracker: Optional[TurnSignalTracker] = None) -> None:
        if left_in == right_in or min(left_in, right_in) < 1:
            raise ValueError("left_in and right_in must be two different inputs >= 1")
        self.left_in = left_in
        self.right_in = right_in
        self._clock = clock
        self._tracker = tracker or TurnSignalTracker(stale_s=LIGHT_SATELLITE_STALE_S)
        self._lock = threading.Lock()

    def on_satellite(self, data: Any) -> List[Action]:
        """Ingress handler for the satellite's frames."""
        if not isinstance(data, dict):
            return []
        levels = data.get("val") if data.get("evt") == "INPUTS" else data.get("inputs")
        if not isinstance(levels, list) or len(levels) < max(self.left_in, self.right_in):
            return []
        left, right = levels[self.left_in - 1], levels[self.right_in - 1]
        if not isinstance(left, bool) or not isinstance(right, bool):
            return []
        with self._lock:
            return self._tracker.observe(left, right, self._clock(), LIGHT_SATELLITE_SOURCE)

    def tick(self) -> List[Action]:
        """Call often (>= 5 Hz): lets the hold run out and the source go stale."""
        with self._lock:
            return self._tracker.tick(self._clock())
