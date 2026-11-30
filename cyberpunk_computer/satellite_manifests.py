"""Satellite UI manifests (docs/SATELLITES.md §8).

A manifest is a declarative JSON file owned by the satellite's repository
(e.g. prius-airmate-satellite ``manifest/airmate.v1.json``, format described
by its ``manifest/schema.json``) that lists the satellite's telemetry keys
(label, unit, kind, history flag) and its controls mapped onto car REST
commands. The car vendors manifests into ``satellites/manifests/<id>.v<n>.json``
(``tools/sync_satellite_manifests.py``); this module loads them and:

* resolves the manifest of a node: the session-once telemetry key ``ui``
  (``"airmate@1"``, latched like ``ver``) when that manifest is known, else
  the lowest version of a manifest whose ``match_caps`` meets the node's caps
  (firmware older than the ``ui`` key predates any later version);
* turns telemetry into history samples (``history: true`` metrics; numbers
  x ``scale``, bools 0/1, enums by option index, bitmasks as the integer),
  recorded by :class:`SatelliteHistory` into the metrics store as signals
  ``sat.<sat_id>.<key>``.

Light module (stdlib only): the state reducer imports it to fill
``SatelliteNode.manifest``. Directory: ``BACKEND_SATELLITE_MANIFESTS`` or
``<repo>/satellites/manifests``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

ENV_DIR = "BACKEND_SATELLITE_MANIFESTS"
DEFAULT_DIR = Path(__file__).resolve().parent.parent / "satellites" / "manifests"
FORMAT = 1
FILE_RE = re.compile(r"^([a-z0-9][a-z0-9_-]{0,31})\.v([1-9][0-9]*)\.json$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
KEY_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")
COMMAND_RE = re.compile(r"^[a-z0-9_]{1,64}$")
METRIC_KINDS = ("number", "bool", "enum", "bitmask", "text")
CONTROL_TYPES = ("switch", "enum", "number", "button")
FIELD_TYPES = ("switch", "enum", "number", "text")
TONES = ("green", "amber", "red", "cyan", "violet", "dim")

# History sampling (SatelliteHistory): a new status is recorded when a value
# changed or at least this long after the metric's previous sample.
HISTORY_MIN_INTERVAL_S = 10.0


class ManifestError(ValueError):
    """A manifest file that cannot be used."""


def manifest_id(m: Mapping[str, Any]) -> str:
    """``<id>@<version>`` (what a satellite announces in ``ui``)."""
    return f"{m['id']}@{m['version']}"


def signal_name(sat_id: int, key: str) -> str:
    """Metrics-store signal of one satellite metric."""
    return f"sat.{int(sat_id)}.{key}"


# ── validation (semantic; the JSON Schema covers the shape) ─────────────────

def _placeholders(value: Any) -> Iterable[str]:
    if isinstance(value, str) and value.startswith("$"):
        yield value
    elif isinstance(value, dict) and "$metric" in value:
        # {"$metric": key, "default": v}: current value with a fallback
        yield f"$metric.{value['$metric']}" if isinstance(value["$metric"], str) else "$metric."
        if set(value) - {"$metric", "default"}:
            yield "$metric{...}"
    elif isinstance(value, dict):
        for v in value.values():
            yield from _placeholders(v)
    elif isinstance(value, list):
        for v in value:
            yield from _placeholders(v)


def _value_fits(metric: Mapping[str, Any], v: Any) -> bool:
    """Can ``v`` be a (raw) value of ``metric``? (visibility clauses)"""
    kind = metric.get("kind")
    if kind == "enum":
        return any(isinstance(o, dict) and o.get("value") == v and type(o.get("value")) is type(v)
                   for o in metric.get("options") or ())
    if kind == "bool":
        return isinstance(v, bool)
    if isinstance(v, bool):
        return False
    if kind == "number":
        return isinstance(v, (int, float))
    if kind == "bitmask":
        return isinstance(v, int)
    return isinstance(v, str)


def visibility_clauses(ctl: Mapping[str, Any]) -> List[Any]:
    """The ``visible_when`` clauses of a control (a single clause or a list; [] = always)."""
    vw = ctl.get("visible_when")
    if vw is None:
        return []
    return list(vw) if isinstance(vw, list) else [vw]


def control_visible(ctl: Mapping[str, Any], m: Mapping[str, Any], telemetry: Mapping[str, Any]) -> bool:
    """Is a control shown for this telemetry? (reference for the dashboard)

    Every clause must hold; a metric whose value is unknown (absent without a
    default, or of the wrong type) hides the control.
    """
    metrics = {met.get("key"): met for met in m.get("metrics") or ()}
    for c in visibility_clauses(ctl):
        met = metrics.get(c.get("metric"))
        if met is None:
            return False
        v = telemetry.get(met["key"], met.get("default"))
        if v is None or not _value_fits(met, v):
            return False
        if "in" in c and not any(v == x and type(v) is type(x) for x in c["in"]):
            return False
        if "not_in" in c and any(v == x and type(v) is type(x) for x in c["not_in"]):
            return False
    return True


def option_command(ctl: Mapping[str, Any], value: Any) -> Mapping[str, Any]:
    """Command of an enum control for ``value``: the option's own, else the control's."""
    for o in ctl.get("options") or ():
        if isinstance(o, dict) and o.get("value") == value and "command" in o:
            return o["command"]
    return ctl["command"]


def fill_params(command: Mapping[str, Any], m: Mapping[str, Any], *, sat_id: int,
                value: Any = None, fields: Optional[Mapping[str, Any]] = None,
                telemetry: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Command params with placeholders filled (reference for the dashboard).

    ``$sat_id``, ``$value``, ``$field.<id>``, ``$metric.<key>`` and
    ``{"$metric": key, "default": v}``; a placeholder that resolves to None or
    "" drops the param.
    """
    metrics = {met.get("key"): met for met in m.get("metrics") or ()}
    tel = telemetry or {}

    def metric_value(key: str) -> Any:
        met = metrics.get(key)
        if met is None:
            return None
        v = tel.get(key, met.get("default"))
        return v if v is not None and _value_fits(met, v) else None

    def fill(v: Any) -> Any:
        if v == "$sat_id":
            return sat_id
        if v == "$value":
            return value
        if isinstance(v, str) and v.startswith("$field."):
            return (fields or {}).get(v[7:])
        if isinstance(v, str) and v.startswith("$metric."):
            return metric_value(v[8:])
        if isinstance(v, dict) and "$metric" in v:
            cur = metric_value(v["$metric"])
            return cur if cur is not None else v.get("default")
        return v

    out: Dict[str, Any] = {}
    for k, v in (command.get("params") or {}).items():
        x = fill(v)
        if x is None or x == "":
            continue
        out[k] = x
    return out


def validate_manifest(m: Any, known_commands: Optional[Iterable[str]] = None) -> List[str]:
    """Problems found in a manifest (empty list = usable).

    Checks what the JSON Schema cannot: unique keys/ids, references between
    sections (overview, health, notes, control values, ``visible_when``
    metrics and values), command placeholders (also of enum options with
    their own command) and, with ``known_commands``, that every command
    exists on this car.
    """
    errs: List[str] = []
    if not isinstance(m, dict):
        return ["manifest is not an object"]
    if m.get("format") != FORMAT:
        errs.append(f"format must be {FORMAT}")
    if not isinstance(m.get("id"), str) or not SLUG_RE.match(m["id"]):
        errs.append("id must be a slug")
    ver = m.get("version")
    if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
        errs.append("version must be an integer >= 1")
    if not isinstance(m.get("title"), str) or not m["title"]:
        errs.append("title missing")

    metrics = m.get("metrics")
    keys: Dict[str, Dict[str, Any]] = {}
    if not isinstance(metrics, list) or not metrics:
        errs.append("metrics must be a non-empty list")
        metrics = []
    for i, met in enumerate(metrics):
        where = f"metrics[{i}]"
        if not isinstance(met, dict):
            errs.append(f"{where} is not an object")
            continue
        key = met.get("key")
        if not isinstance(key, str) or not KEY_RE.match(key):
            errs.append(f"{where}.key invalid")
            continue
        where = f"metric '{key}'"
        if key in keys:
            errs.append(f"{where} defined twice")
        keys[key] = met
        kind = met.get("kind")
        if kind not in METRIC_KINDS:
            errs.append(f"{where}: kind must be one of {', '.join(METRIC_KINDS)}")
        if not isinstance(met.get("label"), str) or not met["label"]:
            errs.append(f"{where}: label missing")
        if kind == "enum":
            opts = met.get("options")
            if not isinstance(opts, list) or not opts or not all(
                    isinstance(o, dict) and "value" in o for o in opts):
                errs.append(f"{where}: enum needs options [{{value, label}}]")
        if kind == "bitmask":
            bits = met.get("bits")
            if not isinstance(bits, list) or not bits or not all(
                    isinstance(b, dict) and isinstance(b.get("bit"), int) and b["bit"] > 0
                    for b in bits):
                errs.append(f"{where}: bitmask needs bits [{{bit, label}}]")
        if kind == "text" and met.get("history"):
            errs.append(f"{where}: text metrics cannot have history")
        scale = met.get("scale")
        if scale is not None and (isinstance(scale, bool) or not isinstance(scale, (int, float))):
            errs.append(f"{where}: scale must be a number")

    ov = m.get("overview") or {}
    if not isinstance(ov, dict):
        errs.append("overview must be an object")
        ov = {}
    for ref in [ov.get("hero"), ov.get("state")] + list(ov.get("charts") or []):
        if ref is not None and ref not in keys:
            errs.append(f"overview refers to unknown metric '{ref}'")
    if ov.get("state") in keys and keys[ov["state"]].get("kind") != "enum":
        errs.append("overview.state must be an enum metric")
    for ref in ov.get("charts") or []:
        if ref in keys and not keys[ref].get("history"):
            errs.append(f"overview chart '{ref}' has no history")
    health = m.get("health")
    if health is not None:
        hk = health.get("key") if isinstance(health, dict) else None
        if hk not in keys or keys[hk].get("kind") != "bool":
            errs.append("health.key must be a bool metric")

    def check_cond(c: Any, where: str) -> None:
        if not isinstance(c, dict):
            errs.append(f"{where}: condition must be an object")
            return
        for sub in ("all", "any"):
            if sub in c:
                for j, cc in enumerate(c[sub] or []):
                    check_cond(cc, f"{where}.{sub}[{j}]")
        if "key" in c and c["key"] not in keys:
            errs.append(f"{where}: unknown metric '{c['key']}'")
        if not any(k in c for k in ("all", "any", "key")):
            errs.append(f"{where}: condition needs key, all or any")

    for i, note in enumerate(m.get("notes") or []):
        if not isinstance(note, dict) or not isinstance(note.get("text"), str):
            errs.append(f"notes[{i}] needs text")
            continue
        check_cond(note.get("when"), f"notes[{i}].when")

    known = set(known_commands) if known_commands is not None else None
    ids = set()
    for i, ctl in enumerate(m.get("controls") or []):
        if not isinstance(ctl, dict):
            errs.append(f"controls[{i}] is not an object")
            continue
        cid = ctl.get("id")
        if not isinstance(cid, str) or not SLUG_RE.match(cid):
            errs.append(f"controls[{i}].id invalid")
            continue
        where = f"control '{cid}'"
        if cid in ids:
            errs.append(f"{where} defined twice")
        ids.add(cid)
        ctype = ctl.get("type")
        if ctype not in CONTROL_TYPES:
            errs.append(f"{where}: type must be one of {', '.join(CONTROL_TYPES)}")
        if ctype in ("switch", "enum", "number") and ctl.get("value") is not None \
                and ctl["value"] not in keys:
            errs.append(f"{where}: value refers to unknown metric '{ctl['value']}'")
        if ctype == "enum" and not ctl.get("options"):
            errs.append(f"{where}: enum needs options")
        vw = ctl.get("visible_when")
        if vw is not None:
            clauses = visibility_clauses(ctl)
            if not clauses:
                errs.append(f"{where}: visible_when needs at least one clause")
            for j, c in enumerate(clauses):
                cw = f"{where}: visible_when[{j}]"
                if not isinstance(c, dict):
                    errs.append(f"{cw} is not an object")
                    continue
                met = keys.get(c.get("metric"))
                if met is None:
                    errs.append(f"{cw}: unknown metric '{c.get('metric')}'")
                    continue
                ops = [k for k in ("in", "not_in") if k in c]
                if len(ops) != 1 or set(c) - {"metric", "in", "not_in"}:
                    errs.append(f"{cw}: needs metric and exactly one of in / not_in")
                    continue
                vals = c[ops[0]]
                if not isinstance(vals, list) or not vals:
                    errs.append(f"{cw}: {ops[0]} must be a non-empty list")
                    continue
                for v in vals:
                    if not _value_fits(met, v):
                        errs.append(f"{cw}: {v!r} is not a valid value of metric '{met['key']}'")
        if ctype == "number" and not all(isinstance(ctl.get(k), (int, float)) for k in ("min", "max")):
            errs.append(f"{where}: number needs min and max")
        fields = ctl.get("fields") or []
        if fields and ctype != "button":
            errs.append(f"{where}: only buttons have fields")
        fids = set()
        for j, f in enumerate(fields):
            if not isinstance(f, dict) or not isinstance(f.get("id"), str) \
                    or f.get("type") not in FIELD_TYPES:
                errs.append(f"{where}: fields[{j}] needs id and type ({', '.join(FIELD_TYPES)})")
                continue
            fids.add(f["id"])
            if f.get("pattern") is not None:
                try:
                    re.compile(f["pattern"])
                except re.error as exc:
                    errs.append(f"{where}: field '{f['id']}' pattern: {exc}")
        cmds = [(where, ctl.get("command"))]
        for o in ctl.get("options") or ():
            if isinstance(o, dict) and "command" in o:
                if ctype != "enum":
                    errs.append(f"{where}: only enum options have a command")
                cmds.append((f"{where} option {o.get('value')!r}", o["command"]))
        for cw, cmd in cmds:
            if not isinstance(cmd, dict) or not isinstance(cmd.get("name"), str) \
                    or not COMMAND_RE.match(cmd["name"]):
                errs.append(f"{cw}: command.name missing")
                continue
            if known is not None and cmd["name"] not in known:
                errs.append(f"{cw}: unknown car command '{cmd['name']}'")
            params = cmd.get("params", {})
            if not isinstance(params, dict):
                errs.append(f"{cw}: command.params must be an object")
                continue
            for ph in _placeholders(params):
                if ph == "$sat_id":
                    continue
                if ph == "$value":
                    if ctype == "button":
                        errs.append(f"{cw}: a button has no $value")
                    continue
                if ph.startswith("$field."):
                    if ph[7:] not in fids:
                        errs.append(f"{cw}: {ph} names no field")
                    continue
                if ph.startswith("$metric."):
                    if ph[8:] not in keys:
                        errs.append(f"{cw}: {ph} names no metric")
                    continue
                errs.append(f"{cw}: unknown placeholder {ph}")
    for ref in ov.get("controls") or []:
        if ref not in ids:
            errs.append(f"overview refers to unknown control '{ref}'")
    return errs


# ── history encoding ────────────────────────────────────────────────────────

def history_metrics(m: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    return [met for met in m.get("metrics", ()) if met.get("history") and met.get("kind") != "text"]


def encode_history_value(metric: Mapping[str, Any], telemetry: Mapping[str, Any]) -> Optional[float]:
    """Numeric history value of ``metric`` in a telemetry dict (None = skip).

    An absent key reads as the metric's ``default`` (the satellite leaves
    defaults out); absent without a default = nothing to record.
    """
    key = metric["key"]
    value = telemetry.get(key, metric.get("default"))
    if value is None:
        return None
    kind = metric.get("kind")
    if kind == "bool":
        return (1.0 if value else 0.0) if isinstance(value, bool) else None
    if isinstance(value, bool):
        return None
    if kind == "number":
        if not isinstance(value, (int, float)) or value != value:
            return None
        scale = metric.get("scale", 1)
        return float(value) * float(scale)
    if kind == "enum":
        for i, opt in enumerate(metric.get("options") or ()):
            if opt.get("value") == value:
                return float(i)
        return None
    if kind == "bitmask":
        return float(value) if isinstance(value, int) else None
    return None


# ── registry ────────────────────────────────────────────────────────────────

class ManifestRegistry:
    """The vendored manifests, keyed by ``<id>@<version>``."""

    def __init__(self, manifests: Optional[Iterable[Mapping[str, Any]]] = None) -> None:
        self.manifests: Dict[str, Dict[str, Any]] = {}
        self.errors: Dict[str, List[str]] = {}
        self.directory: Optional[str] = None
        for m in manifests or ():
            self.add(m)

    def add(self, m: Mapping[str, Any], source: str = "<memory>",
            known_commands: Optional[Iterable[str]] = None) -> bool:
        errs = validate_manifest(m, known_commands)
        if errs:
            self.errors[source] = errs
            return False
        self.manifests[manifest_id(m)] = dict(m)
        return True

    @classmethod
    def load_dir(cls, path: str | os.PathLike, known_commands: Optional[Iterable[str]] = None
                 ) -> "ManifestRegistry":
        reg = cls()
        reg.directory = str(path)
        p = Path(path)
        if not p.is_dir():
            logger.warning("Satellite manifests: %s not found; no satellite cards", p)
            return reg
        for f in sorted(p.iterdir()):
            match = FILE_RE.match(f.name)
            if not match:
                continue
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                reg.errors[f.name] = [f"unreadable: {exc}"]
                continue
            if isinstance(m, dict) and (m.get("id") != match.group(1)
                                        or m.get("version") != int(match.group(2))):
                reg.errors[f.name] = ["file name does not match id/version"]
                continue
            reg.add(m, f.name, known_commands)
        for name, errs in reg.errors.items():
            logger.error("Satellite manifest %s rejected: %s", name, "; ".join(errs))
        logger.info("Satellite manifests loaded from %s: %s", p,
                    ", ".join(sorted(reg.manifests)) or "none")
        return reg

    def get(self, mid: str) -> Optional[Dict[str, Any]]:
        return self.manifests.get(mid)

    def resolve(self, ui: Any, caps: Iterable[str] = ()) -> str:
        """Manifest id for a node: its ``ui`` key if known, else by caps ("" = none).

        An announced but unknown ``ui`` (a newer manifest the car has not
        vendored yet) resolves to "": its keys or commands may differ from
        the versions the car knows.
        """
        if isinstance(ui, str) and ui:
            return ui if ui in self.manifests else ""
        capset = set(caps or ())
        if not capset:
            return ""
        best: Optional[Tuple[str, int]] = None
        for m in self.manifests.values():
            if capset.intersection(m.get("match_caps") or ()):
                cand = (m["id"], m["version"])
                if best is None or cand < best:
                    best = cand
        return f"{best[0]}@{best[1]}" if best else ""


_lock = threading.Lock()
_registry: Optional[ManifestRegistry] = None


def _known_commands() -> Optional[List[str]]:
    try:
        from .api.commands import COMMANDS
    except Exception:   # API deps missing (e.g. the MFD Pi): skip the command check
        return None
    return list(COMMANDS)


def get_registry() -> ManifestRegistry:
    """The process-wide registry, loaded on first use."""
    global _registry
    with _lock:
        if _registry is None:
            _registry = ManifestRegistry.load_dir(os.environ.get(ENV_DIR) or DEFAULT_DIR,
                                                  _known_commands())
        return _registry


def set_registry(reg: Optional[ManifestRegistry]) -> None:
    """Replace the process-wide registry (tests; None = reload on next use)."""
    global _registry
    with _lock:
        _registry = reg


def resolve_manifest(ui: Any, caps: Iterable[str] = ()) -> str:
    return get_registry().resolve(ui, caps)


# ── history recorder (runs on the metrics sink thread) ──────────────────────

class SatelliteHistory:
    """Samples ``history: true`` metrics of manifest-backed nodes.

    Called with every state snapshot (1 Hz from the metrics sink). A node is
    sampled only when a new status arrived (``telemetry_ts`` moved); a metric
    is written when its value changed or ``min_interval`` passed since its
    last sample. Rows go to the same raw tier as the vehicle signals and
    follow its rollups and retention.
    """

    def __init__(self, registry: Optional[ManifestRegistry] = None,
                 min_interval: float = HISTORY_MIN_INTERVAL_S) -> None:
        self._registry = registry
        self._min_interval = min_interval
        self._seen_ts: Dict[int, float] = {}
        self._last: Dict[str, Tuple[float, float]] = {}   # signal -> (ts, value)

    def samples(self, nodes: Mapping[int, Any], ts: float) -> List[Tuple[str, float, float]]:
        reg = self._registry or get_registry()
        out: List[Tuple[str, float, float]] = []
        for sat_id, node in (nodes or {}).items():
            mid = getattr(node, "manifest", "") or ""
            tel_ts = getattr(node, "telemetry_ts", 0.0) or 0.0
            if not mid or not tel_ts or self._seen_ts.get(sat_id) == tel_ts:
                continue
            self._seen_ts[sat_id] = tel_ts
            m = reg.get(mid)
            if m is None:
                continue
            tel = getattr(node, "telemetry", None) or {}
            for met in history_metrics(m):
                value = encode_history_value(met, tel)
                if value is None:
                    continue
                sig = signal_name(sat_id, met["key"])
                prev = self._last.get(sig)
                if prev is not None and prev[1] == value and ts - prev[0] < self._min_interval:
                    continue
                self._last[sig] = (ts, value)
                out.append((sig, ts, value))
        return out
