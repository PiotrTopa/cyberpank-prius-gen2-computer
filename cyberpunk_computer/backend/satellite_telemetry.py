"""Generic BLE/Wi-Fi satellite telemetry ingress (docs/SATELLITES.md §5).

An authenticated BLE/Wi-Fi satellite payload with no per-device ingress
handler (the RS485-style handlers, e.g. the DRL rule) lands here:

* ``{"a":"status", ...}`` -> ``SatelliteNode.telemetry`` (the payload without
  its ``a`` key, sanitised) + ``telemetry_ts``. Any keys are accepted, so a
  new satellite needs no backend change to show its readings; the airmate
  heater satellite (``board, t, sp, th, h, fan, usb, mode, op, man, err, age,
  bfw, vin, llp, lls, btn, rst``) is one such payload.
  Keys in ``LATCHED_KEYS`` (``rst``, ``ver``, ``llp``, ``bfw``, ``ui``: sent
  only in the first status of a session; ``ui`` names the node's UI manifest,
  docs/SATELLITES.md §8) are carried over from the previous telemetry
  while later statuses leave them out.
* A non-zero integer ``btn`` in a status (button-event bitmask since the last
  status, e.g. airmate: 1 power, 2 purifier, 4 up, 8 down) is also dispatched
  as ``InputEventAction(device="satellite:<id>", event="btn", value=<mask>)``,
  which the backend re-broadcasts as an ``input`` event and rules can react to.
* ``{"a":"ack","cmd":"set","ok":false,"err":"…"}`` -> ``SatelliteNode.last_ack``
  (failures are also logged as warnings).

Everything else is ignored (logged at debug). RS485 satellites never reach
this module: their payloads go through the gateway ingress handlers as before.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from ..state.actions import Action, ActionSource, InputEventAction, UpdateSatelliteNodeAction

logger = logging.getLogger(__name__)

# Bounds so a chatty or broken satellite cannot bloat the 1 Hz state publish.
MAX_KEYS = 48
MAX_KEY_LEN = 32
MAX_STR_LEN = 128
MAX_NESTED_JSON = 512

# Keys of a status payload that are envelope/protocol, not readings.
_DROP_KEYS = frozenset({"a"})
# Sent once per session; kept in telemetry until a status carries a new value.
LATCHED_KEYS = ("rst", "ver", "llp", "bfw", "ui")   # sent once per session (airmate-sat >= 0.3; ui >= 0.4)


def _clean_value(value: Any) -> Any:
    """Return a JSON-safe, size-bounded copy of ``value`` (``...`` = drop)."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    if isinstance(value, str):
        return value[:MAX_STR_LEN]
    if isinstance(value, (list, dict)):
        try:
            if len(json.dumps(value, separators=(",", ":"))) <= MAX_NESTED_JSON:
                return value
        except (TypeError, ValueError):
            pass
        return ...
    return ...


def telemetry_from_status(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Telemetry dict from a satellite ``status`` payload.

    Drops the ``a`` key, non-string or over-long keys and values that are not
    JSON scalars or small lists/objects; keeps at most ``MAX_KEYS`` keys.
    Unknown keys are kept as they are (forward compatible).
    """
    out: Dict[str, Any] = {}
    for key, value in payload.items():
        if key in _DROP_KEYS or not isinstance(key, str) or not key or len(key) > MAX_KEY_LEN:
            continue
        clean = _clean_value(value)
        if clean is ...:
            continue
        out[key] = clean
        if len(out) >= MAX_KEYS:
            break
    return out


def ack_from_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """``last_ack`` dict from a satellite ``ack`` payload."""
    ack: Dict[str, Any] = {
        "cmd": str(payload.get("cmd", ""))[:MAX_KEY_LEN],
        "ok": bool(payload.get("ok", True)),
    }
    err = payload.get("err")
    if err is not None:
        ack["err"] = str(err)[:MAX_STR_LEN]
    return ack


def satellite_message_actions(sat_id: int, payload: Dict[str, Any],
                              source: ActionSource = ActionSource.GATEWAY) -> List[Action]:
    """Actions for one authenticated BLE/Wi-Fi satellite payload."""
    a: Optional[str] = payload.get("a") if isinstance(payload, dict) else None
    if a == "status":
        tel = telemetry_from_status(payload)
        out: List[Action] = [UpdateSatelliteNodeAction(sat_id, telemetry=tel,
                                                       telemetry_latch=LATCHED_KEYS,
                                                       source=source)]
        btn = tel.get("btn")
        if isinstance(btn, int) and not isinstance(btn, bool) and btn:
            out.append(InputEventAction(f"satellite:{sat_id}", "btn", btn, source=source))
        return out
    if a == "ack":
        ack = ack_from_payload(payload)
        if not ack["ok"]:
            logger.warning("Satellite %d: %s failed: %s", sat_id, ack["cmd"] or "command",
                           ack.get("err", "?"))
        return [UpdateSatelliteNodeAction(sat_id, ack=ack, source=source)]
    logger.debug("Satellite %d message ignored: %s", sat_id, payload)
    return []
