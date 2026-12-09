"""Turn-signal intent from the light satellite's lamp inputs (io/turn_signal.py).

Timings are the ones measured on the car 2026-12-09: 0.33 s lit, 0.34 s dark,
hazards = both inputs in one event, some change events lost on the way.
"""

from cyberpunk_computer.io.turn_signal import (
    HOLD_S, LIGHT_SATELLITE_STALE_S, LightSatelliteTurnSignals, TurnSignalTracker)

ON, OFF = 0.33, 0.34


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Rig:
    """Feeds satellite frames and samples the resulting vehicle fields at 20 Hz."""

    def __init__(self):
        self.clock = Clock()
        self.sat = LightSatelliteTurnSignals(left_in=2, right_in=4, clock=self.clock)
        self.fields = {}
        self.history = []                      # (t, turn_signal) at every change

    def _apply(self, actions):
        for a in actions:
            before = self.fields.get("turn_signal")
            self.fields.update(a.vehicle)
            if "turn_signal" in a.vehicle and a.vehicle["turn_signal"] != before:
                self.history.append((round(self.clock.t - 1000.0, 2), a.vehicle["turn_signal"]))

    def event(self, left, right):
        self._apply(self.sat.on_satellite({"evt": "INPUTS", "val": [False, left, False, right]}))

    def status(self, left=False, right=False):
        self._apply(self.sat.on_satellite({"cmd": "STATUS", "relay": [False] * 4,
                                           "inputs": [False, left, False, right]}))

    def wait(self, seconds):
        end = self.clock.t + seconds
        while self.clock.t < end - 1e-9:
            self.clock.t = min(end, self.clock.t + 0.05)
            self._apply(self.sat.tick())

    def blink(self, left, right, n, lose=()):
        """n flashes; ``lose`` = indexes of lost events (2k = lit k, 2k+1 = dark k)."""
        for k in range(n):
            if 2 * k not in lose:
                self.event(left, right)
            self.wait(ON)
            if 2 * k + 1 not in lose:
                self.event(False, False)
            self.wait(OFF)

    @property
    def signal(self):
        return self.fields.get("turn_signal")


def test_unknown_until_the_satellite_reports():
    r = Rig()
    r.wait(1.0)
    assert r.fields == {"turn_signal": None, "turn_lamp_left": None, "turn_lamp_right": None,
                        "turn_signal_source": None}
    r.status()
    assert r.fields == {"turn_signal": None, "turn_lamp_left": False, "turn_lamp_right": False,
                        "turn_signal_source": "light_satellite"}


def test_left_is_one_steady_state_through_the_blink():
    r = Rig()
    r.status()
    r.blink(True, False, 15)
    assert r.history == [(0.0, "left")]                 # set at the first flash, never dropped
    r.wait(HOLD_S)
    assert r.history[-1][1] is None and len(r.history) == 2
    # off HOLD_S after the last flash ended
    assert abs(r.history[-1][0] - (14 * (ON + OFF) + ON + HOLD_S)) < 0.11


def test_right_and_raw_lamp_levels():
    r = Rig()
    r.event(False, True)
    assert r.signal == "right" and r.fields["turn_lamp_right"] is True and r.fields["turn_lamp_left"] is False
    r.wait(ON)
    r.event(False, False)
    assert r.signal == "right" and r.fields["turn_lamp_right"] is False


def test_hazard_is_steady_and_never_a_side():
    r = Rig()
    r.status()
    r.blink(True, True, 12)
    r.wait(HOLD_S + 0.2)
    assert [s for _, s in r.history] == ["hazard", None]


def test_lost_events_do_not_break_the_state():
    # lost: a "lit" (dark phase looks 1.01 s), a "dark" (lit phase looks 1.0 s), both in a row
    r = Rig()
    r.status()
    r.blink(True, False, 20, lose={6, 13, 22, 23})
    assert r.history == [(0.0, "left")]
    r.wait(HOLD_S + 0.1)
    assert r.signal is None


def test_lost_final_dark_event_does_not_stick():
    r = Rig()
    r.status()
    r.blink(False, True, 5, lose={9})                   # the last "dark" never arrives
    r.wait(2.0)
    assert r.signal is None                             # not held until the next STATUS
    assert r.fields["turn_lamp_right"] is True          # raw level: as last reported
    r.wait(3.0)
    r.status()                                          # the late "dark" does not signal again
    assert r.fields["turn_lamp_right"] is False and r.signal is None
    assert [x for _, x in r.history] == ["right", None]


def test_side_change_and_hazard_transitions():
    r = Rig()
    r.status()
    r.blink(True, False, 4)
    r.blink(False, True, 4)                             # left -> right: no hazard in between
    r.blink(True, True, 4)                              # right -> hazards
    r.blink(True, False, 6)                             # hazards -> left
    r.wait(HOLD_S + 0.1)
    assert [s for _, s in r.history] == ["left", "right", "hazard", "left", None]


def test_status_reports_keep_the_source_and_silence_drops_it():
    r = Rig()
    for _ in range(4):
        r.status()
        r.wait(5.0)
    assert r.fields["turn_signal_source"] == "light_satellite"
    r.wait(LIGHT_SATELLITE_STALE_S)
    assert r.fields == {"turn_signal": None, "turn_lamp_left": None, "turn_lamp_right": None,
                        "turn_signal_source": None}


def test_other_frames_and_bad_payloads_are_ignored():
    r = Rig()
    sat = r.sat
    assert sat.on_satellite({"res": "OK", "cmd": "RELAY", "ch": 1, "val": True}) == []
    assert sat.on_satellite({"evt": "INPUTS", "val": [True, True]}) == []      # too short
    assert sat.on_satellite({"evt": "INPUTS", "val": [0, 1, 0, 1]}) == []       # not booleans
    assert sat.on_satellite({"evt": "OCP", "amps": [15.2, 0.5]}) == []
    assert sat.on_satellite("junk") == []
    assert len(sat.tick()) == 1 and sat.tick() == []                            # "unknown", sent once
    assert r.fields == {}


def test_input_numbers_are_configurable():
    c = Clock()
    sat = LightSatelliteTurnSignals(left_in=1, right_in=3, clock=c)
    acts = sat.on_satellite({"evt": "INPUTS", "val": [True, False, False, False]})
    assert acts[0].vehicle["turn_signal"] == "left"
    try:
        LightSatelliteTurnSignals(left_in=2, right_in=2)
    except ValueError:
        pass
    else:
        raise AssertionError("same input for both sides accepted")


def test_tracker_defaults_bridge_the_legal_slowest_blink():
    tr = TurnSignalTracker()
    t = 0.0
    tr.observe(True, None, t, "x")
    for _ in range(5):                                  # 60/min, 30 % duty: 0.3 s lit, 0.7 s dark
        t += 0.3; tr.observe(False, None, t, "x")
        assert tr.intent(t + 0.69) == "left"
        t += 0.7; tr.observe(True, None, t, "x")
    assert tr.intent(t) == "left"
