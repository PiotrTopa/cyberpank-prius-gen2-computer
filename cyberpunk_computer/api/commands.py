"""
Command registry — maps network command names (used by the Android app and any
REST client) onto the engine's existing Action objects.

Every command builder validates its parameters and raises :class:`CommandError`
on bad input (the API layer turns that into HTTP 400) or :class:`UnknownCommand`
for an unrecognized name (HTTP 404). Built actions use ``ActionSource.UI`` so the
egress middleware forwards them to the vehicle, exactly like a touch on the
pygame UI would.

NOTE: climate commands (``set_climate``, ``climate_button`` / ``climate_*``)
reach the car as verified AVC-LAN touch-button presses (egress ->
comm.avc.ClimateRemote). Ready/start only drive the twin's state; physical
remote-start interlocks are intentionally NOT wired here yet.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

from ..state.actions import (
    Action,
    ActionSource,
    BatchAction,
    SetACAction,
    SetAirDirectionAction,
    SetAutoModeAction,
    SetBalanceAction,
    SetBassAction,
    SetFaderAction,
    SetFanSpeedAction,
    SetMidAction,
    SetMuteAction,
    SetReadyModeAction,
    SetRecirculationAction,
    SetTargetTempAction,
    SetTrebleAction,
    SetVolumeAction,
)


class CommandError(ValueError):
    """Invalid parameters for a known command (-> HTTP 400)."""


class UnknownCommand(KeyError):
    """No command registered under the requested name (-> HTTP 404)."""


CommandBuilder = Callable[[Dict[str, Any]], Action]


# ── parameter helpers ────────────────────────────────────────────────────────

def _require(params: Dict[str, Any], key: str) -> Any:
    if key not in params or params[key] is None:
        raise CommandError(f"missing required parameter '{key}'")
    return params[key]


def _as_bool(value: Any, key: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.lower() in ("true", "false", "0", "1"):
        return value.lower() in ("true", "1")
    raise CommandError(f"parameter '{key}' must be a boolean")


def _as_int(value: Any, key: str, lo: int, hi: int) -> int:
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        raise CommandError(f"parameter '{key}' must be an integer")
    if not lo <= ivalue <= hi:
        raise CommandError(f"parameter '{key}' must be between {lo} and {hi}")
    return ivalue


def _as_float(value: Any, key: str, lo: float, hi: float) -> float:
    try:
        fvalue = float(value)
    except (TypeError, ValueError):
        raise CommandError(f"parameter '{key}' must be a number")
    if not lo <= fvalue <= hi:
        raise CommandError(f"parameter '{key}' must be between {lo} and {hi}")
    return fvalue


# ── command builders ─────────────────────────────────────────────────────────

def _build_set_volume(params: Dict[str, Any]) -> Action:
    volume = _as_int(_require(params, "value"), "value", 0, 63)
    return SetVolumeAction(volume, source=ActionSource.UI)


def _build_set_mute(params: Dict[str, Any]) -> Action:
    return SetMuteAction(_as_bool(_require(params, "muted"), "muted"), source=ActionSource.UI)


def _build_set_tone(params: Dict[str, Any]) -> Action:
    actions: List[Action] = []
    if params.get("bass") is not None:
        actions.append(SetBassAction(_as_int(params["bass"], "bass", -5, 5), source=ActionSource.UI))
    if params.get("mid") is not None:
        actions.append(SetMidAction(_as_int(params["mid"], "mid", -5, 5), source=ActionSource.UI))
    if params.get("treble") is not None:
        actions.append(SetTrebleAction(_as_int(params["treble"], "treble", -5, 5), source=ActionSource.UI))
    if params.get("balance") is not None:
        actions.append(SetBalanceAction(_as_int(params["balance"], "balance", -7, 7), source=ActionSource.UI))
    if params.get("fader") is not None:
        actions.append(SetFaderAction(_as_int(params["fader"], "fader", -7, 7), source=ActionSource.UI))
    if not actions:
        raise CommandError("set_tone needs at least one of: bass, mid, treble, balance, fader")
    return actions[0] if len(actions) == 1 else BatchAction(actions, source=ActionSource.UI)


def _build_set_climate(params: Dict[str, Any]) -> Action:
    actions: List[Action] = []
    if "ac" in params and params["ac"] is not None:
        actions.append(SetACAction(_as_bool(params["ac"], "ac"), source=ActionSource.UI))
    if "auto" in params and params["auto"] is not None:
        actions.append(SetAutoModeAction(_as_bool(params["auto"], "auto"), source=ActionSource.UI))
    if "target_temp" in params and params["target_temp"] is not None:
        actions.append(
            SetTargetTempAction(_as_float(params["target_temp"], "target_temp", 18.0, 28.0), source=ActionSource.UI)
        )
    if "fan" in params and params["fan"] is not None:
        actions.append(SetFanSpeedAction(_as_int(params["fan"], "fan", 0, 7), source=ActionSource.UI))
    if "recirculation" in params and params["recirculation"] is not None:
        actions.append(
            SetRecirculationAction(_as_bool(params["recirculation"], "recirculation"), source=ActionSource.UI)
        )
    if "air_direction" in params and params["air_direction"] is not None:
        actions.append(
            SetAirDirectionAction(_as_int(params["air_direction"], "air_direction", 0, 3), source=ActionSource.UI)
        )
    if not actions:
        raise CommandError(
            "set_climate needs at least one of: ac, auto, target_temp, fan, recirculation, air_direction"
        )
    if len(actions) == 1:
        return actions[0]
    return BatchAction(actions, source=ActionSource.UI)


def _build_climate_on(params: Dict[str, Any]) -> Action:
    return SetACAction(True, source=ActionSource.UI)


def _build_climate_off(params: Dict[str, Any]) -> Action:
    return SetACAction(False, source=ActionSource.UI)


def _build_set_ready(params: Dict[str, Any]) -> Action:
    return SetReadyModeAction(_as_bool(_require(params, "on"), "on"), source=ActionSource.UI)


def _build_start(params: Dict[str, Any]) -> Action:
    # Remote start request: drives the twin into READY. Physical interlocks and
    # the real ignition sequence are handled by egress/powerbox (TODO).
    return SetReadyModeAction(True, source=ActionSource.UI)


def _build_stop(params: Dict[str, Any]) -> Action:
    return SetReadyModeAction(False, source=ActionSource.UI)


def _build_powerbox_button(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxButtonAction
    poco = _as_int(params.get("poco", 1), "poco", 1, 2)
    ms = _as_int(params.get("ms", 6000), "ms", 100, 40000)
    return PowerboxButtonAction(poco, ms, source=ActionSource.UI)


def _build_set_relay(params: Dict[str, Any]) -> Action:
    from ..state.actions import SetRelayAction
    from ..state.app_state import RELAY_CH_RESTART
    ch = _as_int(_require(params, "channel"), "channel", 1, 8)
    if ch == RELAY_CH_RESTART:
        raise CommandError(
            "channel %d is the powerbox's own restart relay, not a load; "
            "use powerbox_hard_restart" % ch)
    on = _as_bool(_require(params, "on"), "on")
    return SetRelayAction(ch, on, source=ActionSource.UI)


def _build_roadsense_mode(params: Dict[str, Any]) -> Action:
    from ..state.actions import RoadsenseModeAction
    mode = str(_require(params, "mode")).strip().lower()
    if mode not in ("auto", "on", "off"):
        raise CommandError("'mode' must be one of auto, on, off")
    return RoadsenseModeAction(mode, source=ActionSource.UI)


def _build_poco2_mode(params: Dict[str, Any]) -> Action:
    from ..state.actions import Poco2ModeAction
    mode = str(_require(params, "mode")).strip().lower()
    if mode not in ("auto", "on", "off"):
        raise CommandError("'mode' must be one of auto, on, off")
    return Poco2ModeAction(mode, source=ActionSource.UI)


def _build_poco2_restart(params: Dict[str, Any]) -> Action:
    from ..state.actions import Poco2RestartAction
    return Poco2RestartAction(_as_bool(params.get("force", False), "force"),
                              source=ActionSource.UI)


def _build_mfd_hold(params: Dict[str, Any]) -> Action:
    from ..state.actions import MfdHoldAction
    return MfdHoldAction(_as_bool(_require(params, "on"), "on"), source=ActionSource.UI)


def _build_headunit_volume(params: Dict[str, Any]) -> Action:
    from ..state.actions import HeadunitCommandAction
    has_level = params.get("level") is not None
    has_delta = params.get("delta") is not None
    if has_level == has_delta:
        raise CommandError("give exactly one of 'level' or 'delta'")
    if has_level:
        return HeadunitCommandAction("volume", {"level": _as_int(params["level"], "level", 0, 63)})
    return HeadunitCommandAction("volume", {"delta": _as_int(params["delta"], "delta", -63, 63)})


def _build_headunit_mute(params: Dict[str, Any]) -> Action:
    from ..state.actions import HeadunitCommandAction
    on = _require(params, "on")
    if isinstance(on, str) and on.strip().lower() == "toggle":
        return HeadunitCommandAction("mute", {"on": "toggle"})
    return HeadunitCommandAction("mute", {"on": _as_bool(on, "on")})


def _build_headunit_media(params: Dict[str, Any]) -> Action:
    from ..backend.headunit import MEDIA_KEYS
    from ..state.actions import HeadunitCommandAction
    key = str(_require(params, "key")).strip().lower()
    if key not in MEDIA_KEYS:
        raise CommandError("'key' must be one of %s" % ", ".join(MEDIA_KEYS))
    return HeadunitCommandAction("media", {"key": key})


def _build_headunit_alert(params: Dict[str, Any]) -> Action:
    from ..backend.headunit import PRESETS, alert_cmd
    from ..state.actions import HeadunitCommandAction
    allowed = {"tone", "say", "lang", "gain", "sound", "id"}
    unknown = [k for k in params if k not in allowed]
    if unknown:
        raise CommandError("unknown parameter(s): %s" % ", ".join(unknown))
    p: Dict[str, Any] = {}
    sound = params.get("sound")
    if sound is not None:
        if sound not in PRESETS:
            raise CommandError("'sound' must be one of %s" % ", ".join(PRESETS))
        p["tone"] = PRESETS[sound]["tone"]
        p["gain"] = PRESETS[sound].get("gain")
    if params.get("tone") is not None:
        p["tone"] = str(params["tone"])
    for k in ("say", "lang"):
        if params.get(k) is not None:
            p[k] = str(params[k])
    if params.get("gain") is not None:
        try:
            p["gain"] = float(params["gain"])
        except (TypeError, ValueError):
            raise CommandError("'gain' must be a number 0..1")
    if params.get("id") is not None:
        p["alert_id"] = str(params["id"])
    try:
        alert_cmd(**p)
    except ValueError as exc:
        raise CommandError(str(exc))
    return HeadunitCommandAction("alert", p)


def _build_headunit_alert_stop(params: Dict[str, Any]) -> Action:
    from ..state.actions import HeadunitCommandAction
    return HeadunitCommandAction("alert_stop", {})


def _build_roadsense_restart(params: Dict[str, Any]) -> Action:
    from ..state.actions import RoadsenseRestartAction
    return RoadsenseRestartAction(source=ActionSource.UI)


def _build_powerbox_hard_restart(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxHardRestartAction
    return PowerboxHardRestartAction(source=ActionSource.UI)


def _build_powerbox_bean(params: Dict[str, Any]) -> Action:
    from ..io.powerbox import validate_bean_params
    from ..state.actions import PowerboxBeanAction
    op = str(_require(params, "op")).strip().lower()
    fields = {k: v for k, v in params.items() if k != "op"}
    try:
        fields = validate_bean_params(op, fields)
    except ValueError as exc:
        raise CommandError(str(exc))
    return PowerboxBeanAction(op, fields, source=ActionSource.UI)


def _build_powerbox_acc_sim(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxAccSimAction
    on = params.get("on")
    if on is not None and not (isinstance(on, str) and on.strip().lower() in ("null", "none", "")):
        on = _as_bool(on, "on")
    else:
        on = None
    return PowerboxAccSimAction(on, source=ActionSource.UI)


def _build_powerbox_bean_rx(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxBeanRxAction
    keys = [k for k in ("on", "op", "raw") if params.get(k) is not None]
    if len(keys) != 1:
        raise CommandError("give exactly one of 'on', 'op' or 'raw'")
    if keys[0] == "on":
        return PowerboxBeanRxAction(on=_as_bool(params["on"], "on"), source=ActionSource.UI)
    if keys[0] == "op":
        op = str(params["op"]).strip().lower()
        if op != "stats":
            raise CommandError("'op' must be 'stats'")
        return PowerboxBeanRxAction(op=op, source=ActionSource.UI)
    return PowerboxBeanRxAction(raw=_as_int(params["raw"], "raw", 1, 512), source=ActionSource.UI)


def _build_powerbox_bean_tx_enable(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxBeanTxEnableAction
    return PowerboxBeanTxEnableAction(_as_bool(_require(params, "on"), "on"),
                                      source=ActionSource.UI)


def _build_powerbox_bean_tx(params: Dict[str, Any]) -> Action:
    from ..io.powerbox import validate_bean_tx_params
    from ..state.actions import PowerboxBeanTxAction
    op = str(_require(params, "op")).strip().lower()
    fields = {k: v for k, v in params.items() if k != "op"}
    try:
        fields = validate_bean_tx_params(op, fields)
    except ValueError as exc:
        raise CommandError(str(exc))
    return PowerboxBeanTxAction(op, fields, source=ActionSource.UI)


def _build_bean_wake(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxBeanWakeAction
    retries = params.get("retries", 2)
    try:
        retries = int(retries)
    except (TypeError, ValueError):
        raise CommandError("'retries' must be an int 0..3")
    if not 0 <= retries <= 3:
        raise CommandError("'retries' must be 0..3")
    return PowerboxBeanWakeAction(retries, source=ActionSource.UI)


def _build_bean_capture(params: Dict[str, Any]) -> Action:
    import re
    from ..state.actions import BeanCaptureAction
    on = _as_bool(_require(params, "on"), "on")
    name = str(params.get("name") or "").strip()
    if len(name) > 40 or (name and not re.fullmatch(r"[A-Za-z0-9 _.-]+", name)):
        raise CommandError("'name' must be up to 40 chars of letters, digits, space, _ . -")
    return BeanCaptureAction(on, name, source=ActionSource.UI)


def _build_bean_mark(params: Dict[str, Any]) -> Action:
    from ..state.actions import BeanMarkAction
    text = str(_require(params, "text")).strip()
    if not text or len(text) > 200:
        raise CommandError("'text' must be 1..200 characters")
    return BeanMarkAction(text, source=ActionSource.UI)


def _build_input_event(params: Dict[str, Any]) -> Action:
    from ..state.actions import InputEventAction
    device = str(_require(params, "device")).strip()
    event = str(_require(params, "event")).strip()
    if not device or len(device) > 64 or not event or len(event) > 64:
        raise CommandError("'device' and 'event' must be short non-empty strings")
    return InputEventAction(device, event, params.get("value"), source=ActionSource.UI)


def _build_set_fan(params: Dict[str, Any]) -> Action:
    from ..state.actions import SetFanOverrideAction
    pct = _as_float(_require(params, "pct"), "pct", 0.0, 100.0)
    return SetFanOverrideAction(pct, source=ActionSource.UI)


def _build_fan_auto(params: Dict[str, Any]) -> Action:
    from ..state.actions import SetFanOverrideAction
    return SetFanOverrideAction(None, source=ActionSource.UI)


def _build_powerbox_i2c_scan(params: Dict[str, Any]) -> Action:
    from ..state.actions import PowerboxI2cScanAction
    return PowerboxI2cScanAction(source=ActionSource.UI)


def _build_set_undervoltage(params: Dict[str, Any]) -> Action:
    from ..state.actions import SetUndervoltageConfigAction
    threshold = _as_float(_require(params, "threshold"), "threshold", 9.0, 12.5)
    recover = _as_float(_require(params, "recover"), "recover", 9.2, 13.0)
    if recover < threshold + 0.2:
        raise CommandError("'recover' must be at least 0.2 V above 'threshold' (hysteresis)")
    return SetUndervoltageConfigAction(threshold, recover, source=ActionSource.UI)


def _build_satellite_power_hold(params: Dict[str, Any]) -> Action:
    from ..state.actions import SatellitePowerHoldAction
    name = str(_require(params, "name")).strip()
    if not name or len(name) > 32:
        raise CommandError("parameter 'name' must be a short non-empty string")
    on = _as_bool(_require(params, "on"), "on")
    return SatellitePowerHoldAction(f"manual:{name}", acquire=on, source=ActionSource.UI)


def _build_satellite_send(params: Dict[str, Any]) -> Action:
    from ..state.actions import EnqueueSatelliteCommandAction
    device_id = _as_int(_require(params, "device_id"), "device_id", 100, 499)
    if 200 <= device_id <= 299:
        raise CommandError("parameter 'device_id' 200..299 is the powerbox, not a satellite")
    payload = _require(params, "payload")
    if not isinstance(payload, dict):
        raise CommandError("parameter 'payload' must be an object")
    priority = _as_int(params.get("priority", 50), "priority", 0, 100)
    return EnqueueSatelliteCommandAction(
        device_id, payload, priority=priority, source=ActionSource.UI,
    )


_SAT_TRANSPORTS = ("rs485", "ble", "wifi")
_SAT_RANGES = {"rs485": (100, 199), "ble": (300, 399), "wifi": (400, 499)}


def _opt_transport(params: Dict[str, Any]) -> Any:
    t = params.get("transport")
    if t in (None, "", "all"):
        return None
    t = str(t).strip().lower()
    if t not in _SAT_TRANSPORTS:
        raise CommandError("parameter 'transport' must be one of rs485, ble, wifi")
    return t


def _sat_id(params: Dict[str, Any]) -> int:
    sid = _as_int(_require(params, "sat_id"), "sat_id", 100, 499)
    if 200 <= sid <= 299:
        raise CommandError("parameter 'sat_id' 200..299 is the powerbox, not a satellite")
    return sid


def _registry_cmd(op: str, params: Dict[str, Any]) -> Action:
    from ..state.actions import SatelliteRegistryCommandAction
    return SatelliteRegistryCommandAction(op, params, source=ActionSource.UI)


def _build_satellite_discover(params: Dict[str, Any]) -> Action:
    return _registry_cmd("discover", {"transport": _opt_transport(params)})


def _build_satellite_pair_open(params: Dict[str, Any]) -> Action:
    seconds = _as_float(params.get("seconds", 120), "seconds", 0, 3600)
    return _registry_cmd("pair_open", {"seconds": seconds, "transport": _opt_transport(params)})


def _build_satellite_enrol(params: Dict[str, Any]) -> Action:
    transport = _opt_transport({"transport": _require(params, "transport")})
    if transport is None:
        raise CommandError("parameter 'transport' must be one of rs485, ble, wifi")
    name = str(_require(params, "name")).strip()
    if not name or len(name) > 32 or any(c.isspace() for c in name):
        raise CommandError("parameter 'name' must be a short slug without spaces")
    address = str(params.get("address") or "").strip()
    sat_id = params.get("sat_id")
    if sat_id is not None and sat_id != "":
        lo, hi = _SAT_RANGES[transport]
        sat_id = _as_int(sat_id, "sat_id", lo, hi)
    else:
        sat_id = None
    if transport == "rs485" and sat_id is None:
        if not address.isdigit():
            raise CommandError("RS485 enrolment needs 'sat_id' or a numeric 'address'")
        sat_id = _as_int(address, "address", 100, 199)
    if transport != "rs485" and not address:
        raise CommandError("parameter 'address' is required for ble/wifi")
    caps = params.get("caps") or []
    if isinstance(caps, str):
        caps = [c.strip() for c in caps.split(",") if c.strip()]
    if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
        raise CommandError("parameter 'caps' must be a list of strings")
    return _registry_cmd("enrol", {"transport": transport, "address": address or str(sat_id),
                                   "name": name, "sat_id": sat_id, "caps": caps})


def _build_satellite_forget(params: Dict[str, Any]) -> Action:
    return _registry_cmd("forget", {"sat_id": _sat_id(params)})


def _build_satellite_revoke(params: Dict[str, Any]) -> Action:
    return _registry_cmd("revoke", {"sat_id": _sat_id(params)})


# ── airmate heater satellite (github.com/PiotrTopa/prius-airmate-satellite) ──
# Typed commands mapped onto the satellite's NDJSON payloads. They go through
# the normal satellite queue (EnqueueSatelliteCommandAction; BLE/Wi-Fi jobs wait
# for an authenticated link). The firmware validates again and answers with a
# status + ack (SatelliteNode.telemetry / last_ack). Deliberately NOT stored in
# desired_config: that is re-pushed on every reconnect and would overwrite
# changes made with the board's own buttons (prius-airmate-satellite
# docs/car-integration.md).

AIRMATE_SP_MIN = -5.0
AIRMATE_SP_MAX = 40.0
AIRMATE_PRIORITY = 30
AIRMATE_MODES = ("auto", "off", "manual")


def _airmate_sat_id(params: Dict[str, Any]) -> int:
    """Airmate satellites are BLE (300..399) or Wi-Fi (400..499) nodes."""
    return _as_int(_require(params, "sat_id"), "sat_id", 300, 499)


def _airmate_setpoint(params: Dict[str, Any]) -> Any:
    """``setpoint`` (alias ``sp``) in C, -5..40, rounded to 0.1; None if absent."""
    raw = params.get("setpoint", params.get("sp"))
    if raw is None or raw == "":
        return None
    if isinstance(raw, bool):
        raise CommandError("parameter 'setpoint' must be a number")
    return round(_as_float(raw, "setpoint", AIRMATE_SP_MIN, AIRMATE_SP_MAX), 1)


def _opt_bool(params: Dict[str, Any], key: str) -> Any:
    raw = params.get(key)
    return None if raw is None else _as_bool(raw, key)


def airmate_payloads(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Validate ``airmate_set`` params and return the satellite payloads in order.

    * ``mode: auto``   -> ``{"a":"auto"[,"sp"]}`` (leave manual, set-point,
      thermostat on);
    * ``mode: off``    -> ``{"a":"local"}`` then ``{"a":"set","th":false}``
      (back to the board thermostat, switched off);
    * ``mode: manual`` -> ``{"a":"manual"[,"heat":0..100][,"fan":bool]}`` (at
      least one; the board's own safety limits still apply, and the satellite
      ends manual mode by itself when the car link drops);
    * no mode          -> ``{"a":"set"}`` with any of ``sp``/``th``/``usb``.

    With a mode, ``usb`` (and for ``off``/``manual`` a set-point) follow as one
    extra ``set``. Raises CommandError on bad input.
    """
    mode = params.get("mode")
    sp = _airmate_setpoint(params)
    th = _opt_bool(params, "th")
    usb = _opt_bool(params, "usb")
    if mode in (None, ""):
        if params.get("heat") is not None or params.get("fan") is not None:
            raise CommandError("'heat'/'fan' need mode 'manual'")
        body: Dict[str, Any] = {"a": "set"}
        if sp is not None:
            body["sp"] = sp
        if th is not None:
            body["th"] = th
        if usb is not None:
            body["usb"] = usb
        if len(body) == 1:
            raise CommandError("nothing to set: give mode, setpoint, th or usb")
        return [body]

    mode = str(mode).strip().lower()
    if mode not in AIRMATE_MODES:
        raise CommandError("parameter 'mode' must be one of auto, off, manual")
    if th is not None:
        raise CommandError("'th' cannot be combined with 'mode' (mode sets the thermostat)")
    out: List[Dict[str, Any]] = []
    extra: Dict[str, Any] = {"a": "set"}
    if mode == "auto":
        if params.get("heat") is not None or params.get("fan") is not None:
            raise CommandError("'heat'/'fan' need mode 'manual'")
        body = {"a": "auto"}
        if sp is not None:
            body["sp"] = sp
        out.append(body)
    elif mode == "off":
        if params.get("heat") is not None or params.get("fan") is not None:
            raise CommandError("'heat'/'fan' need mode 'manual'")
        out.append({"a": "local"})
        extra["th"] = False
        if sp is not None:
            extra["sp"] = sp
    else:  # manual
        heat = params.get("heat")
        fan = params.get("fan")
        if heat is None and fan is None:
            raise CommandError("mode 'manual' needs 'heat' (0..100) and/or 'fan' (bool)")
        body = {"a": "manual"}
        if heat is not None:
            if isinstance(heat, bool) or (isinstance(heat, float) and not heat.is_integer()):
                raise CommandError("parameter 'heat' must be an integer")
            body["heat"] = _as_int(heat, "heat", 0, 100)
        if fan is not None:
            body["fan"] = _as_bool(fan, "fan")
        out.append(body)
        if sp is not None:
            extra["sp"] = sp
    if usb is not None:
        extra["usb"] = usb
    if len(extra) > 1:
        out.append(extra)
    return out


def _airmate_enqueue(sat_id: int, payloads: List[Dict[str, Any]]) -> Action:
    from ..state.actions import EnqueueSatelliteCommandAction
    acts = [EnqueueSatelliteCommandAction(sat_id, p, priority=AIRMATE_PRIORITY,
                                          name=f"airmate:{p['a']}", source=ActionSource.UI)
            for p in payloads]
    if len(acts) == 1:
        return acts[0]
    # Same queue, same priority -> sent in this order (FIFO within priority).
    return BatchAction(acts, source=ActionSource.UI)


def _build_airmate_set(params: Dict[str, Any]) -> Action:
    sat_id = _airmate_sat_id(params)
    return _airmate_enqueue(sat_id, airmate_payloads(params))


def _build_airmate_display(params: Dict[str, Any]) -> Action:
    sat_id = _airmate_sat_id(params)
    body: Dict[str, Any] = {"a": "display"}
    text = params.get("text")
    if text is not None:
        # Up to 4 glyphs; '.' adds a decimal point and does not count; "auto"
        # hands the display back to the board. Custom text puts the board in
        # manual mode (the thermostat stops regulating).
        if (not isinstance(text, str) or len(text) > 8
                or not all(32 <= ord(c) < 127 for c in text)
                or (text != "auto" and len(text.replace(".", "")) > 4)):
            raise CommandError("parameter 'text' must be 'auto' or at most 4 printable ASCII "
                               "glyphs ('.' does not count)")
        body["text"] = text
    bright = params.get("bright")
    if bright is not None:
        if isinstance(bright, bool):
            raise CommandError("parameter 'bright' must be an integer")
        body["bright"] = _as_int(bright, "bright", 1, 8)
    if len(body) == 1:
        raise CommandError("nothing to set: give 'text' and/or 'bright'")
    return _airmate_enqueue(sat_id, [body])


def _airmate_simple(a: str) -> CommandBuilder:
    def build(params: Dict[str, Any]) -> Action:
        return _airmate_enqueue(_airmate_sat_id(params), [{"a": a}])
    return build


# name -> (builder, description, params-doc)
COMMANDS: Dict[str, Dict[str, Any]] = {
    "set_volume": {
        "builder": _build_set_volume,
        "description": "Set audio volume (head unit master level when BACKEND_HEADUNIT=1; "
                       "otherwise UI state only).",
        "params": {"value": "int 0..63"},
    },
    "set_mute": {
        "builder": _build_set_mute,
        "description": "Mute or unmute audio (head unit, absolute, when BACKEND_HEADUNIT=1).",
        "params": {"muted": "bool"},
    },
    "set_tone": {
        "builder": _build_set_tone,
        "description": "Set one or more audio tone controls.",
        "params": {
            "bass": "int -5..5 (optional)",
            "mid": "int -5..5 (optional)",
            "treble": "int -5..5 (optional)",
            "balance": "int -7..7 (optional)",
            "fader": "int -7..7 (optional)",
        },
    },
    "set_climate": {
        "builder": _build_set_climate,
        "description": "Set one or more climate parameters.",
        "params": {
            "ac": "bool (optional)",
            "auto": "bool (optional)",
            "target_temp": "float 18..28 (optional)",
            "fan": "int 0..7 (optional)",
            "recirculation": "bool (optional)",
            "air_direction": "int 0..3 (optional)",
        },
    },
    "climate_on": {"builder": _build_climate_on, "description": "Turn AC on.", "params": {}},
    "climate_off": {"builder": _build_climate_off, "description": "Turn AC off.", "params": {}},
    "set_ready": {
        "builder": _build_set_ready,
        "description": "Set vehicle READY mode.",
        "params": {"on": "bool"},
    },
    "start": {"builder": _build_start, "description": "Remote start (enter READY).", "params": {}},
    "stop": {"builder": _build_stop, "description": "Leave READY mode.", "params": {}},
    "powerbox_button": {
        "builder": _build_powerbox_button,
        "description": (
            "Press the POCO power button through the powerbox (poco 1 = the car "
            "computer; 2 is a legacy slot the firmware refuses, there is no second "
            "POCO). ms 6000 boots an off phone, 35000 force-resets a frozen one, "
            "300 is a plain key tap."
        ),
        "params": {"poco": "int 1..2 (default 1)", "ms": "int 100..40000 (default 6000)"},
    },
    "input_event": {
        "builder": _build_input_event,
        "description": (
            "Report a human-interface event (frontend touch/keys, satellite "
            "controls). Re-broadcast to all clients as an 'input' event; rules "
            "can react (e.g. force-feedback via satellite_send)."
        ),
        "params": {"device": "string", "event": "string", "value": "any (optional)"},
    },
    "set_relay": {
        "builder": _build_set_relay,
        "description": (
            "Set a relay-board load channel: ch4 = camera hub (dashcam; owned by "
            "the roadsense manager while the stack runs), ch6-8 spare. ch3 (CAN hub: "
            "gateway + panda) redirects to the gateway power path; ch2 (MFD "
            "Pi) is owned by the MFD manager and is refused while it runs; "
            "ch5 (RS485 rail) becomes a manual satellite hold; ch1 is the "
            "powerbox restart relay and is rejected (use powerbox_hard_restart). "
            "Actual state is mirrored in powerbox.relays from the STATUS telemetry."
        ),
        "params": {"channel": "int 2..8", "on": "bool"},
    },
    "powerbox_hard_restart": {
        "builder": _build_powerbox_hard_restart,
        "description": (
            "Hard-restart the powerbox through its own NC supply relay (ch1). "
            "The box is back ~5 s later; EVERY NO relay drops with it (MFD Pi "
            "hard cut, CAN hub with gateway + panda, camera hub) and comes back "
            "OFF until the backend re-asserts the wanted states on the boot banner."
        ),
        "params": {},
    },
    "powerbox_bean": {
        "builder": _build_powerbox_bean,
        "description": (
            "BENCH ONLY: BEAN transceiver diagnostics on the powerbox (fw >= 2.2.3; "
            "GP7 TX high = bus driven to +B, GP6 RX inverted). status = levels; "
            "tx = drive TX to v for ms, RX sampled driven/released; pulse = one "
            "dominant pulse, RX mid/after; loop = n round trips, TX->RX edge "
            "delays min/max/avg + timeouts; square = square wave, RX edges vs "
            "expected. TX is always released afterwards. Result in powerbox.bean. "
            "fw >= 2.3.0: TX-driving ops need powerbox_bean_tx_enable first."
        ),
        "params": {
            "op": "status | tx | pulse | loop | square",
            "v": "tx: int 0..1 (default 1)",
            "ms": "tx: int 1..500 (default 1); square: int 1..1000 (default 200)",
            "us": "pulse: int 1..2000 (default 100)",
            "n": "loop: int 1..200 (default 20)",
            "hz": "square: int 100..20000 (default 5000)",
        },
    },
    "powerbox_bean_rx": {
        "builder": _build_powerbox_bean_rx,
        "description": (
            "BEAN body-bus receiver on the powerbox (fw >= 2.3.0; GP6 only, never "
            "drives or ACKs the bus; ON at boot). on = start/stop; op=stats = "
            "counters now; raw = dump the next N raw run lengths (us, + dominant / "
            "- recessive) into powerbox.bean_rx.raw for analogue-side debugging. "
            "State: powerbox.bean_rx (counters, fps), bean (message table, known "
            "values); frames: GET /api/v1/bean/frames."
        ),
        "params": {"on": "bool", "op": "stats", "raw": "int 1..512 (exactly one of the three)"},
    },
    "powerbox_bean_tx_enable": {
        "builder": _build_powerbox_bean_tx_enable,
        "description": (
            "Arm (on=true) the powerbox BEAN TX guard for 60 s, or disarm it. Nothing "
            "drives the bus unless armed: powerbox_bean_tx edge/send/allow/bench and "
            "the bench ops of powerbox_bean (tx/pulse/loop/square, which also need "
            "powerbox_bean_tx op=bench since fw 2.4.0 and must never run on the car)."
        ),
        "params": {"on": "bool"},
    },
    "powerbox_bean_tx": {
        "builder": _build_powerbox_bean_tx,
        "description": (
            "BEAN transmitter on the powerbox (fw >= 2.4.0). TRANSMITS ON THE CAR'S "
            "BODY BUS; nothing is sent unless the firmware guards agree: armed "
            "(powerbox_bean_tx_enable, 60 s), a passing edge test since boot, the "
            "per-boot frames flag (op=allow), a healthy receiver, the block list "
            "(only the test frame FE:48 without op=bench) and the budgets (5/s, "
            "50 per 10 min). op=edge sends one dominant pulse of one bit time and "
            "reports rise/fall as seen on GP6 (it wakes a sleeping bus: wake=true "
            "needed then). op=send sends one frame with per-bit readback, "
            "arbitration and up to 'retries' resends; result in powerbox.bean_tx "
            "(ok, acked = raw RSP bits with 1 = ACK, attempts, lost_arb, bit_err, "
            "fault, t_ms; a refusal has err + detail). Every edge/send/allow/bench "
            "is written to the TX audit log and to a running BEAN capture."
        ),
        "params": {
            "op": "status | edge | allow | bench | sp | send",
            "v": "allow, bench: bool",
            "pct": "sp: int 25..75 (readback sample point, % of the bit; default 50)",
            "pri": "send: int 0..15",
            "dst": "send: byte, hex string ('FE') or int",
            "mes": "send: byte, hex string or int",
            "data": "send: hex string, 1..11 bytes",
            "retries": "send: int 0..3 (default 2)",
            "wake": "edge, send: bool, needed when the bus is asleep",
        },
    },
    "bean_wake": {
        "builder": _build_bean_wake,
        "description": (
            "Wake the sleeping Toyota BEAN body bus by transmitting the safe, "
            "allow-listed test frame FE:48 (one valid frame triggers the network "
            "wake cascade so every ECU reports fresh state). Fires the guarded TX "
            "sequence the firmware requires (arm 60 s, edge test, per-boot frames "
            "flag, then send with wake=1); never uses the bench override, so the "
            "block list and 5/s + 50/10 min budgets still apply, and the arm "
            "window is left to auto-expire. The result lands in powerbox.bean_tx; "
            "freshly woken frames then appear on GET /api/v1/bean/frames. Use it "
            "to read current lock/door state on demand while the car is parked."
        ),
        "params": {"retries": "int 0..3 (default 2): resends if the bus-waking frame is not ACKed"},
    },
    "bean_capture": {
        "builder": _build_bean_capture,
        "description": (
            "Start (on=true) or stop the BEAN capture log for reverse engineering: "
            "one JSON line per frame (ok and failed) under the backend's logs/bean "
            "directory, file bean_<date>_<name>.ndjson, rotated at 20 MB. Status in "
            "bean.capture."
        ),
        "params": {"on": "bool", "name": "string up to 40 chars (optional)"},
    },
    "bean_mark": {
        "builder": _build_bean_mark,
        "description": (
            "Write a timestamped event line (e.g. 'driver door opened') into the "
            "running BEAN capture log, to mark actions of the capture plan."
        ),
        "params": {"text": "string 1..200 chars"},
    },
    "powerbox_acc_sim": {
        "builder": _build_powerbox_acc_sim,
        "description": (
            "BENCH ONLY: override the powerbox ACC input (fw >= 2.2.5) to run the "
            "full key-off/key-on sequence without touching the ACC wire. on=true "
            "simulates key-on, false key-off, null (or omitted) clears. The firmware "
            "reports the simulated ACC everywhere (events, STATUS, wake/sleep "
            "logic), flags it in STATUS (powerbox.acc_sim), clears it on boot and "
            "auto-expires it 30 min after the last set. Never leave it on in the car."
        ),
        "params": {"on": "bool | null (null/omitted = clear)"},
    },
    "mfd_hold": {
        "builder": _build_mfd_hold,
        "description": (
            "Operator hold for the MFD video board (Raspberry Pi): on=true keeps it "
            "powered with the key off, as ACC would (tests, measurements); on=false "
            "returns it to the normal policy (dark grace, then clean shutdown). The "
            "hold is dropped automatically after 30 min (it survives a backend restart "
            "with the time it had left, never a phone reboot) and at once on 12 V "
            "under-voltage or a powerbox shutdown. State in connection.mfd_state."
        ),
        "params": {"on": "bool"},
    },
    "headunit_volume": {
        "builder": _build_headunit_volume,
        "description": (
            "Head unit master volume over adb (BACKEND_HEADUNIT=1): level = absolute "
            "0..63, delta = step from the unit's current level. Coalesced (latest "
            "wins); the level read back from the unit is in headunit.volume and "
            "audio.volume. Dropped silently while the unit is absent."
        ),
        "params": {"level": "int 0..63", "delta": "int -63..63 (instead of level)"},
    },
    "headunit_mute": {
        "builder": _build_headunit_mute,
        "description": (
            "Head unit mute: on=true/false is absolute (the unit's mute is a toggle: "
            "the backend reads the state, toggles only if different and reads it "
            "back), on='toggle' flips it. State in headunit.muted."
        ),
        "params": {"on": "bool | 'toggle'"},
    },
    "headunit_media": {
        "builder": _build_headunit_media,
        "description": (
            "Media key on the head unit (vendor broadcasts; names not yet verified "
            "on the unit, table backend/headunit.py MEDIA_KEYS)."
        ),
        "params": {"key": "play_pause | next | prev"},
    },
    "headunit_alert": {
        "builder": _build_headunit_alert,
        "description": (
            "Play an alert through the agent app on the head unit "
            "(pl.topa.priusagent AlertService; ducks the music). sound = a named "
            "preset (info, chime, notice, warning, critical) or tone = "
            "'hz:ms,hz:ms' (0 Hz = pause, <= 15 s); say = text for the unit's speech "
            "engine (lang e.g. pl). gain is capped at 0.8; the level follows the "
            "unit's master volume (silent when muted or at 0; never raised)."
        ),
        "params": {"sound": "preset name (optional)", "tone": "string (optional)",
                   "say": "string <= 300 chars (optional)", "lang": "e.g. pl (optional)",
                   "gain": "float 0..1 (optional, capped 0.8)", "id": "string (optional)"},
    },
    "headunit_alert_stop": {
        "builder": _build_headunit_alert_stop,
        "description": "Stop the alert sound in progress on the head unit and drop its queue.",
        "params": {},
    },
    "roadsense_mode": {
        "builder": _build_roadsense_mode,
        "description": (
            "Operator mode of the roadsense perception stack running on this "
            "computer: auto = follow ACC (default), on = keep it running with the "
            "key off (bench), off = keep it stopped. State in `roadsense`."
        ),
        "params": {"mode": "auto | on | off"},
    },
    "poco2_mode": {
        "builder": _build_poco2_mode,
        "description": (
            "Operator mode of the secondary POCO (poco2, headless slave): auto = "
            "follow ACC (power button at key-on, clean SSH shutdown after the "
            "key-off grace), on = start it and keep it running, off = shut it "
            "down now and keep it off. State in `poco2`."
        ),
        "params": {"mode": "auto | on | off"},
    },
    "poco2_restart": {
        "builder": _build_poco2_restart,
        "description": (
            "Restart the secondary POCO: cleanly over SSH (default), or with "
            "force=true through a 12 s power-button hold (hung phone; risks its "
            "filesystem). Only acted on while it is on."
        ),
        "params": {"force": "bool (default false)"},
    },
    "roadsense_restart": {
        "builder": _build_roadsense_restart,
        "description": "Restart roadsense.target (only while the stack runs).",
        "params": {},
    },
    "set_fan": {
        "builder": _build_set_fan,
        "description": "Manually pin the chassis fan speed in % (overrides automatic control).",
        "params": {"pct": "float 0..100"},
    },
    "fan_auto": {
        "builder": _build_fan_auto,
        "description": "Clear the chassis fan override and return to automatic control.",
        "params": {},
    },
    "powerbox_i2c_scan": {
        "builder": _build_powerbox_i2c_scan,
        "description": (
            "Diagnostic: ask the powerbox firmware (>=1.9.1) for a live I2C "
            "bus rescan. The ACKing addresses are logged in the backend "
            "journal as 'Powerbox I2C_SCAN'. Device binding still happens at "
            "firmware boot — after fixing wiring, cold-boot the powerbox."
        ),
        "params": {},
    },
    "set_undervoltage": {
        "builder": _build_set_undervoltage,
        "description": (
            "Set the 12 V under-voltage protection thresholds. Applies "
            "immediately and persists across restarts (user_settings.json). "
            "The firmware keeps its own last-resort backstop at 10.0 V."
        ),
        "params": {
            "threshold": "float 9.0..12.5 (V, trip after sustained 5 s below)",
            "recover": "float 9.2..13.0 (V, must be >= threshold + 0.2)",
        },
    },
    "satellite_power_hold": {
        "builder": _build_satellite_power_hold,
        "description": (
            "Acquire/release a named manual wake-lock on the RS485 satellite rail (relay ch5). "
            "The rail stays powered while any holder (acc/queue/manual) is held."
        ),
        "params": {"name": "string (holder name)", "on": "bool"},
    },
    "satellite_send": {
        "builder": _build_satellite_send,
        "description": (
            "Enqueue a command to a satellite on any transport (RS485 100..199, "
            "BLE 300..399, Wi-Fi 400..499). RS485: powers the satellite rail if "
            "needed, waits for the rail, sends the payload, and powers back "
            "down after the linger window. BLE/Wi-Fi: waits for an authenticated "
            "link. Jobs are serialized per transport, FIFO within priority — "
            "lower runs first."
        ),
        "params": {
            "device_id": "int 100..199 | 300..499",
            "payload": "object (raw NDJSON 'd' payload for the satellite)",
            "priority": "int 0..100 (optional, default 50, lower = sooner)",
        },
    },
    "satellite_discover": {
        "builder": _build_satellite_discover,
        "description": (
            "Force a satellite rediscovery pass now (RS485: status poll through the "
            "rail queue, powers the rail; BLE: short scan; Wi-Fi: car announcement)."
        ),
        "params": {"transport": "rs485 | ble | wifi (optional, default all)"},
    },
    "satellite_pair_open": {
        "builder": _build_satellite_pair_open,
        "description": (
            "Open (or close with seconds=0) the satellite pairing window. While open, "
            "unknown BLE/Wi-Fi devices that prove their key are held in "
            "satellites.discovered (with pubkey) for satellite_enrol."
        ),
        "params": {"seconds": "float 0..3600 (default 120, 0 closes)",
                   "transport": "rs485 | ble | wifi (optional, default all)"},
    },
    "satellite_enrol": {
        "builder": _build_satellite_enrol,
        "description": (
            "Enrol a satellite into the keychain. BLE/Wi-Fi: a discovered device that "
            "offered a pubkey, pairing window open. RS485: name + id only, no window "
            "needed (wired). Result in satellites.last_command."
        ),
        "params": {"transport": "rs485 | ble | wifi", "address": "string (as in discovered; RS485: the id)",
                   "name": "slug", "sat_id": "int (optional; free id in the range otherwise)",
                   "caps": "list of strings (optional)"},
    },
    "satellite_forget": {
        "builder": _build_satellite_forget,
        "description": "Remove a satellite from the keychain and drop its link "
                       "(a valid certificate can bring it back; use revoke to ban).",
        "params": {"sat_id": "int"},
    },
    "airmate_set": {
        "builder": _build_airmate_set,
        "description": (
            "Airmate heater satellite: operating mode, set-point, thermostat, USB, "
            "manual heater. mode=auto -> {a:auto[,sp]} (leave manual, set-point, "
            "thermostat on); mode=off -> {a:local} + {a:set,th:false}; mode=manual "
            "-> {a:manual[,heat][,fan]} (board safety limits still apply; ends on link loss); no mode -> "
            "{a:set} with any of setpoint/th/usb. usb with a mode follows as one "
            "extra set. Result in satellites.nodes[sat_id].telemetry / last_ack."
        ),
        "params": {
            "sat_id": "int 300..499 (the heater's BLE/Wi-Fi id)",
            "mode": "auto | off | manual (optional)",
            "setpoint": "float -5..40 C, rounded to 0.1 (optional; alias 'sp')",
            "th": "bool thermostat (optional; not with mode)",
            "usb": "bool USB output (optional)",
            "heat": "int 0..100 heater duty % (mode manual only; heat and/or fan)",
            "fan": "bool PTC fan (mode manual only; heat and/or fan)",
        },
    },
    "airmate_display": {
        "builder": _build_airmate_display,
        "description": "Airmate heater satellite: board display text and/or brightness. "
                       "Custom text puts the board in manual mode; text 'auto' hands it back.",
        "params": {"sat_id": "int 300..499",
                   "text": "'auto' or up to 4 printable ASCII glyphs, '.' not counted (optional)",
                   "bright": "int 1..8 (optional; at least one of text/bright)"},
    },
    "airmate_local": {
        "builder": _airmate_simple("local"),
        "description": "Airmate heater satellite: leave manual mode (board thermostat in charge, "
                       "thermostat on/off unchanged).",
        "params": {"sat_id": "int 300..499"},
    },
    "airmate_status": {
        "builder": _airmate_simple("status"),
        "description": "Airmate heater satellite: ask for a fresh status now.",
        "params": {"sat_id": "int 300..499"},
    },
    "airmate_ping": {
        "builder": _airmate_simple("ping"),
        "description": "Airmate heater satellite: ping (answered with pong; refreshes last_seen).",
        "params": {"sat_id": "int 300..499"},
    },
    "satellite_revoke": {
        "builder": _build_satellite_revoke,
        "description": "Revoke a satellite's key fingerprint (refused forever, cert or not) "
                       "and drop its link. Error 'nothing to revoke' for auth-none (RS485) nodes.",
        "params": {"sat_id": "int"},
    },
}


# ── AVC-LAN climate buttons (verified frames, AVC_MAP.md climate table) ─────

def _climate_button_names() -> List[str]:
    from ..comm.avc.decoder import CLIMATE_BUTTONS
    return list(CLIMATE_BUTTONS.keys())


def _build_climate_button(params: Dict[str, Any]) -> Action:
    from ..state.actions import ClimateButtonAction
    button = str(_require(params, "button")).strip().lower()
    names = _climate_button_names()
    if button not in names:
        raise CommandError(f"unknown climate button '{button}'; one of: {', '.join(names)}")
    count = _as_int(params.get("count", 1), "count", 1, 10)
    return ClimateButtonAction(button, count, source=ActionSource.UI)


def _climate_alias(button: str) -> CommandBuilder:
    def build(params: Dict[str, Any]) -> Action:
        return _build_climate_button({"button": button, "count": params.get("count", 1)})
    return build


COMMANDS["climate_button"] = {
    "builder": _build_climate_button,
    "description": (
        "Press a climate touch button on the AVC-LAN (110->1C6 00 25 E0 84 ..., "
        "release ~100 ms later). Presses are queued and never overlap; one press "
        "= one step (temp_up/temp_down = 0.5 C). Toggles (ac, recirc, "
        "rear_defogger, front_defrost) flip the current state."
    ),
    "params": {
        "button": "one of: " + ", ".join(_climate_button_names()),
        "count": "int 1..10 (optional, default 1)",
    },
}
for _name in _climate_button_names():
    _alias = "climate_system_off" if _name == "off" else f"climate_{_name}"
    COMMANDS[_alias] = {
        "builder": _climate_alias(_name),
        "description": f"Press the climate '{_name}' button (alias of climate_button).",
        "params": {"count": "int 1..10 (optional, default 1)"},
    }


def _build_gateway_can_tx(params: Dict[str, Any]) -> Action:
    from ..state.actions import GatewayCanTxAction
    raw_id = _require(params, "id")
    try:
        can_id = int(raw_id, 16) if isinstance(raw_id, str) else int(raw_id)
    except (TypeError, ValueError):
        raise CommandError("id must be an int or hex string")
    data = params.get("data") or []
    if not isinstance(data, list) or len(data) > 8:
        raise CommandError("data must be a list of up to 8 bytes")
    try:
        payload = bytes(int(b, 16) if isinstance(b, str) else int(b) for b in data)
    except (TypeError, ValueError):
        raise CommandError("data bytes must be ints or hex strings")
    if any(b < 0 or b > 255 for b in payload):
        raise CommandError("data bytes must be 0..255")
    return GatewayCanTxAction(can_id, payload, bench=bool(params.get("bench", True)))


def _build_panda_bench(params: Dict[str, Any]) -> Action:
    from ..state.actions import PandaBenchAction
    return PandaBenchAction(reset=bool(params.get("reset", True)))


COMMANDS["gateway_can_tx"] = {
    "builder": _build_gateway_can_tx,
    "description": "BENCH ONLY: transmit one raw CAN frame through the gateway "
                   "(isolated segment, never on the car bus). The panda's receipt "
                   "of the same frame is timed into connection.panda_bench.",
    "params": {"id": "int or hex string", "data": "list of 0..8 bytes", "bench": "bool (default true)"},
}
COMMANDS["panda_bench"] = {
    "builder": _build_panda_bench,
    "description": "Reset the gateway->panda bench latency counters.",
    "params": {"reset": "bool (default true)"},
}


def _build_dtc(params: Dict[str, Any]) -> Action:
    from ..state.actions import DtcCommandAction
    op = str(params.get("op", "scan"))
    if op not in DtcCommandAction.OPS:
        raise CommandError("op must be one of %s" % ", ".join(DtcCommandAction.OPS))
    return DtcCommandAction(op, source=ActionSource.UI)


COMMANDS["dtc"] = {
    "builder": _build_dtc,
    "description": "DTC scan (Mode 03), pending scan (Mode 07) or clear (Mode 04 + rescan) "
                   "across the engine, hybrid, HV battery and airbag ECUs through the gateway.",
    "params": {"op": "scan | scan_pending | clear (default scan)"},
}


# All-ECU diagnostics engine (diag_scan, diag_identify, diag_read, diag_clear,
# diag_cancel, diag_autoclear_set) — builders live in cyberpunk_computer/diag.
from ..diag.commands import register as _register_diag_commands  # noqa: E402

_register_diag_commands(COMMANDS, CommandError)

# Fuelling log (fuel_log_add, fuel_log_undo, fuel_log_edit_last): cyberpunk_computer/fuel_log.
from ..fuel_log.commands import register as _register_fuel_log_commands  # noqa: E402

_register_fuel_log_commands(COMMANDS, CommandError)


def build_command(name: str, params: Dict[str, Any]) -> Action:
    """Build the Action for ``name`` from ``params``.

    Raises :class:`UnknownCommand` for unknown names and :class:`CommandError`
    for invalid parameters.
    """
    entry = COMMANDS.get(name)
    if entry is None:
        raise UnknownCommand(name)
    return entry["builder"](params or {})


def command_catalog() -> List[Dict[str, Any]]:
    """Return a JSON-friendly description of all available commands."""
    return [
        {"name": name, "description": entry["description"], "params": entry["params"]}
        for name, entry in COMMANDS.items()
    ]
