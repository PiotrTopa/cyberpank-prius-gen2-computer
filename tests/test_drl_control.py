"""DRL rule: relay 1 on satellite 106 iff gear != PARK and no other lamp is on."""
from dataclasses import replace

from cyberpunk_computer.state.app_state import AppState, GearPosition, SatelliteNode
from cyberpunk_computer.state.rules.drl_control import DrlControlRule, drl_wanted


class _Store:
    def __init__(self, state):
        self.state = state


def _state(gear=GearPosition.DRIVE, online=True, **lamps):
    s = AppState()
    s = replace(s, vehicle=replace(s.vehicle, gear=gear),
                dynamics=replace(s.dynamics, **lamps))
    nodes = dict(s.satellites.nodes)
    nodes[106] = SatelliteNode(device_id=106, name="drl", online=online)
    return replace(s, satellites=replace(s.satellites, nodes=nodes))


def _rule():
    sent, t = [], [0.0]
    rule = DrlControlRule(send=sent.append, clock=lambda: t[0])
    return rule, sent, t


def test_policy():
    assert drl_wanted(_state(GearPosition.DRIVE))
    assert drl_wanted(_state(GearPosition.REVERSE))
    assert drl_wanted(_state(GearPosition.NEUTRAL))
    assert drl_wanted(_state(GearPosition.B))
    assert not drl_wanted(_state(GearPosition.PARK))
    for lamp in ({"parking_lights": True}, {"low_beam": True}, {"high_beam": True},
                 {"fog_front": True}, {"headlight_state": "PARK"}):
        assert not drl_wanted(_state(GearPosition.DRIVE, **lamp)), lamp


def test_sends_on_mismatch_and_stops_when_reported():
    rule, sent, t = _rule()
    st = _state(GearPosition.DRIVE)
    store = _Store(st)
    rule.evaluate(None, st, store)
    assert sent == [{"cmd": "RELAY", "ch": 1, "val": True}]
    rule.evaluate(st, st, store)               # throttled
    assert len(sent) == 1
    rule.on_satellite({"cmd": "STATUS", "relay": [True, False, False, False]})
    t[0] = 10.0
    rule.evaluate(st, st, store)               # in sync: nothing
    assert len(sent) == 1


def test_resends_after_satellite_reboot():
    rule, sent, t = _rule()
    st = _state(GearPosition.DRIVE)
    store = _Store(st)
    rule.on_satellite({"cmd": "STATUS", "relay": [True, False, False, False]})
    rule.evaluate(None, st, store)
    assert sent == []
    t[0] = 5.0
    rule.on_satellite({"cmd": "STATUS", "relay": [False, False, False, False]})
    assert sent == [{"cmd": "RELAY", "ch": 1, "val": True}]


def test_turns_off_with_lamps_and_park():
    rule, sent, t = _rule()
    store = _Store(_state(GearPosition.DRIVE, low_beam=True))
    rule.evaluate(None, store.state, store)    # reported unknown -> sends OFF
    assert sent == [{"cmd": "RELAY", "ch": 1, "val": False}]
    t[0] = 5.0
    rule.on_satellite({"cmd": "STATUS", "relay": [True, False, False, False]})
    assert sent[-1] == {"cmd": "RELAY", "ch": 1, "val": False} and len(sent) == 2
    store.state = _state(GearPosition.PARK)
    rule.on_satellite({"cmd": "RELAY", "res": "OK", "ch": 1, "val": False})
    assert len(sent) == 2


def test_offline_satellite_gets_nothing():
    rule, sent, t = _rule()
    st = _state(GearPosition.DRIVE, online=False)
    rule.evaluate(None, st, _Store(st))
    assert sent == []
