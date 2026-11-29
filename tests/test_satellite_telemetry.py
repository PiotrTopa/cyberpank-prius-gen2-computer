"""Generic BLE/Wi-Fi satellite telemetry + airmate heater commands.

Covers backend/satellite_telemetry.py (status -> SatelliteNode.telemetry,
ack -> last_ack), the UPDATE_SATELLITE_NODE reducer fields, the airmate_*
REST command builders (validation + payload mapping) and, with
``cryptography`` installed, the service wiring end to end over a fake Wi-Fi
link (telemetry lands in the state; multi-payload commands keep their order).
"""

import pytest

from cyberpunk_computer.api.commands import CommandError, airmate_payloads, build_command
from cyberpunk_computer.api.serialization import serialize_state
from cyberpunk_computer.backend.satellite_telemetry import (
    MAX_KEYS,
    satellite_message_actions,
    telemetry_from_status,
)
from cyberpunk_computer.state.actions import (
    BatchAction,
    EnqueueSatelliteCommandAction,
    InputEventAction,
    UpdateSatelliteNodeAction,
)
from cyberpunk_computer.state.store import Store

AIRMATE_STATUS = {
    "a": "status", "ver": "airmate-sat-0.2", "up": 1234, "board": True,
    "t": 21.4, "sp": 21.5, "th": True, "h": 100, "fan": True, "usb": True,
    "mode": "L", "op": "auto", "man": False, "err": 0, "age": 0,
    "bfw": "airmate fw 1.0", "vin": 24.3, "llp": 3, "lls": "ok", "btn": 0,
    "rst": "power",
}


# ── telemetry extraction ────────────────────────────────────────────────────

def test_status_keeps_all_airmate_keys_and_drops_a():
    tel = telemetry_from_status(AIRMATE_STATUS)
    assert "a" not in tel
    for k in ("board", "t", "sp", "th", "h", "fan", "usb", "mode", "op", "man", "err",
              "age", "bfw", "vin", "llp", "lls", "btn", "rst", "ver", "up"):
        assert tel[k] == AIRMATE_STATUS[k]


def test_status_unknown_keys_kept_bad_values_dropped():
    tel = telemetry_from_status({
        "a": "status", "new_key": 7, "nested": {"x": 1}, "lst": [1, 2],
        "huge": ["x" * 100] * 20, "nan": float("nan"), "long": "y" * 500,
        "k" * 40: 1, 5: "int key",
    })
    assert tel["new_key"] == 7 and tel["nested"] == {"x": 1} and tel["lst"] == [1, 2]
    assert "huge" not in tel                    # nested value over the size bound
    assert tel["nan"] is None                   # JSON-safe
    assert len(tel["long"]) == 128
    assert "k" * 40 not in tel and 5 not in tel


def test_status_key_count_bounded():
    tel = telemetry_from_status({"a": "status", **{f"k{i}": i for i in range(200)}})
    assert len(tel) == MAX_KEYS


def test_message_actions_status_ack_other(caplog):
    (act,) = satellite_message_actions(301, AIRMATE_STATUS)     # btn 0: no event
    assert isinstance(act, UpdateSatelliteNodeAction)
    assert act.device_id == 301 and act.telemetry["t"] == 21.4 and act.ack is None
    with caplog.at_level("WARNING"):
        (ack,) = satellite_message_actions(
            301, {"a": "ack", "cmd": "set", "ok": False, "err": "sp out of range"})
    assert ack.ack == {"cmd": "set", "ok": False, "err": "sp out of range"}
    assert ack.telemetry is None
    assert "sp out of range" in caplog.text
    (ok,) = satellite_message_actions(301, {"a": "ack", "cmd": "auto", "ok": True})
    assert ok.ack == {"cmd": "auto", "ok": True}
    upd, ev = satellite_message_actions(301, {**AIRMATE_STATUS, "btn": 5})
    assert isinstance(ev, InputEventAction)
    assert (ev.device, ev.event, ev.value) == ("satellite:301", "btn", 5)
    assert len(satellite_message_actions(301, {**AIRMATE_STATUS, "btn": True})) == 1
    assert satellite_message_actions(301, {"a": "hello"}) == []
    assert satellite_message_actions(301, {"t": 1}) == []


# ── reducer ─────────────────────────────────────────────────────────────────

def test_reducer_telemetry_and_ack():
    store = Store()
    store.dispatch(UpdateSatelliteNodeAction(301, seen=True, name="airmate"))
    node = store.state.satellites.nodes[301]
    assert node.telemetry == {} and node.telemetry_ts == 0.0 and node.last_ack == {}

    for a in satellite_message_actions(301, AIRMATE_STATUS):
        store.dispatch(a)
    node = store.state.satellites.nodes[301]
    assert node.telemetry["sp"] == 21.5 and node.telemetry_ts > 0
    assert node.name == "airmate" and node.online          # other fields untouched
    ts = node.telemetry_ts

    assert node.telemetry["rst"] == "power"

    # rst comes only in a session's first status: latched across later ones.
    later = {k: v for k, v in AIRMATE_STATUS.items() if k != "rst"}
    for a in satellite_message_actions(301, {**later, "t": 22.0}):
        store.dispatch(a)
    node = store.state.satellites.nodes[301]
    assert node.telemetry["t"] == 22.0 and node.telemetry["rst"] == "power"
    for a in satellite_message_actions(301, {**AIRMATE_STATUS, "rst": "wdt"}):
        store.dispatch(a)
    assert store.state.satellites.nodes[301].telemetry["rst"] == "wdt"

    # Replaced whole otherwise (a key that disappeared is gone; no latch asked).
    store.dispatch(UpdateSatelliteNodeAction(301, telemetry={"board": False}))
    node = store.state.satellites.nodes[301]
    assert dict(node.telemetry) == {"board": False} and node.telemetry_ts >= ts

    # An ack does not touch telemetry or its timestamp.
    store.dispatch(UpdateSatelliteNodeAction(301, ack={"cmd": "set", "ok": True}))
    node = store.state.satellites.nodes[301]
    assert node.last_ack["cmd"] == "set" and node.last_ack["ts"] > 0
    assert dict(node.telemetry) == {"board": False}

    # Offline keeps the last values (the UI greys them out).
    store.dispatch(UpdateSatelliteNodeAction(301, online=False, linked=False))
    node = store.state.satellites.nodes[301]
    assert not node.online and dict(node.telemetry) == {"board": False}

    # Presence-only updates leave telemetry alone.
    store.dispatch(UpdateSatelliteNodeAction(301, seen=True))
    assert dict(store.state.satellites.nodes[301].telemetry) == {"board": False}


def test_telemetry_serializes_into_state():
    store = Store()
    for a in satellite_message_actions(302, AIRMATE_STATUS):
        store.dispatch(a)
    node = serialize_state(store.state)["satellites"]["nodes"]["302"]
    assert node["telemetry"]["op"] == "auto" and node["telemetry"]["lls"] == "ok"
    assert node["telemetry_ts"] > 0 and node["last_ack"] == {}


# ── airmate_* commands ──────────────────────────────────────────────────────

def _payloads(action):
    acts = action.actions if isinstance(action, BatchAction) else [action]
    assert all(isinstance(a, EnqueueSatelliteCommandAction) for a in acts)
    return [(a.device_id, a.payload, a.priority, a.name) for a in acts]


class TestAirmateCommands:
    def test_set_subsets(self):
        assert airmate_payloads({"sp": 21.54}) == [{"a": "set", "sp": 21.5}]
        assert airmate_payloads({"setpoint": "-5", "th": True, "usb": "false"}) == [
            {"a": "set", "sp": -5.0, "th": True, "usb": False}]
        assert airmate_payloads({"usb": 1}) == [{"a": "set", "usb": True}]
        assert airmate_payloads({"th": False}) == [{"a": "set", "th": False}]

    def test_modes(self):
        assert airmate_payloads({"mode": "auto"}) == [{"a": "auto"}]
        assert airmate_payloads({"mode": "AUTO", "setpoint": 22}) == [{"a": "auto", "sp": 22.0}]
        assert airmate_payloads({"mode": "auto", "sp": 20, "usb": True}) == [
            {"a": "auto", "sp": 20.0}, {"a": "set", "usb": True}]
        assert airmate_payloads({"mode": "off"}) == [{"a": "local"}, {"a": "set", "th": False}]
        assert airmate_payloads({"mode": "off", "sp": 18, "usb": False}) == [
            {"a": "local"}, {"a": "set", "th": False, "sp": 18.0, "usb": False}]
        assert airmate_payloads({"mode": "manual", "heat": 40, "fan": True}) == [
            {"a": "manual", "heat": 40, "fan": True}]
        assert airmate_payloads({"mode": "manual", "heat": "0", "fan": 0, "usb": True}) == [
            {"a": "manual", "heat": 0, "fan": False}, {"a": "set", "usb": True}]
        assert airmate_payloads({"mode": "manual", "heat": 50}) == [{"a": "manual", "heat": 50}]
        assert airmate_payloads({"mode": "manual", "fan": True}) == [{"a": "manual", "fan": True}]

    @pytest.mark.parametrize("params", [
        {},                                         # nothing to set
        {"sp": 40.1}, {"sp": -5.01}, {"sp": "warm"}, {"sp": True},
        {"th": "maybe"}, {"usb": 2},
        {"mode": "boost"},
        {"mode": "auto", "th": True},               # mode sets the thermostat
        {"mode": "auto", "heat": 10, "fan": True},  # heat/fan only in manual
        {"mode": "off", "fan": True},
        {"heat": 10, "fan": True},                  # heat/fan without mode
        {"mode": "manual"},                         # neither heat nor fan
        {"mode": "manual", "heat": 101, "fan": True},
        {"mode": "manual", "heat": -1, "fan": True},
        {"mode": "manual", "heat": 50.5, "fan": True},
        {"mode": "manual", "heat": True, "fan": True},
    ])
    def test_invalid(self, params):
        with pytest.raises(CommandError):
            airmate_payloads(params)

    def test_build_set_single_and_batch(self):
        a = build_command("airmate_set", {"sat_id": 301, "mode": "auto", "setpoint": 21.5})
        assert _payloads(a) == [(301, {"a": "auto", "sp": 21.5}, 30, "airmate:auto")]
        b = build_command("airmate_set", {"sat_id": 301, "mode": "off"})
        assert isinstance(b, BatchAction)
        assert [p for _, p, _, _ in _payloads(b)] == [{"a": "local"}, {"a": "set", "th": False}]

    @pytest.mark.parametrize("sat_id", [None, 106, 299, 500, "x"])
    def test_sat_id_range(self, sat_id):
        params = {"sp": 20} if sat_id is None else {"sat_id": sat_id, "sp": 20}
        with pytest.raises(CommandError):
            build_command("airmate_set", params)
        assert build_command("airmate_set", {"sat_id": 450, "sp": 20}).device_id == 450

    def test_display(self):
        a = build_command("airmate_display", {"sat_id": 301, "text": "HEAt", "bright": 8})
        assert _payloads(a) == [(301, {"a": "display", "text": "HEAt", "bright": 8}, 30,
                                 "airmate:display")]
        assert build_command("airmate_display", {"sat_id": 301, "text": ""}).payload == {
            "a": "display", "text": ""}
        assert build_command("airmate_display", {"sat_id": 301, "bright": "1"}).payload == {
            "a": "display", "bright": 1}
        assert build_command("airmate_display", {"sat_id": 301, "text": "21.5."}).payload == {
            "a": "display", "text": "21.5."}                      # '.' is not a glyph
        assert build_command("airmate_display", {"sat_id": 301, "text": "auto"}).payload == {
            "a": "display", "text": "auto"}
        for bad in ({}, {"text": "HELLO"}, {"text": "1.2.3.4.5"}, {"text": "ż"}, {"text": 12}, {"bright": 0},
                    {"bright": 9}, {"bright": True}):
            with pytest.raises(CommandError):
                build_command("airmate_display", {"sat_id": 301, **bad})

    @pytest.mark.parametrize("name,a", [("airmate_local", "local"), ("airmate_status", "status"),
                                        ("airmate_ping", "ping")])
    def test_simple(self, name, a):
        act = build_command(name, {"sat_id": 302})
        assert _payloads(act) == [(302, {"a": a}, 30, f"airmate:{a}")]
        with pytest.raises(CommandError):
            build_command(name, {})

    def test_listed_in_catalog(self):
        from cyberpunk_computer.api.commands import command_catalog
        names = {c["name"] for c in command_catalog()}
        assert {"airmate_set", "airmate_display", "airmate_local", "airmate_status",
                "airmate_ping"} <= names


# ── service wiring end to end (fake Wi-Fi link, real auth) ──────────────────

def test_service_generic_telemetry_and_ordered_commands(tmp_path):
    pytest.importorskip("cryptography")
    from types import SimpleNamespace

    from cyberpunk_computer.backend.satellite_auth import SatelliteAuthClient
    from cyberpunk_computer.backend.satellite_keychain import Keychain
    from cyberpunk_computer.backend.service import BackendConfig, BackendService
    from test_satellite_registry import FakeOutputPort, FakeTransport

    kc = Keychain(str(tmp_path / "keys"))
    kc.init_car_key()
    with kc.transaction():
        blob = kc.new_satellite("airmate", "wifi", caps=["airmate", "temp"])
    svc = BackendService(BackendConfig(
        satellite_transports=("rs485", "wifi"), satellite_keychain_dir=kc.directory))
    store = Store()
    twin = SimpleNamespace(store=store, output_port=FakeOutputPort(),
                           rules_engine=SimpleNamespace(register=lambda r: None),
                           ingress=SimpleNamespace(_satellite_handlers={}))
    twin.ingress.register_satellite_handler = twin.ingress._satellite_handlers.__setitem__
    t = FakeTransport("wifi")
    import cyberpunk_computer.backend.service as service_mod
    real = service_mod.SatelliteRegistry

    def with_fake(*args, **kw):
        kw["transports"] = {"wifi": t}
        return real(*args, **kw)

    service_mod.SatelliteRegistry = with_fake
    try:
        svc._wire_satellites(twin)
    finally:
        service_mod.SatelliteRegistry = real
    reg = svc.satellite_registry
    try:
        addr = "10.42.0.50:8788"
        client = SatelliteAuthClient(blob)
        t.up(addr)
        reg.tick()
        t.data(addr, client.respond(t.last(addr)["d"]))
        reg.tick()
        sat_id = blob["sat_id"]
        assert store.state.satellites.nodes[sat_id].authenticated

        t.data(addr, AIRMATE_STATUS)
        reg.tick()
        node = store.state.satellites.nodes[sat_id]
        assert node.telemetry["op"] == "auto" and node.telemetry["vin"] == 24.3
        assert node.fw_version == "airmate-sat-0.2" and "airmate" in node.caps

        t.data(addr, {"a": "ack", "cmd": "set", "ok": False, "err": "busy"})
        reg.tick()
        assert store.state.satellites.nodes[sat_id].last_ack["err"] == "busy"

        # mode=off = two payloads, sent in order over the authenticated link.
        store.dispatch(build_command("airmate_set", {"sat_id": sat_id, "mode": "off"}))
        for _ in range(6):
            reg.tick()
        sent = [o["d"] for a, o in t.sent if a == addr and o.get("d", {}).get("a") in ("local", "set")]
        assert sent == [{"a": "local"}, {"a": "set", "th": False}]
    finally:
        reg.stop()
