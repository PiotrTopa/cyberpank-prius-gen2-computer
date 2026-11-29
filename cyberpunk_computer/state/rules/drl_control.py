"""
DRL control — drive the daytime running lights on the light satellite (106).

Policy (owner, 2026-11-26): the DRL relay (default relay 1 of satellite 106)
is ON only while

    * the gear is not PARK, and
    * no other exterior lamp is on: parking/tail, low beam, high beam, front fog
      (``dynamics.headlight_state == "OFF"`` and every lamp flag False).

Desired-vs-reported loop: the satellite broadcasts STATUS every 5 s with
``"relay": [r1, r2, r3, r4]`` (and answers ``RELAY`` with an ack). The rule
keeps the last reported relay state (fed by :meth:`DrlControlRule.on_satellite`,
registered as the ingress handler for device 106) and sends
``{"cmd":"RELAY","ch":N,"val":desired}`` whenever the two disagree, at most
once per ``resend_s``. That also re-applies the state after a satellite reboot
(relays boot released) or a lost command. Nothing is sent while the satellite
is offline; its next STATUS triggers the send.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, List, Optional, Set

from ..store import Store, StateSlice
from ..app_state import AppState, GearPosition
from .engine import StateRule, RulePriority

logger = logging.getLogger(__name__)

DRL_DEVICE_ID = 106


def drl_wanted(state: AppState) -> bool:
    """True when the DRL should be lit (see module docstring)."""
    if state.vehicle.gear == GearPosition.PARK:
        return False
    d = state.dynamics
    lamps_on = (d.headlight_state != "OFF" or d.parking_lights or d.low_beam
                or d.high_beam or d.fog_front)
    return not lamps_on


class DrlControlRule(StateRule):
    """Keep satellite 106's DRL relay equal to :func:`drl_wanted`."""

    def __init__(
        self,
        send: Callable[[dict], None],
        relay_ch: int = 1,
        device_id: int = DRL_DEVICE_ID,
        resend_s: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self._send = send
        self._ch = int(relay_ch)
        self._dev = int(device_id)
        self._resend_s = float(resend_s)
        self._clock = clock
        self._reported: Optional[bool] = None
        self._last_sent: Optional[bool] = None
        self._last_sent_at = float("-inf")
        self._store: Optional[Store] = None

    @property
    def name(self) -> str:
        return "drl_control"

    @property
    def watches(self) -> Set[StateSlice]:
        return {StateSlice.VEHICLE, StateSlice.DYNAMICS, StateSlice.SATELLITES}

    @property
    def priority(self) -> RulePriority:
        return RulePriority.NORMAL

    # ── satellite feedback (ingress handler for device 106) ─────────────────

    def on_satellite(self, data: dict) -> List:
        """Ingress handler: track the reported relay state, then reconcile."""
        if isinstance(data, dict):
            relays = data.get("relay")
            if isinstance(relays, list) and len(relays) >= self._ch:
                self._reported = bool(relays[self._ch - 1])
            elif data.get("cmd") == "RELAY" and data.get("res") == "OK" \
                    and data.get("ch") == self._ch:
                self._reported = bool(data.get("val"))
            elif data.get("cmd") == "STOP":
                self._reported = False
        if self._store is not None:
            self._reconcile(self._store.state)
        return []

    # ── rule ─────────────────────────────────────────────────────────────────

    def evaluate(self, old_state: Optional[AppState], new_state: AppState,
                 store: Store) -> None:
        self._store = store
        self._reconcile(new_state)

    def _reconcile(self, state: AppState) -> None:
        node = state.satellites.nodes.get(self._dev)
        if node is None or not node.online:
            self._reported = None          # unknown until the next STATUS
            return
        want = drl_wanted(state)
        if self._reported == want:
            return
        now = self._clock()
        if self._last_sent == want and (now - self._last_sent_at) < self._resend_s:
            return
        if self._last_sent != want:
            d = state.dynamics
            logger.info("DRL relay ch%d -> %s (gear=%s, lamps=%s park=%s low=%s high=%s fog=%s)",
                        self._ch, "ON" if want else "OFF", state.vehicle.gear.name,
                        d.headlight_state, d.parking_lights, d.low_beam, d.high_beam,
                        d.fog_front)
        self._last_sent, self._last_sent_at = want, now
        try:
            self._send({"cmd": "RELAY", "ch": self._ch, "val": want})
        except Exception:
            logger.exception("DRL relay send failed")
