"""Satellite UI manifests + history (docs/SATELLITES.md §8).

Covers cyberpunk_computer/satellite_manifests.py (validation, resolution by
``ui`` / caps, history encoding and rate limit), the vendored manifests in
satellites/manifests/ (schema + car commands), the reducer filling
``SatelliteNode.manifest`` with ``ui`` latched, the metrics sink recording
``sat.<id>.<key>`` signals, the /api/v1/satellites routes and the sync tool.
"""

import copy
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from cyberpunk_computer.api.commands import COMMANDS
from cyberpunk_computer.backend.satellite_telemetry import satellite_message_actions
from cyberpunk_computer.metrics import MetricsDatabase
from cyberpunk_computer.satellite_manifests import (
    DEFAULT_DIR,
    ManifestRegistry,
    SatelliteHistory,
    encode_history_value,
    get_registry,
    set_registry,
    signal_name,
    validate_manifest,
)
from cyberpunk_computer.state.actions import UpdateSatelliteNodeAction
from cyberpunk_computer.state.store import Store

REPO = Path(__file__).resolve().parent.parent
VENDORED = REPO / "satellites" / "manifests"
AIRMATE = json.loads((VENDORED / "airmate.v1.json").read_text())

STATUS = {"a": "status", "up": 12, "board": True, "t": 21.4, "sp": 21.5, "th": True, "h": 40,
          "fan": True, "usb": False, "mode": "L", "op": "auto", "age": 0, "vin": 24.3,
          "lls": "ok", "ver": "airmate-sat-0.4", "ui": "airmate@1", "rst": "power", "llp": 3}


@pytest.fixture(autouse=True)
def _registry():
    set_registry(ManifestRegistry([AIRMATE]))
    yield
    set_registry(None)


def _manifest(**over):
    m = copy.deepcopy(AIRMATE)
    m.update(over)
    return m


# ── vendored manifests ──────────────────────────────────────────────────────

def test_default_dir_is_the_vendored_one():
    assert DEFAULT_DIR == VENDORED


def test_vendored_manifests_load_and_use_known_commands():
    reg = ManifestRegistry.load_dir(VENDORED, COMMANDS)
    assert reg.errors == {}
    assert "airmate@1" in reg.manifests


def test_vendored_manifests_match_schema():
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((VENDORED / "schema.json").read_text())
    jsonschema.Draft202012Validator.check_schema(schema)
    for f in VENDORED.glob("*.v*.json"):
        jsonschema.Draft202012Validator(schema).validate(json.loads(f.read_text()))


def test_vendored_sources_record_hashes():
    import hashlib
    sources = json.loads((VENDORED / "SOURCES.json").read_text())
    for name, rec in sources.items():
        assert hashlib.sha256((VENDORED / name).read_bytes()).hexdigest() == rec["sha256"], name


def test_airmate_manifest_covers_the_heater():
    keys = {m["key"]: m for m in AIRMATE["metrics"]}
    history = {k for k, m in keys.items() if m.get("history")}
    assert {"t", "sp", "h", "vin", "fan", "usb", "op", "th", "err"} <= history
    assert [b["label"] for b in keys["err"]["bits"]] == [
        "NTC open", "NTC short", "NTC latch", "over-temp latch", "comm watchdog",
        "UART rx error", "ESP lost"]
    ctl = {c["id"]: c for c in AIRMATE["controls"]}
    assert ctl["setpoint"]["min"] == -5 and ctl["setpoint"]["max"] == 40 and ctl["setpoint"]["step"] == 0.5
    assert ctl["manual"]["advanced"] and ctl["manual"]["confirm"]
    assert {c["command"]["name"] for c in AIRMATE["controls"]} == {
        "airmate_set", "airmate_local", "airmate_display", "airmate_status"}


def test_manifest_commands_build_with_the_real_builders():
    """Every control, filled with its defaults/options, is a valid car command."""
    from cyberpunk_computer.api.commands import build_command

    def fill(v, value, fields):
        if v == "$sat_id":
            return 301
        if v == "$value":
            return value
        if isinstance(v, str) and v.startswith("$field."):
            return fields[v[7:]]
        return v

    for ctl in AIRMATE["controls"]:
        if ctl["type"] == "enum":
            values = [o["value"] for o in ctl["options"]]
        elif ctl["type"] == "switch":
            values = [True, False]
        elif ctl["type"] == "number":
            values = [ctl["min"], ctl["max"]]
        else:
            values = [None]
        fields = {f["id"]: f.get("default") for f in ctl.get("fields", [])}
        if "text" in fields:
            fields["text"] = "HI"
        for value in values:
            params = {k: fill(v, value, fields) for k, v in ctl["command"].get("params", {}).items()}
            params = {k: v for k, v in params.items() if v not in (None, "")}
            build_command(ctl["command"]["name"], params)   # raises CommandError when wrong


# ── validation ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("mutate,needle", [
    (lambda m: m.update(format=2), "format"),
    (lambda m: m.update(id="Bad Id"), "id"),
    (lambda m: m["metrics"].append(dict(m["metrics"][0])), "defined twice"),
    (lambda m: m["metrics"].append({"key": "x", "label": "X", "kind": "enum"}), "options"),
    (lambda m: m["metrics"].append({"key": "y", "label": "Y", "kind": "text", "history": True}),
     "history"),
    (lambda m: m["overview"].update(hero="nope"), "unknown metric 'nope'"),
    (lambda m: m["overview"].update(charts=["bfw"]), "no history"),
    (lambda m: m["overview"].update(controls=["nope"]), "unknown control"),
    (lambda m: m["controls"][1]["command"]["params"].update(x="$field.zz"), "names no field"),
    (lambda m: m["controls"][0]["command"]["params"].update(x="$value"), "no $value"),
    (lambda m: m["controls"][1]["command"]["params"].update(x="$bogus"), "unknown placeholder"),
    (lambda m: m["controls"][1]["command"].update(name="no_such_cmd"), "unknown car command"),
    (lambda m: m["notes"].append({"when": {"key": "zz", "eq": 1}, "text": "x"}), "unknown metric"),
    (lambda m: m.update(health={"key": "t"}), "health"),
])
def test_validation_rejects(mutate, needle):
    m = _manifest()
    mutate(m)
    errs = validate_manifest(m, COMMANDS)
    assert any(needle in e for e in errs), errs


def test_load_dir_rejects_bad_files(tmp_path):
    (tmp_path / "airmate.v1.json").write_text(json.dumps(AIRMATE))
    (tmp_path / "airmate.v2.json").write_text(json.dumps(AIRMATE))         # name != version
    (tmp_path / "broken.v1.json").write_text("{")
    (tmp_path / "schema.json").write_text("{}")                            # not a manifest
    reg = ManifestRegistry.load_dir(tmp_path, COMMANDS)
    assert list(reg.manifests) == ["airmate@1"]
    assert set(reg.errors) == {"airmate.v2.json", "broken.v1.json"}
    assert ManifestRegistry.load_dir(tmp_path / "missing").manifests == {}


# ── resolution ──────────────────────────────────────────────────────────────

def test_resolve_by_ui_then_caps():
    v2 = _manifest(version=2)
    reg = ManifestRegistry([AIRMATE, v2])
    assert reg.resolve("airmate@2", ["airmate"]) == "airmate@2"
    assert reg.resolve("airmate@1", []) == "airmate@1"
    assert reg.resolve(None, ["temp", "airmate"]) == "airmate@1"   # oldest version by cap
    assert reg.resolve("airmate@9", ["airmate"]) == ""             # announced but not vendored
    assert reg.resolve(None, ["relay"]) == ""
    assert reg.resolve(None, ()) == ""


def test_reducer_sets_manifest_and_latches_ui():
    store = Store()
    store.dispatch(UpdateSatelliteNodeAction(301, seen=True, caps=("airmate", "temp")))
    assert store.state.satellites.nodes[301].manifest == "airmate@1"   # fw 0.3: by cap
    store.dispatch(UpdateSatelliteNodeAction(302, seen=True, caps=("relay",)))
    assert store.state.satellites.nodes[302].manifest == ""
    for act in satellite_message_actions(303, STATUS):
        store.dispatch(act)
    node = store.state.satellites.nodes[303]
    assert node.manifest == "airmate@1" and node.telemetry["ui"] == "airmate@1"
    later = {k: v for k, v in STATUS.items() if k not in ("ui", "ver", "rst", "llp")}
    for act in satellite_message_actions(303, later):
        store.dispatch(act)
    node = store.state.satellites.nodes[303]
    assert node.telemetry["ui"] == "airmate@1" and node.manifest == "airmate@1"
    for act in satellite_message_actions(303, {**later, "ui": "airmate@7"}):
        store.dispatch(act)
    assert store.state.satellites.nodes[303].manifest == ""          # unknown version


# ── history ─────────────────────────────────────────────────────────────────

def _metric(key):
    return next(m for m in AIRMATE["metrics"] if m["key"] == key)


def test_encode_history_values():
    tel = {"t": 21.4, "fan": True, "usb": False, "op": "manual", "err": 65, "h": True}
    assert encode_history_value(_metric("t"), tel) == 21.4
    assert encode_history_value(_metric("fan"), tel) == 1.0
    assert encode_history_value(_metric("usb"), tel) == 0.0
    assert encode_history_value(_metric("op"), tel) == 1.0          # option index
    assert encode_history_value(_metric("op"), {"op": "weird"}) is None
    assert encode_history_value(_metric("err"), tel) == 65.0
    assert encode_history_value(_metric("err"), {}) == 0.0           # absent = default 0
    assert encode_history_value(_metric("sp"), {}) is None           # absent, no default
    assert encode_history_value(_metric("h"), tel) is None           # bool is not a number
    scaled = {"key": "x", "label": "X", "kind": "number", "scale": 0.1}
    assert encode_history_value(scaled, {"x": 215}) == pytest.approx(21.5)


class _Node:
    def __init__(self, tel, ts, manifest="airmate@1"):
        self.telemetry, self.telemetry_ts, self.manifest = tel, ts, manifest


def test_history_on_new_status_change_or_interval():
    h = SatelliteHistory(min_interval=10)
    tel = {"t": 20.0, "sp": 21.5, "th": True, "usb": True, "op": "auto", "vin": 24.0,
           "h": 0, "fan": False}
    first = h.samples({301: _Node(tel, 100.0)}, 1000.0)
    names = {s[0] for s in first}
    assert {"sat.301.t", "sat.301.sp", "sat.301.err", "sat.301.op"} <= names
    assert "sat.301.ver" not in names and "sat.301.mode" not in names
    # same status again (telemetry_ts unchanged): nothing
    assert h.samples({301: _Node(tel, 100.0)}, 1001.0) == []
    # new status, only t changed, 2 s later: only t
    tel2 = dict(tel, t=20.4)
    assert [s[0] for s in h.samples({301: _Node(tel2, 102.0)}, 1002.0)] == ["sat.301.t"]
    # new status, nothing changed, 11 s after the first: everything again
    again = h.samples({301: _Node(tel2, 111.0)}, 1011.0)
    assert {s[0] for s in again} >= {"sat.301.sp", "sat.301.usb"}
    assert "sat.301.t" not in {s[0] for s in again}                 # t written at 1002
    # nodes without a (known) manifest are ignored
    assert h.samples({302: _Node(tel, 5.0, ""), 303: _Node(tel, 5.0, "x@1")}, 1020.0) == []


def test_sink_records_satellite_history(tmp_path):
    from cyberpunk_computer.metrics import MetricsSink
    store = Store()
    for act in satellite_message_actions(301, STATUS):
        store.dispatch(act)
    db = MetricsDatabase(tmp_path / "m.db")
    sink = MetricsSink(store, db)
    conn = db.connect()
    now = time.time()
    sink._sample_once(conn, now)
    pts = db.query_series(conn, signal_name(301, "t"), now - 5, now + 5, "raw")
    assert [p.last for p in pts] == [21.4]
    assert db.query_series(conn, signal_name(301, "usb"), now - 5, now + 5, "raw")[0].last == 0.0
    sink._sample_once(conn, now + 1)                                   # same status: no row
    assert len(db.query_series(conn, signal_name(301, "t"), now - 5, now + 5, "raw")) == 1


# ── API ─────────────────────────────────────────────────────────────────────

def _serve(app):
    import uvicorn
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                           loop="asyncio"))
    server.install_signal_handlers = lambda: None
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    return server, t, port


def _get(port, path, token="tok"):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                 headers={"Authorization": "Bearer " + token} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_api_manifests_and_history(tmp_path):
    from cyberpunk_computer.api import app as app_mod

    db = MetricsDatabase(tmp_path / "m.db")
    conn = db.connect()
    now = time.time()
    db.write_samples(conn, [(signal_name(301, "t"), now - 30, 20.5),
                            (signal_name(301, "t"), now - 10, 21.0),
                            (signal_name(301, "h"), now - 10, 40.0),
                            (signal_name(302, "t"), now - 10, 5.0)])

    class _Bridge:
        def latest_snapshot(self):
            return {"state": {"satellites": {"nodes": {"301": {"manifest": "airmate@1"}}}}}

        def attach_loop(self, loop):
            pass

    app = app_mod.create_app(_Bridge(), db=db, auth_token="tok")
    server, th, port = _serve(app)
    try:
        assert _get(port, "/api/v1/satellites/manifests", token=None)[0] == 401
        st, body = _get(port, "/api/v1/satellites/manifests")
        assert st == 200 and body["manifests"]["airmate@1"]["id"] == "airmate"
        st, body = _get(port, "/api/v1/satellites/301/history?metric=t,h&range=15m")
        assert st == 200 and body["manifest"] == "airmate@1" and body["resolution"] == "1m"
        st, body = _get(port, "/api/v1/satellites/301/history?metric=t,h&range=15m&res=raw")
        assert [p["avg"] for p in body["series"]["t"]] == [20.5, 21.0]
        assert [p["avg"] for p in body["series"]["h"]] == [40.0]
        assert _get(port, "/api/v1/satellites/301/history?metric=t&range=2y")[0] == 400
        assert _get(port, "/api/v1/satellites/301/history?metric=a.b")[0] == 400
        assert _get(port, "/api/v1/satellites/301/history?metric=t&res=5m")[0] == 400
        assert _get(port, "/api/v1/satellites/301/history?metric=t", token=None)[0] == 401
    finally:
        server.should_exit = True
        th.join(5)


# ── sync tool ───────────────────────────────────────────────────────────────

def test_sync_tool_vendors_and_checks(tmp_path):
    pytest.importorskip("jsonschema")
    import importlib.util
    spec = importlib.util.spec_from_file_location("sync_tool", REPO / "tools" / "sync_satellite_manifests.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    src = tmp_path / "sat" / "manifest"
    src.mkdir(parents=True)
    (src / "airmate.v1.json").write_text(json.dumps(AIRMATE))
    (src / "schema.json").write_text((VENDORED / "schema.json").read_text())
    dest = tmp_path / "vendor"
    assert tool.main(["--from", str(src.parent), "--dest", str(dest), "--check"]) == 1
    assert tool.main(["--from", str(src.parent), "--dest", str(dest)]) == 0
    assert json.loads((dest / "airmate.v1.json").read_text()) == AIRMATE
    assert "airmate.v1.json" in json.loads((dest / "SOURCES.json").read_text())
    assert tool.main(["--from", str(src.parent), "--dest", str(dest), "--check"]) == 0
    bad = _manifest()
    bad["controls"][1]["command"]["name"] = "no_such_cmd"
    (src / "airmate.v1.json").write_text(json.dumps(bad))
    assert tool.main(["--from", str(src.parent), "--dest", str(dest)]) == 2
    assert json.loads((dest / "airmate.v1.json").read_text()) == AIRMATE   # untouched


def test_process_registry_loads_vendored_dir(monkeypatch):
    set_registry(None)
    monkeypatch.delenv("BACKEND_SATELLITE_MANIFESTS", raising=False)
    assert "airmate@1" in get_registry().manifests
