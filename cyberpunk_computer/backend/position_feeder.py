"""
Prius vehicle feeder: GNSS fixes, vehicle motion, driver controls and body
signals -> roadsense ``mapd``.

Since lane L44 (2026-11-20) the receiver is chris-integrator (the top
component of the chris layout: fusion, map box, decisions), on
``/run/chris/position.sock`` (an alias of its ``feed.sock``); legacy roadsense
mapd on ``/run/roadsense/position.sock`` is the fallback of the default
``rundir`` list (a rollback). The integrator's hello lists the vehicle input
API 1.1 types, so the full set goes out. What this feeder does NOT rely on
there: error replies (the integrator sends none yet; they are only counted)
and ``reset`` (listed in its ``accepts`` and sent after a synthetic session as
before, but the integrator of L39..L43 ignores it: the position of a finished
synthetic drive lingers until real fixes replace it; the scene feed's
``SyntheticTaint`` marks that, from ``map.input.gnss.source``).

roadsense owns all position filtering, dead reckoning and map matching and
decides what it does with the rest (roadsense docs/VEHICLE_API.md: vehicle
input API 1.1, a superset of the position input API v1). This module only
delivers raw inputs to ``<rundir>/position.sock``. What goes out depends on
the roadsense at the other end, read from its hello reply on every connection:

* an older roadsense (``accepts`` without ``controls``, or no reply): ``gnss``,
  ``motion`` (speed, gear, the yaw inputs chosen by ``BACKEND_POSITION_YAW``)
  and ``reset``, exactly as before;
* vehicle input API 1.1: ``motion`` with every motion signal the car has
  (speed, gear, wheel speeds, steering angle, yaw rate, accelerations) and a
  ``quality`` per signal, ``controls`` (brake, accelerator, cruise, turn
  signal hook), ``body`` (lamps, door, outside temperature), the static
  ``vehicle`` description once per connection, and ``objects`` for range
  sensors (hook, nothing feeds it yet);
* a receiver whose hello ``accepts`` lists ``powertrain`` (chris-integrator
  with the driver log): also ``powertrain`` (ICE on / rpm, EV mode, HV SOC
  and power), on change and at least once a second.

Data flow:

    panda reader thread ──on_frame──▶ CanMotionTap (latest 0x0B4/0x120/0x0B1/0x0B3/0x025/0x022)
    head unit ──POST /api/v1/position/gnss──▶ HeadunitGnssSource (queue)
                                                   │
                         PositionFeeder thread (motion_hz) ──PositionFeed──▶ position.sock

Rules:

* Off unless ``BACKEND_POSITION_FEEDER=1``. While on, it only runs while the
  roadsense stack is meant to be up (backend loop -> :meth:`PositionFeeder.set_active`);
  with mapd absent every message is dropped without a log line and a
  reconnect is tried at most every 2 s (a failed ``connect`` on a missing
  socket path is a few microseconds).
* Motion comes from broadcast CAN only (panda, SAFETY_SILENT). BEAN is never
  used: its copies lag the bus by 45..110 ms and more (docs/prius_can.md 0x120).
  ``ts_mono_ns`` is the panda transfer's CLOCK_MONOTONIC receipt time of the
  0x0B4 frame the speed came from (the bus-to-transfer delay is a few ms, at
  most the 20 ms read timeout), never the send time.
* Nothing stale goes out: no motion while the newest 0x0B4 is older than
  ``stale_s`` (car off, CAN dark, panda gone); a yaw field rides along only
  when its frames are within ``pair_s`` of the speed frame.
* GNSS sources: ``headunit`` (real; pushed by the head unit, see
  docs/POSITION_FEEDER.md for the exact contract), ``phone`` (the phone's own
  modem GNSS through ModemManager, backend/phone_gnss.py), ``synthetic``
  (test/demo only, never the default, suspends itself while the real car
  moves), ``none`` (motion only). An ordered list (``headunit,phone``) runs
  the real sources side by side behind a :class:`SourceSelector`: the first
  one with a fresh fix wins, with hysteresis; ``synthetic`` and ``none`` only
  stand alone. Without a usable fix the feeder sends
  ``{"type":"gnss","fix":"none"}`` (on the change and every ``none_repeat_s``)
  so mapd stays without position and roadsense runs on vision alone.

Signals (decode, verification state, sign conventions): docs/POSITION_FEEDER.md
section 3. Summary:

* ``speed_mps``  = CAN 0x0B4 (256F + G) x 0.01 km/h / 3.6, the true vehicle
  speed (verified on this car; the speedometer reads 12 % higher).
* ``gear``       = CAN 0x120 byte F low nibble 0 P, 1 R, 2 N, 3 D, 4 B
  (P/R/N/D verified, B not observed).
* ``wheel_speeds_mps`` [FL, FR, RL, RR] = CAN 0x0B1 (front) / 0x0B3 (rear),
  right = bytes A,B, left = bytes C,D, x 0.01 km/h (unit verified against
  0x0B4 on the 2026-11-13 drive; left/right labels third-party, consistent
  with the steering sign).
* ``steering_wheel_deg`` = CAN 0x025 12-bit signed (low nibble of A, B) x 1.5,
  positive = left (scale from the full-lock range; sign third-party Toyota
  convention, consistent with the wheel-speed difference). Decoder shared with
  the state's ``dynamics.steering_angle`` (``comm/can_decoder.py``).
* ``yaw_rate_rps`` (opt-in, yaw input ``gyro``) = CAN 0x022, the mean of its
  two channels ((256A + B) - 0x200, (256C + D) - 0x200) minus their standstill
  offsets, x 0.0044 rad/s per count, positive = left. The offsets (-2 / -7
  counts on 2026-11-17) follow the reading whenever the car stands for 1 s.
  mapd uses ``yaw_rate_rps`` before the wheel speeds. Not the default until
  the scale is calibrated on a full circle (docs/prius_can.md).
* CAN 0x03A is NOT a yaw rate (correlation 0.01 with the wheel-speed yaw on
  the 2026-11-13 drive).
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..comm.can_decoder import decode_steering_deg  # noqa: F401 (re-exported)
from ..comm.can_decoder import YAW_RAD_S_PER_COUNT, YAW_STANDSTILL_OFFSETS
from ..comm.can_decoder import decode_accel_counts
from ..comm.can_decoder import decode_yaw_counts as _yaw_counts
from .position_client import PositionFeed

logger = logging.getLogger(__name__)

SOURCES = ("headunit", "phone", "synthetic", "none")
REAL_SOURCES = ("headunit", "phone")        # may be combined in a priority list
YAW_INPUTS = ("wheels", "steer", "gyro")
# Default: wheel speeds only. mapd prefers them anyway; steering_wheel_deg is
# used by mapd only without wheel speeds, and its kinematic model (ratio 19.1,
# wheelbase 2.70 m) over-predicts this car's yaw by ~10 % (all speeds) to ~50 %
# (above 8 m/s) on the 2026-11-13 drive, so it is opt-in (BACKEND_POSITION_YAW).
DEFAULT_YAW_INPUTS = ("wheels",)
# "gyro" (opt-in): the yaw-rate sensor on CAN 0x022 as ``yaw_rate_rps``, which
# mapd takes before the wheel speeds. Two redundant channels, about 0.0044
# rad/s per count, positive = turning left (docs/prius_can.md; the scale is
# from the ratio to the rear wheel-speed yaw, 0.0042-0.0046, and not yet
# calibrated on a full circle, which is why it is not the default). The
# standstill offset of each channel is learned whenever the car stands.
# Scale, start offsets and the frame decode are the state decoder's
# (comm/can_decoder.py; the state shows the same sensor as dynamics.yaw_rate_dps).
# The feeder reads the frames itself because it needs them at the bus rate,
# not at the state's publish rate.
GYRO_RAD_PER_COUNT = YAW_RAD_S_PER_COUNT
GYRO_OFFSETS = YAW_STANDSTILL_OFFSETS      # counts at standstill (AB, CD), 2026-11-17
GYRO_MAX_COUNTS = 400                       # |value| beyond this (1.76 rad/s) is not a yaw rate
FIXES = ("none", "2d", "3d", "dgps", "rtk", "dr")
GEARS = ("P", "R", "N", "D", "B")

MOTION_TAG = "prius-can"
SYNTHETIC_TAG = "synthetic"
HEADUNIT_TAG = "headunit"

DEFAULT_ROUTE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data",
                             "position_route_opole.json")

# Prius NHW20 nominal geometry (the same nominal values mapd uses by default).
TRACK_M = 1.48
WHEELBASE_M = 2.70
STEERING_RATIO = 19.1

# ── roadsense vehicle input API 1.1 (roadsense docs/VEHICLE_API.md) ──────────
# Static description of the car, sent once per connection (`vehicle` message).
# Catalogue values of the NHW20 (not measured on this car); the effective
# steering ratio is speed-dependent (21-29, docs/POSITION_FEEDER.md section 3).
VEHICLE_DESCRIPTION: Dict[str, Any] = {
    "name": "Toyota Prius NHW20",
    "wheelbase_m": WHEELBASE_M, "track_m": TRACK_M, "track_front_m": 1.505,
    "steering_ratio": STEERING_RATIO, "length_m": 4.45, "width_m": 1.725, "height_m": 1.49,
}
# Accelerations, CAN 0x023: two channels at +-45 deg (docs/prius_can.md).
ACCEL_LONG_PER_COUNT = 0.020        # m/s² per (P - Q), + = speeding up
ACCEL_LAT_PER_COUNT = 0.025         # m/s² per (P + Q), + = towards the left
ACCEL_MAX_COUNTS = 500
# Verification state of every signal as a roadsense quality (its vocabulary:
# good = act on it; uncalibrated = plausible, scale or offset not calibrated,
# roadsense may apply its own estimate; unverified = reported, not acted on).
# The yaw rate's quality depends on BACKEND_POSITION_YAW (see _motion_quality).
SIGNAL_QUALITY: Dict[str, str] = {
    "speed_mps": "good",              # 0x0B4, true speed, verified against the trip distance
    "gear": "good",                   # 0x120, P/R/N/D verified on 20 shifts (B never observed)
    "wheel_speeds_mps": "uncalibrated",   # 0x0B1/0x0B3: unit verified, read 2.2 % below 0x0B4; L/R labels third-party
    "steering_wheel_deg": "good",     # 0x025: scale verified by the lock-to-lock range; sign Toyota convention
    "accel_long_mps2": "uncalibrated",    # 0x023: scale probable (r 0.93), includes the road grade
    "accel_lat_mps2": "uncalibrated",     # 0x023: scale probable (r 0.95), reads about 0.35 m/s² high
    "brake": "good",                  # 0x230 D bit 2: 85 edges, 99 % within 1.5 s of the BEAN brake bit
    "accelerator": "unverified",      # 0x244 G / 200: third-party scaling, unchecked
    "cruise": "good",                 # 0x120 E bit 7 (engaged) + 0x5C8 C bit 4 (main switch), verified 16/17 Nov
    "cruise_set_speed_mps": "uncalibrated",   # 21D3 B: whole km/h floored from an mph-based value
    "turn_signal": "unverified",      # light satellite lamp inputs (io/turn_signal.py, 2026-12-09); not yet checked while driving
    "low_beam": "good", "parking_lights": "good", "fog_front": "good",   # 0x57F, confirmed on the car
    "high_beam": "unverified",        # 0x57F bit 0x08: public decode, seen only during a flash
    "door_open": "good",              # 0x57F D bit 7
    "outside_temp_c": "good",         # AVC-LAN E0 5D F7 (the display's own value)
    # driver-log additions (2026-12-02, docs/POSITION_FEEDER.md section 3)
    "speed_display_mps": "good",      # BEAN FE:24, the speedometer's own value (integer km/h, ~0.5 s behind 0x0B4)
    "brake_pressure": "uncalibrated",     # 0x030 E / 127: r 0.91-0.97 against deceleration, unit unknown
    # `powertrain` (sent only to a receiver whose hello accepts it)
    "engine_on": "good",              # 0x348 rpm >= 400 (the backend's engine-running threshold)
    "engine_rpm": "good",             # 0x348 C x 25: r 0.995-0.999 against BEAN FE:26, median difference 0
    "ev_mode": "unverified",          # 0x529 E bit 6: one EV episode seen, matched by AVC E4 5F B8
    "soc": "good",                    # 0x3CB (256C + D) / 2 %: r 1.000 against solicited 21CE
    "hv_power_kw": "good",            # 0x03B current x voltage: current r 0.99, slope 0.99-1.03 against 21CE
}
PROVIDES: Dict[str, List[str]] = {
    "gnss": ["lat", "lon", "hacc_m", "speed_mps", "course_deg", "sats"],
    "motion": ["speed_mps", "gear", "wheel_speeds_mps", "steering_wheel_deg", "yaw_rate_rps",
               "accel_long_mps2", "accel_lat_mps2", "speed_display_mps"],
    "controls": ["brake", "brake_pressure", "accelerator", "cruise", "cruise_set_speed_mps"],
    "body": ["low_beam", "high_beam", "parking_lights", "fog_front", "door_open", "outside_temp_c"],
    "powertrain": ["engine_on", "engine_rpm", "ev_mode", "soc", "hv_power_kw"],
}
VEHICLE_API_TYPES = ("controls", "body", "vehicle")     # in mapd's hello `accepts` = vehicle input API 1.1
POWERTRAIN_TYPE = "powertrain"      # sent only when the receiver's hello `accepts` lists it
# Brake pedal, CAN 0x030 byte E: 0..127 (127 = the largest value on every
# 2026-11-17 drive, a hard press at standstill). brake_pressure = E / 127.
BRAKE_PRESSURE_FULL = 127
# Engine turning: 0x348 rpm at or above this (the backend's engine gate uses
# rpm > 400 as well, comm/engine_gate.py).
ENGINE_ON_RPM = 400
# 0x03B comes at ~125 Hz with inverter ripple (a single frame is 0.74 kW rms
# off the 100 ms mean on the 2026-11-17 16:38 drive): the power sent is an
# exponential mean with this time constant (0.39 kW rms off).
HV_POWER_TAU_S = 0.1


@dataclass
class PositionFeederConfig:
    """Knobs of the position feeder (BACKEND_POSITION_*, backend.__main__)."""
    enabled: bool = False
    source: str = "headunit"               # headunit | phone | synthetic | none, or a priority list "headunit,phone"
    rundir: str = "/run/chris:/run/roadsense"  # position.sock: chris-integrator (L44), else legacy mapd
    motion_hz: float = 10.0                # motion messages per second (contract 5..50, 10..20 recommended)
    yaw_inputs: Tuple[str, ...] = DEFAULT_YAW_INPUTS   # yaw fields with motion: wheels, steer
    stale_s: float = 0.3                   # 0x0B4 older than this -> no motion (CAN dark)
    pair_s: float = 0.1                    # yaw frames must be this close to the speed frame
    gyro_rad_per_count: float = GYRO_RAD_PER_COUNT   # 0x022 scale ("gyro" yaw input)
    gyro_zero_after_s: float = 1.0         # standing this long -> the 0x022 offsets follow the reading
    gyro_zero_tau_s: float = 3.0           # ... with this time constant
    gear_stale_s: float = 1.0              # 0x120 older than this -> gear left out
    fix_timeout_s: float = 3.0             # no fix for this long -> "no fix" (mapd's own fix_timeout_s is 3 s)
    none_repeat_s: float = 5.0             # repeat fix "none" while there is no fix
    max_fix_age_s: float = 2.5             # head-unit fixes older than this on arrival are rejected
    link_delay_s: float = 0.02             # head unit -> backend HTTP transit, subtracted from the fix time
    max_batch: int = 20                    # fixes per POST
    status_s: float = 2.0                  # status mirror cadence (on change)
    retry_s: float = 2.0                   # mapd reconnect period
    # roadsense vehicle input API 1.1 (controls, body, vehicle description, signal quality)
    vehicle_api: bool = True               # use it when mapd's hello offers it (False = always speak v1)
    controls_repeat_s: float = 1.0         # `controls`: on every change and this often
    body_repeat_s: float = 5.0             # `body`: on every change and this often
    powertrain_repeat_s: float = 1.0       # `powertrain` (receiver accepts it): on every change and this often
    fast_stale_s: float = 0.5              # brake / pedal / gear-cruise frames older than this are left out
    slow_stale_s: float = 3.0              # 1 Hz frames (lamps, cruise main switch) older than this are left out
    state_stale_s: float = 5.0             # values pushed from the backend state older than this are left out
    camera_mount: Optional[Tuple[float, float, float]] = None   # roadsense camera x, y, z in the vehicle frame (m)
    # source selection (priority list)
    switch_up_s: float = 5.0               # a higher-priority source needs a fix this long before it takes over
    # phone source (backend/phone_gnss.py; ModemManager location)
    phone_poll_hz: float = 4.0             # GetLocation polls per second (the receiver gives 1 Hz)
    phone_refresh_rate: int = 0            # MM GpsRefreshRate while on (0 = pass every NMEA burst on)
    phone_uere_m: float = 4.0              # hacc_m = HDOP x this (no GST from the modem; typical value, not calibrated)
    phone_latency_s: float = 0.5           # fix age at receipt when the wall clock is not synced
    phone_linger_s: float = 120.0          # GNSS stays on this long after roadsense stops
    phone_retry_s: float = 5.0             # ModemManager away / error -> next try
    phone_check_s: float = 30.0            # re-check the location setup (MM restart, modem reset)
    phone_course_min_mps: float = 1.0      # receiver course left out below this speed
    # synthetic source (test/demo only)
    synthetic_route: str = ""              # route file; "" = built-in Opole loop
    synthetic_dropouts: Tuple[Tuple[float, float], ...] = ()   # (t0, t1) s since start: fix lost
    synthetic_seed: int = 1
    synthetic_gnss_hz: float = 1.0
    synthetic_gnss_sigma_m: float = 2.5
    synthetic_hacc_m: float = 5.0
    synthetic_start_m: float = 0.0         # start this far along the route
    synthetic_moving_mps: float = 0.5      # real CAN speed above this suspends the synthetic drive
    # runtime synthetic session (POST /api/v1/position/synthetic, dashboard)
    synthetic_control: bool = True         # the command exists (BACKEND_POSITION_SYNTHETIC_CONTROL)
    synthetic_session_s: float = 1800.0    # a session ends by itself after this long


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


# ── CAN decode (pure; docs/POSITION_FEEDER.md section 3) ─────────────────────

def decode_speed_kmh(data: bytes) -> Optional[float]:
    """0x0B4: (256F + G) x 0.01 km/h, the true vehicle speed."""
    if len(data) < 7:
        return None
    return ((data[5] << 8) | data[6]) * 0.01


def decode_yaw_counts(data: bytes) -> Optional[Tuple[int, int]]:
    """0x022: the two yaw-rate channels in counts, (256A + B) - 0x200 and
    (256C + D) - 0x200; positive = turning left. None when either is out of
    range (not a plausible yaw rate)."""
    y = _yaw_counts(data)
    if y is None:
        return None
    a, b = y
    if abs(a) > GYRO_MAX_COUNTS or abs(b) > GYRO_MAX_COUNTS:
        return None
    return a, b


def decode_gear(data: bytes) -> Optional[str]:
    """0x120: byte F low nibble 0 P, 1 R, 2 N, 3 D, 4 B; anything else None."""
    if len(data) < 6:
        return None
    g = data[5] & 0x0F
    return GEARS[g] if g < len(GEARS) else None


def decode_wheel_pair_kmh(data: bytes) -> Optional[Tuple[float, float]]:
    """0x0B1 / 0x0B3: (right, left) = (256A + B, 256C + D) x 0.01 km/h."""
    if len(data) < 4:
        return None
    return ((data[0] << 8) | data[1]) * 0.01, ((data[2] << 8) | data[3]) * 0.01


class CanMotionTap:
    """Latest motion-relevant broadcast frames with their receipt times.

    ``on_frame(can_id, data, bus, t_wall, t_mono)`` has the panda callback's
    signature and runs on the panda reader thread: a set lookup for every
    other id, a few integer operations for the five used ones. Each field is
    replaced by one tuple assignment, so readers on other threads never see a
    torn value.
    """

    IDS = frozenset((0x0B4, 0x120, 0x0B1, 0x0B3, 0x025, 0x022,
                     0x023, 0x230, 0x244, 0x5C8, 0x57F,
                     0x030, 0x348, 0x3CB, 0x03B, 0x529))

    def __init__(self) -> None:
        self.speed: Optional[Tuple[float, float]] = None          # (km/h, t_mono)
        self.gear: Optional[Tuple[str, float]] = None
        self.front: Optional[Tuple[float, float, float]] = None   # (right, left km/h, t_mono)
        self.rear: Optional[Tuple[float, float, float]] = None
        self.steer: Optional[Tuple[float, float]] = None          # (deg, t_mono)
        self.gyro: Optional[Tuple[int, int, float]] = None        # (counts AB, counts CD, t_mono)
        # driver intent (optional): the turn-signal lamps, set by whoever decodes them
        # (set_turn_signal); nothing in the backend does yet (the lamps are on BEAN)
        self.turn_signal: Optional[Tuple[str, float]] = None      # (off | left | right | both, t_mono)
        # vehicle input API 1.1: accelerations, driver controls, body
        self.accel: Optional[Tuple[float, float, float]] = None   # (long, lat m/s², t_mono), 0x023
        self.brake: Optional[Tuple[bool, float]] = None           # 0x230 D bit 2
        self.pedal: Optional[Tuple[float, float]] = None          # 0x244 G / 200 (0..1)
        self.cruise_engaged: Optional[Tuple[bool, float]] = None  # 0x120 E bit 7
        self.cruise_main: Optional[Tuple[bool, float]] = None     # 0x5C8 C bit 4
        self.lamps: Optional[Tuple[int, bool, float]] = None      # (0x57F lamp byte, a door is open, t_mono)
        self.brake_pos: Optional[Tuple[float, float]] = None      # 0x030 E / 127 (0..1)
        # powertrain (driver log): ICE rpm, SOC, HV power, EV mode
        self.rpm: Optional[Tuple[int, float]] = None              # 0x348 C x 25
        self.soc: Optional[Tuple[float, float]] = None            # 0x3CB (256C + D) / 2 %, as 0..1
        self.hv_power: Optional[Tuple[float, float]] = None       # 0x03B V x I kW, mean over HV_POWER_TAU_S
        self.ev_mode: Optional[Tuple[bool, float]] = None         # 0x529 E bit 6
        # the powertrain frames (~160 a second, 0x03B alone ~125) are decoded only
        # while the receiver takes `powertrain` (the feeder sets this per connection)
        self.want_powertrain = False
        # values that only the backend state has (set_state_value): name -> (value, t_mono)
        self.state_values: Dict[str, Tuple[Any, float]] = {}
        self.gyro_offsets: Tuple[float, float] = GYRO_OFFSETS     # learned at standstill
        self._still_since: Optional[float] = None
        self._zero_t: Optional[float] = None
        self.frames = 0

    def on_frame(self, can_id: int, data: bytes, bus: int = 0,
                 t_wall: Optional[float] = None, t_mono: Optional[float] = None) -> None:
        if can_id not in self.IDS:
            return
        t = t_mono if t_mono is not None else time.monotonic()
        if can_id == 0x0B4:
            v = decode_speed_kmh(data)
            if v is not None and v < 300.0:
                self.speed = (v, t)
        elif can_id == 0x0B3:
            p = decode_wheel_pair_kmh(data)
            if p is not None:
                self.rear = (p[0], p[1], t)
        elif can_id == 0x0B1:
            p = decode_wheel_pair_kmh(data)
            if p is not None:
                self.front = (p[0], p[1], t)
        elif can_id == 0x025:
            s = decode_steering_deg(data)
            if s is not None:
                self.steer = (s, t)
        elif can_id == 0x022:
            y = decode_yaw_counts(data)
            if y is not None:
                self.gyro = (y[0], y[1], t)
        elif can_id == 0x120:
            g = decode_gear(data)
            if g is not None:
                self.gear = (g, t)
            if len(data) >= 5:
                self.cruise_engaged = (bool(data[4] & 0x80), t)
        elif can_id == 0x023:
            pq = decode_accel_counts(data)
            if pq is not None and abs(pq[0]) <= ACCEL_MAX_COUNTS and abs(pq[1]) <= ACCEL_MAX_COUNTS:
                self.accel = (ACCEL_LONG_PER_COUNT * (pq[0] - pq[1]), ACCEL_LAT_PER_COUNT * (pq[0] + pq[1]), t)
        elif can_id == 0x230:
            if len(data) >= 4:
                self.brake = (bool(data[3] & 0x04), t)
        elif can_id == 0x244:
            if len(data) >= 7 and data[6] <= 0xC8:
                self.pedal = (data[6] / 200.0, t)
        elif can_id == 0x5C8:
            if len(data) >= 3:
                self.cruise_main = (bool(data[2] & 0x10), t)
        elif can_id == 0x03B:               # ~125 Hz: HV battery current (12-bit signed, 0.1 A, + = discharge) x V
            if self.want_powertrain and len(data) >= 4:
                raw = ((data[0] & 0x0F) << 8) | data[1]
                if raw > 0x7FF:
                    raw -= 0x1000
                kw = raw * 0.1 * ((data[2] << 8) | data[3]) / 1000.0
                hp = self.hv_power
                if hp is None or not 0.0 <= t - hp[1] <= 1.0:
                    self.hv_power = (kw, t)
                else:
                    k = min(1.0, (t - hp[1]) / HV_POWER_TAU_S)
                    self.hv_power = (hp[0] + k * (kw - hp[0]), t)
        elif can_id == 0x030:
            if len(data) >= 5:
                self.brake_pos = (min(data[4], BRAKE_PRESSURE_FULL) / BRAKE_PRESSURE_FULL, t)
        elif can_id == 0x348:
            if self.want_powertrain and len(data) >= 3:
                self.rpm = (data[2] * 25, t)
        elif can_id == 0x3CB:
            if self.want_powertrain and len(data) >= 4:
                soc = ((data[2] << 8) | data[3]) / 200.0
                if soc <= 1.0:
                    self.soc = (soc, t)
        elif can_id == 0x529:
            if self.want_powertrain and len(data) >= 5:
                self.ev_mode = (bool(data[4] & 0x40), t)
        else:                               # 0x57F: lamps + "a door is open" (gateway copy of BEAN FE:7F)
            if len(data) >= 4:
                self.lamps = (data[1], bool(data[3] & 0x80), t)
        self.frames += 1

    def set_state_value(self, name: str, value: Any, now: Optional[float] = None) -> None:
        """A signal that is on no broadcast frame and comes from the backend
        state instead: ``cruise_set_speed_mps`` (solicited 21D3, 1 Hz) and
        ``outside_temp_c`` (AVC-LAN). ``None`` = unknown now. The caller
        repeats it (the backend loop does, every tick); a value older than
        ``state_stale_s`` is left out."""
        if value is None:
            self.state_values.pop(name, None)
        else:
            self.state_values[name] = (value, time.monotonic() if now is None else now)

    def set_turn_signal(self, side: Optional[str], now: Optional[float] = None) -> None:
        """The turn-signal lamps as the driver set them: ``off``, ``left``,
        ``right``, ``both`` (hazard), or None for unknown. Rides along in the
        motion message as ``turn_signal`` while younger than 1.5 s, so the
        caller repeats it at least once a second; roadsense uses it as the
        driver's intent at the next junction (its docs/ARCHITECTURE.md,
        topic ``roadgeom``). Call it from the place that decodes the lamps."""
        if side in ("off", "left", "right", "both"):
            self.turn_signal = (side, time.monotonic() if now is None else now)
        else:
            self.turn_signal = None

    def speed_mps(self, now: float, stale_s: float) -> Optional[float]:
        sp = self.speed
        if sp is None or now - sp[1] > stale_s:
            return None
        return sp[0] / 3.6

    def sample(self, now: float, cfg: PositionFeederConfig, full: bool = False) -> Optional[Dict[str, Any]]:
        """The motion message for the newest speed frame, or None (stale / none).

        ``full`` (roadsense vehicle input API 1.1): every motion signal of the
        car with a ``quality`` per signal; ``yaw_inputs`` then only decides
        whether the yaw-rate sensor is offered for use (``uncalibrated``) or
        for roadsense's calibration estimate only (``unverified``). Without
        ``full`` the message is the v1 one: only the chosen yaw inputs."""
        sp = self.speed
        if sp is None or now - sp[1] > cfg.stale_s:
            return None
        kmh, t = sp
        m: Dict[str, Any] = {"type": "motion", "ts_mono_ns": int(t * 1e9),
                             "speed_mps": round(kmh / 3.6, 3)}
        g = self.gear
        if g is not None and now - g[1] <= cfg.gear_stale_s:
            m["gear"] = g[0]
        ts = self.turn_signal
        if ts is not None and now - ts[1] <= 1.5 and not full:
            m["turn_signal"] = ts[0]                      # v1 place; with the vehicle API it goes out in `controls`
        if full or "wheels" in cfg.yaw_inputs:
            fr, rr = self.front, self.rear
            if fr is not None and rr is not None and abs(fr[2] - t) <= cfg.pair_s \
                    and abs(rr[2] - t) <= cfg.pair_s:
                m["wheel_speeds_mps"] = [round(fr[1] / 3.6, 3), round(fr[0] / 3.6, 3),
                                         round(rr[1] / 3.6, 3), round(rr[0] / 3.6, 3)]
        if full or "steer" in cfg.yaw_inputs:
            st = self.steer
            if st is not None and abs(st[1] - t) <= cfg.pair_s:
                m["steering_wheel_deg"] = round(st[0], 1)
        if full or "gyro" in cfg.yaw_inputs:
            gy = self.gyro
            if gy is not None and abs(gy[2] - t) <= cfg.pair_s:
                self._gyro_zero(gy, kmh, now, cfg)
                off = self.gyro_offsets
                counts = 0.5 * ((gy[0] - off[0]) + (gy[1] - off[1]))
                m["yaw_rate_rps"] = round(counts * cfg.gyro_rad_per_count, 4)
        if full:
            ac = self.accel
            if ac is not None and abs(ac[2] - t) <= cfg.pair_s:
                m["accel_long_mps2"] = round(ac[0], 3)
                m["accel_lat_mps2"] = round(ac[1], 3)
            sd = self.state_values.get("speed_display_mps")      # BEAN FE:24 via the backend state
            if sd is not None and now - sd[1] <= cfg.state_stale_s and 0.0 <= float(sd[0]) <= 120.0:
                m["speed_display_mps"] = round(float(sd[0]), 3)
            q = {k: v for k, v in _motion_quality(cfg).items() if k in m and v != "good"}
            if q:
                m["quality"] = q
        m["source"] = MOTION_TAG
        return m

    def controls(self, now: float, cfg: PositionFeederConfig) -> Optional[Dict[str, Any]]:
        """The ``controls`` message (driver intent and controls) from what is
        fresh now, or None when nothing is. ``ts_mono_ns`` is the receipt time
        of the newest frame in it."""
        m: Dict[str, Any] = {}
        t = 0.0
        b = self.brake
        if b is not None and now - b[1] <= cfg.fast_stale_s:
            m["brake"], t = b[0], max(t, b[1])
        bp = self.brake_pos
        if bp is not None and now - bp[1] <= cfg.fast_stale_s:
            m["brake_pressure"], t = round(bp[0], 3), max(t, bp[1])
        p = self.pedal
        if p is not None and now - p[1] <= cfg.fast_stale_s:
            m["accelerator"], t = round(p[0], 3), max(t, p[1])
        ce, cm = self.cruise_engaged, self.cruise_main
        engaged = ce[0] if ce is not None and now - ce[1] <= cfg.fast_stale_s else None
        main = cm[0] if cm is not None and now - cm[1] <= cfg.slow_stale_s else None
        if engaged:
            m["cruise"], t = "active", max(t, ce[1])
        elif main is not None and engaged is not None:
            m["cruise"], t = ("standby" if main else "off"), max(t, cm[1])
        sv = self.state_values.get("cruise_set_speed_mps")
        if sv is not None and now - sv[1] <= cfg.state_stale_s and m.get("cruise") == "active":
            m["cruise_set_speed_mps"], t = round(float(sv[0]), 2), max(t, sv[1])
        ts = self.turn_signal
        if ts is not None and now - ts[1] <= 1.5:
            m["turn_signal"], t = ts[0], max(t, ts[1])
        if not m:
            return None
        q = {k: v for k, v in SIGNAL_QUALITY.items() if k in m and v != "good"}
        if "turn_signal" in m:
            q.pop("turn_signal", None)                    # whoever calls set_turn_signal vouches for it
        if q:
            m["quality"] = q
        m.update(type="controls", ts_mono_ns=int(t * 1e9), source=MOTION_TAG)
        return m

    def body(self, now: float, cfg: PositionFeederConfig) -> Optional[Dict[str, Any]]:
        """The ``body`` message (lamps, door, outside temperature), or None."""
        m: Dict[str, Any] = {}
        t = 0.0
        la = self.lamps
        if la is not None and now - la[2] <= cfg.slow_stale_s:
            lamp = la[0]
            m.update(low_beam=bool(lamp & 0x20), high_beam=bool(lamp & 0x08), parking_lights=bool(lamp & 0x10),
                     fog_front=bool(lamp & 0x01), door_open=la[1])
            t = la[2]
        ot = self.state_values.get("outside_temp_c")
        if ot is not None and now - ot[1] <= cfg.state_stale_s:
            m["outside_temp_c"], t = round(float(ot[0]), 1), max(t, ot[1])
        if not m:
            return None
        q = {k: v for k, v in SIGNAL_QUALITY.items() if k in m and v != "good"}
        if q:
            m["quality"] = q
        m.update(type="body", ts_mono_ns=int(t * 1e9), source=MOTION_TAG)
        return m

    def powertrain(self, now: float, cfg: PositionFeederConfig) -> Optional[Dict[str, Any]]:
        """The ``powertrain`` message (ICE, HV battery, EV mode), or None when
        nothing is fresh. Fast frames (0x348 ~24 Hz, 0x3CB 10 Hz, 0x03B
        ~125 Hz) are left out after ``fast_stale_s``, the 1 Hz 0x529 after
        ``slow_stale_s``. ``ts_mono_ns`` is the receipt time of the newest
        frame in it."""
        m: Dict[str, Any] = {}
        t = 0.0
        r = self.rpm
        if r is not None and now - r[1] <= cfg.fast_stale_s:
            rpm = min(10000, r[0])
            m["engine_rpm"], m["engine_on"], t = rpm, rpm >= ENGINE_ON_RPM, max(t, r[1])
        s = self.soc
        if s is not None and now - s[1] <= cfg.fast_stale_s:
            m["soc"], t = round(s[0], 3), max(t, s[1])
        hp = self.hv_power
        if hp is not None and now - hp[1] <= cfg.fast_stale_s:
            m["hv_power_kw"], t = round(max(-100.0, min(100.0, hp[0])), 1), max(t, hp[1])
        ev = self.ev_mode
        if ev is not None and now - ev[1] <= cfg.slow_stale_s:
            m["ev_mode"], t = ev[0], max(t, ev[1])
        if not m:
            return None
        q = {k: v for k, v in SIGNAL_QUALITY.items() if k in m and v != "good"}
        if q:
            m["quality"] = q
        m.update(type=POWERTRAIN_TYPE, ts_mono_ns=int(t * 1e9), source=MOTION_TAG)
        return m

    def _gyro_zero(self, gy: Tuple[int, int, float], kmh: float, now: float,
                   cfg: PositionFeederConfig) -> None:
        """Standing (speed and every wheel exactly 0) for ``gyro_zero_after_s``:
        the channel offsets follow the reading (a car that stands does not turn)."""
        fr, rr = self.front, self.rear
        still = kmh == 0.0 and (fr is None or (fr[0] == 0.0 and fr[1] == 0.0)) \
            and (rr is None or (rr[0] == 0.0 and rr[1] == 0.0))
        if not still:
            self._still_since = self._zero_t = None
            return
        if self._still_since is None:
            self._still_since = now
        if now - self._still_since < cfg.gyro_zero_after_s:
            return
        dt = 0.0 if self._zero_t is None else max(0.0, now - self._zero_t)
        self._zero_t = now
        k = min(1.0, dt / max(0.1, cfg.gyro_zero_tau_s))
        o = self.gyro_offsets
        self.gyro_offsets = (o[0] + k * (gy[0] - o[0]), o[1] + k * (gy[1] - o[1]))


def _motion_quality(cfg: PositionFeederConfig) -> Dict[str, str]:
    """Quality per motion signal. The yaw-rate sensor (0x022, scale probable,
    not calibrated on a full circle) is offered for use only with the ``gyro``
    yaw input; otherwise roadsense gets it as ``unverified``: shown, used for
    its own scale estimate against GNSS, not for the position."""
    q = dict(SIGNAL_QUALITY)
    q["yaw_rate_rps"] = "uncalibrated" if "gyro" in cfg.yaw_inputs else "unverified"
    return q


def vehicle_description(cfg: PositionFeederConfig, sensors: Sequence[Dict[str, Any]] = ()) -> Dict[str, Any]:
    """The ``vehicle`` message: static description of this car (+ the mounts
    of the roadsense camera and of range sensors when they are known)."""
    d: Dict[str, Any] = dict(VEHICLE_DESCRIPTION, type="vehicle", source=MOTION_TAG)
    if cfg.camera_mount is not None:
        d["camera"] = {"x_m": cfg.camera_mount[0], "y_m": cfg.camera_mount[1], "z_m": cfg.camera_mount[2]}
    if sensors:
        d["sensors"] = [dict(x) for x in sensors]
    return d


# ── GNSS sources ─────────────────────────────────────────────────────────────

class GnssSource:
    """Interface of a GNSS source.

    ``drain(now)`` returns the position-API ``gnss`` messages that became
    available since the last call (``ts_mono_ns`` set to the fix time);
    ``has_fix(now)`` says whether a usable fix exists now (the feeder sends
    ``fix: none`` when it does not); ``status(now)`` is the source's part of
    the feeder status. ``provides_motion`` sources also produce the motion
    (``motion(now)``) instead of the car's CAN.
    """

    name = "none"
    tag = ""
    reports_fix = False
    provides_motion = False
    # newest raw fix (lat, lon, hacc_m or None, t_mono); REST only, never in the state mirror
    last_raw: Optional[Tuple[float, float, Optional[float], float]] = None

    def drain(self, now: float) -> List[Dict[str, Any]]:
        return []

    def has_fix(self, now: float) -> bool:
        return False

    def motion(self, now: float) -> Optional[Dict[str, Any]]:
        return None

    def status(self, now: float) -> Dict[str, Any]:
        return {}


class NoGnssSource(GnssSource):
    """Motion only: no ``gnss`` message at all (mapd never makes a position)."""
    name = "none"


class HeadunitGnssSource(GnssSource):
    """Raw fixes pushed by the Android head unit (``POST /api/v1/position/gnss``).

    Thread-safe: :meth:`ingest` runs on the API thread, :meth:`drain` on the
    feeder thread. Fix time -> phone CLOCK_MONOTONIC, best first:

    1. ``age_ms`` = the head unit's ``SystemClock.elapsedRealtimeNanos() -
       Location.getElapsedRealtimeNanos()`` at send time (needs no clock sync):
       t = arrival - age - link_delay;
    2. ``utc_ms`` (``Location.getTime()``) against this phone's wall clock, used
       only when the difference is plausible (-0.5 .. max_fix_age_s);
    3. otherwise the arrival time minus link_delay (counted as ``time_arrival``).
    """

    name = "headunit"
    tag = HEADUNIT_TAG
    reports_fix = True

    def __init__(self, cfg: PositionFeederConfig, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time):
        self.cfg = cfg
        self._clock, self._wall = clock, wall
        self._lock = threading.Lock()
        self._queue: deque = deque(maxlen=16)
        self._last_t: Optional[float] = None       # mono time of the newest accepted fix
        self._lost_t: Optional[float] = None       # mono arrival of the newest explicit fix "none"
        self._last_meta: Dict[str, Any] = {}
        self.counts = {"received": 0, "accepted": 0, "rejected": 0, "none": 0,
                       "time_age": 0, "time_utc": 0, "time_arrival": 0}
        self.last_reject: Optional[str] = None

    # -- API thread --
    def ingest(self, payload: Any) -> Dict[str, Any]:
        now, wall = self._clock(), self._wall()
        items = payload if isinstance(payload, list) else [payload]
        if len(items) > self.cfg.max_batch:
            raise ValueError("at most %d fixes per request" % self.cfg.max_batch)
        accepted, rejected = 0, []
        with self._lock:
            for i, item in enumerate(items):
                self.counts["received"] += 1
                try:
                    self._ingest_one(item, now, wall)
                    accepted += 1
                    self.counts["accepted"] += 1
                except ValueError as exc:
                    self.counts["rejected"] += 1
                    self.last_reject = str(exc)
                    rejected.append({"index": i, "reason": str(exc)})
            fix = self._has_fix_locked(now)
        return {"accepted": accepted, "rejected": rejected, "has_fix": fix}

    def _ingest_one(self, g: Any, now: float, wall: float) -> None:
        if not isinstance(g, dict):
            raise ValueError("a fix must be a JSON object")
        fix = g.get("fix", "3d")
        if fix not in FIXES:
            raise ValueError("fix must be one of " + " ".join(FIXES))
        if fix == "none":
            self._lost_t = now
            self.counts["none"] += 1
            return
        lat, lon = _num(g.get("lat")), _num(g.get("lon"))
        if lat is None or lon is None or not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
            raise ValueError("lat/lon missing or out of range")
        if abs(lat) < 1e-6 and abs(lon) < 1e-6:
            raise ValueError("lat/lon 0,0 (no fix)")
        msg: Dict[str, Any] = {"type": "gnss", "fix": fix, "lat": round(lat, 7), "lon": round(lon, 7)}
        for key, lo, hi in (("hacc_m", 0.0, 1e5), ("speed_mps", 0.0, 120.0), ("speed_acc_mps", 0.0, 100.0),
                            ("course_deg", 0.0, 360.0), ("course_acc_deg", 0.0, 360.0),
                            ("alt_m", -1000.0, 20000.0), ("vacc_m", 0.0, 1e5), ("hdop", 0.0, 100.0)):
            if key in g and g[key] is not None:
                v = _num(g[key])
                if v is None or not lo <= v <= hi:
                    raise ValueError("%s out of range" % key)
                if key == "course_deg" and v >= 360.0:
                    v = 0.0
                msg[key] = round(v, 3)
        sats = g.get("sats")
        if sats is not None:
            if isinstance(sats, bool) or not isinstance(sats, int) or not 0 <= sats <= 200:
                raise ValueError("sats must be an integer 0..200")
            msg["sats"] = sats
        utc_ms = g.get("utc_ms")
        if utc_ms is not None:
            if isinstance(utc_ms, bool) or not isinstance(utc_ms, int) or utc_ms < 1_500_000_000_000:
                raise ValueError("utc_ms must be Unix milliseconds (integer)")
            msg["utc_ms"] = utc_ms
        age_ms = g.get("age_ms")
        if age_ms is not None:
            a = _num(age_ms)
            if a is None or a < 0:
                raise ValueError("age_ms must be a number >= 0")
            t = now - a / 1000.0 - self.cfg.link_delay_s
            self.counts["time_age"] += 1
        elif utc_ms is not None and -0.5 <= wall - utc_ms / 1000.0 <= self.cfg.max_fix_age_s:
            t = now - max(0.0, wall - utc_ms / 1000.0)
            self.counts["time_utc"] += 1
        else:
            t = now - self.cfg.link_delay_s
            self.counts["time_arrival"] += 1
        if now - t > self.cfg.max_fix_age_s:
            raise ValueError("fix too old (%.1f s)" % (now - t))
        if self._last_t is not None and t <= self._last_t:
            raise ValueError("fix not newer than the previous one")
        msg["ts_mono_ns"] = int(t * 1e9)
        msg["source"] = HEADUNIT_TAG
        self._queue.append(msg)
        self._last_t = t
        self._last_meta = {"fix": fix, "hacc_m": msg.get("hacc_m"), "sats": msg.get("sats")}
        self.last_raw = (msg["lat"], msg["lon"], msg.get("hacc_m"), t)

    # -- feeder thread --
    def drain(self, now: float) -> List[Dict[str, Any]]:
        with self._lock:
            out = list(self._queue)
            self._queue.clear()
        return out

    def _has_fix_locked(self, now: float) -> bool:
        if self._last_t is None or now - self._last_t > self.cfg.fix_timeout_s:
            return False
        return self._lost_t is None or self._lost_t < self._last_t

    def has_fix(self, now: float) -> bool:
        with self._lock:
            return self._has_fix_locked(now)

    def status(self, now: float) -> Dict[str, Any]:
        with self._lock:
            age = None if self._last_t is None else round(now - self._last_t, 1)
            st = {"has_fix": self._has_fix_locked(now), "last_fix_age_s": age,
                  "last_reject": self.last_reject}
            st.update(self.counts)
            st.update({k: v for k, v in self._last_meta.items() if v is not None})
        return st


# ── synthetic source (test / demo only) ──────────────────────────────────────

def load_route(path: str) -> List[Tuple[float, float, float]]:
    """Route file: JSON ``{"points": [[lat, lon, v_target_mps], ...]}`` or a
    bare list of ``[lat, lon]`` / ``[lat, lon, v]`` (v defaults to 12.5 m/s)."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    pts = data.get("points") if isinstance(data, dict) else data
    out = []
    for p in pts or ():
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            continue
        lat, lon = _num(p[0]), _num(p[1])
        v = _num(p[2]) if len(p) > 2 else 12.5
        if lat is None or lon is None:
            continue
        out.append((lat, lon, v if v and v > 0 else 12.5))
    if len(out) < 2:
        raise ValueError("route %s has fewer than 2 points" % path)
    return out


class SyntheticDrive:
    """A vehicle driving a polyline route, consistent in position, heading,
    speed and yaw. Closed routes (last point within 20 m of the first) loop;
    open ones are driven there and back. Stdlib only."""

    A_LAT = 2.0        # m/s2, curve speed limit
    ACC = 1.2          # m/s2
    DEC = 2.0          # m/s2

    def __init__(self, points: Sequence[Tuple[float, float, float]], start_m: float = 0.0):
        lat0, lon0 = points[0][0], points[0][1]
        self.lat0, self.lon0 = lat0, lon0
        self.mlat = 111132.954
        self.mlon = 111319.49 * math.cos(math.radians(lat0))
        pts = list(points)
        x0, y0 = self._xy(pts[0][0], pts[0][1])
        x1, y1 = self._xy(pts[-1][0], pts[-1][1])
        self.closed = math.hypot(x1 - x0, y1 - y0) < 20.0
        if not self.closed:
            pts = pts + pts[-2::-1]
        xs, ys, vt = [], [], []
        for lat, lon, v in pts:
            x, y = self._xy(lat, lon)
            if xs and math.hypot(x - xs[-1], y - ys[-1]) < 0.05:
                continue
            xs.append(x)
            ys.append(y)
            vt.append(v)
        self.x, self.y = xs, ys
        s = [0.0]
        for i in range(1, len(xs)):
            s.append(s[-1] + math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]))
        self.s = s
        self.length = s[-1]
        # speed profile on a 1 m grid: target, curve limit, then accel / decel limits
        n = int(self.length) + 1
        prof = []
        j = 0
        for k in range(n):
            while j < len(s) - 2 and s[j + 1] <= k:
                j += 1
            kap = max(abs(self._curvature(float(k) + o)) for o in (-1.0, 0.0, 1.0))
            v = vt[j]
            if kap > 1e-4:
                v = min(v, math.sqrt(self.A_LAT / kap))
            prof.append(max(2.0, v))
        for _ in range(2 if self.closed else 1):
            for k in range(1, n):                   # accel limit forward
                prof[k] = min(prof[k], math.sqrt(prof[k - 1] ** 2 + 2 * self.ACC))
            for k in range(n - 2, -1, -1):          # decel limit backward
                prof[k] = min(prof[k], math.sqrt(prof[k + 1] ** 2 + 2 * self.DEC))
            if self.closed:
                prof[0] = min(prof[0], prof[-1])
                prof[-1] = prof[0]
        self.profile = prof
        self.pos_s = start_m % self.length
        self.v = 0.0
        self.heading = self.heading_at(self.pos_s)
        self.yaw_ccw = 0.0

    def _xy(self, lat: float, lon: float) -> Tuple[float, float]:
        return (lon - self.lon0) * self.mlon, (lat - self.lat0) * self.mlat

    def _wrap_s(self, s: float) -> float:
        return s % self.length

    def point(self, s: float) -> Tuple[float, float]:
        s = self._wrap_s(s)
        lo, hi = 0, len(self.s) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self.s[mid] <= s:
                lo = mid
            else:
                hi = mid
        seg = self.s[hi] - self.s[lo]
        t = (s - self.s[lo]) / seg if seg > 0 else 0.0
        return (self.x[lo] + t * (self.x[hi] - self.x[lo]), self.y[lo] + t * (self.y[hi] - self.y[lo]))

    def heading_at(self, s: float) -> float:
        """Smoothed heading, radians clockwise from north."""
        xa, ya = self.point(s - 4.0)
        xb, yb = self.point(s + 4.0)
        return math.atan2(xb - xa, yb - ya)

    def _curvature(self, s: float) -> float:
        """1/m, positive = turning left (counter-clockwise)."""
        d = self.heading_at(s + 1.5) - self.heading_at(s - 1.5)
        d = (d + math.pi) % (2 * math.pi) - math.pi
        return -d / 3.0

    def latlon(self) -> Tuple[float, float]:
        x, y = self.point(self.pos_s)
        return self.lat0 + y / self.mlat, self.lon0 + x / self.mlon

    def step(self, dt: float) -> None:
        """Advance by dt seconds (sub-stepped at 50 ms)."""
        h0 = self.heading
        left = max(0.0, dt)
        while left > 1e-9:
            h = min(0.05, left)
            k = int(self.pos_s)
            vt = self.profile[min(k, len(self.profile) - 1)]
            # the profile is already decel-limited along the route: follow it down
            # exactly, accelerate towards it at ACC
            self.v = max(0.0, min(self.v + self.ACC * h, vt))
            self.pos_s = self._wrap_s(self.pos_s + self.v * h)
            left -= h
        self.heading = self.heading_at(self.pos_s)
        d = (self.heading - h0 + math.pi) % (2 * math.pi) - math.pi
        self.yaw_ccw = -d / dt if dt > 0 else 0.0


class SyntheticGnssSource(GnssSource):
    """A synthetic drive over a route: GNSS (1 Hz, correlated noise) and the
    matching motion (speed, gear D, wheel speeds, steering angle). Every
    message is tagged ``source: "synthetic"``, so mapd's ``map.input`` and the
    backend status show it. Test/demo only: selected by name, never a
    default; the feeder suspends it while the real car moves."""

    name = "synthetic"
    tag = SYNTHETIC_TAG
    reports_fix = True
    provides_motion = True

    def __init__(self, cfg: PositionFeederConfig, wall: Callable[[], float] = time.time):
        self.cfg = cfg
        self._wall = wall
        path = cfg.synthetic_route or DEFAULT_ROUTE
        self.route_file = path
        self.drive = SyntheticDrive(load_route(path), start_m=cfg.synthetic_start_m)
        self._rnd = random.Random(cfg.synthetic_seed)
        self._t0: Optional[float] = None
        self._t_last: Optional[float] = None
        self._next_fix = 0.0
        self._last_fix_t: Optional[float] = None
        self._noise = [0.0, 0.0]
        self.fixes = 0
        self.laps = 0

    def elapsed(self, now: float) -> float:
        return 0.0 if self._t0 is None else now - self._t0

    def _in_dropout(self, now: float) -> bool:
        e = self.elapsed(now)
        return any(t0 <= e < t1 for t0, t1 in self.cfg.synthetic_dropouts)

    def advance(self, now: float) -> None:
        if self._t0 is None:
            self._t0 = self._t_last = now
            self._next_fix = now
            return
        dt = now - self._t_last
        if dt <= 0:
            return
        if dt > 1.0:                 # paused (suspended / inactive): resume at standstill, no jump
            dt = 0.0
            self.drive.v = 0.0
        before = self.drive.pos_s
        if dt > 0:
            self.drive.step(dt)
        if self.drive.pos_s < before - 1.0:
            self.laps += 1
        self._t_last = now

    def motion(self, now: float) -> Optional[Dict[str, Any]]:
        self.advance(now)
        d = self.drive
        v, yaw = d.v, d.yaw_ccw
        half = yaw * TRACK_M / 2.0
        left, right = max(0.0, v - half), max(0.0, v + half)
        kappa = yaw / v if v > 0.5 else 0.0
        steer = math.degrees(math.atan(WHEELBASE_M * kappa)) * STEERING_RATIO
        return {"type": "motion", "ts_mono_ns": int(now * 1e9), "speed_mps": round(v, 3), "gear": "D",
                "wheel_speeds_mps": [round(left, 3), round(right, 3), round(left, 3), round(right, 3)],
                "steering_wheel_deg": round(steer, 1), "source": SYNTHETIC_TAG}

    def drain(self, now: float) -> List[Dict[str, Any]]:
        self.advance(now)
        if now < self._next_fix:
            return []
        period = 1.0 / max(0.1, self.cfg.synthetic_gnss_hz)
        self._next_fix = max(self._next_fix + period, now)
        # correlated noise (first-order Gauss-Markov, tau 20 s) + white 0.5 m
        a = math.exp(-period / 20.0)
        sig = self.cfg.synthetic_gnss_sigma_m
        for i in (0, 1):
            self._noise[i] = a * self._noise[i] + math.sqrt(1 - a * a) * self._rnd.gauss(0.0, sig)
        if self._in_dropout(now):
            return []
        d = self.drive
        lat, lon = d.latlon()
        e = self._noise[0] + self._rnd.gauss(0.0, 0.5)
        n = self._noise[1] + self._rnd.gauss(0.0, 0.5)
        lat += n / d.mlat
        lon += e / d.mlon
        msg: Dict[str, Any] = {"type": "gnss", "ts_mono_ns": int(now * 1e9), "fix": "3d",
                               "lat": round(lat, 7), "lon": round(lon, 7),
                               "hacc_m": self.cfg.synthetic_hacc_m,
                               "speed_mps": round(max(0.0, d.v + self._rnd.gauss(0.0, 0.1)), 2),
                               "sats": 12, "hdop": 0.9, "utc_ms": int(self._wall() * 1000),
                               "source": SYNTHETIC_TAG}
        if d.v >= 1.0:
            msg["course_deg"] = round(math.degrees(d.heading) % 360.0, 1)
        self.fixes += 1
        self._last_fix_t = now
        self.last_raw = (msg["lat"], msg["lon"], msg["hacc_m"], now)
        return [msg]

    def has_fix(self, now: float) -> bool:
        return (self._last_fix_t is not None and now - self._last_fix_t <= self.cfg.fix_timeout_s
                and not self._in_dropout(now))

    def status(self, now: float) -> Dict[str, Any]:
        age = None if self._last_fix_t is None else round(now - self._last_fix_t, 1)
        return {"has_fix": self.has_fix(now), "last_fix_age_s": age, "fixes": self.fixes,
                "route": os.path.basename(self.route_file), "route_m": round(self.drive.length),
                "along_m": round(self.drive.pos_s), "laps": self.laps,
                "speed_mps": round(self.drive.v, 1), "dropout": self._in_dropout(now)}


class SourceSelector(GnssSource):
    """Several real sources in priority order (``headunit,phone``), one used.

    Every child is drained every cycle (their queues stay short); only the
    fixes of the selected child go to mapd. Selection, evaluated per cycle:

    * nothing selected, or the selected child lost its fix (its own
      ``fix_timeout_s`` / explicit ``fix: none``): the highest-priority child
      with a fix now, at once (fallback without delay);
    * a higher-priority child takes over from a working one only after it has
      had a fix for ``switch_up_s`` without a break (hysteresis: a head unit
      that flickers does not toggle the source every second).

    A fix not newer than the last one sent (a switch between receivers with
    different latencies) is dropped. ``synthetic`` / ``none`` never take part.
    """

    reports_fix = True

    def __init__(self, cfg: PositionFeederConfig, children: Sequence[GnssSource]):
        if len(children) < 2:
            raise ValueError("a selector needs at least two sources")
        self.cfg = cfg
        self.children = list(children)
        self.name = ",".join(c.name for c in self.children)
        self.selected: Optional[GnssSource] = None
        self._fix_since: Dict[str, Optional[float]] = {c.name: None for c in self.children}
        self._last_ts = 0
        self.switches = 0
        self.last_switch: Optional[Dict[str, Any]] = None
        hu = next((c for c in self.children if hasattr(c, "ingest")), None)
        if hu is not None:
            self.ingest = hu.ingest           # POST /api/v1/position/gnss keeps working

    @property
    def tag(self) -> str:                    # type: ignore[override]
        return (self.selected or self.children[0]).tag

    @property
    def last_raw(self):                      # type: ignore[override]
        return self.selected.last_raw if self.selected is not None else None

    def set_wanted(self, on: bool) -> None:
        for c in self.children:
            if hasattr(c, "set_wanted"):
                c.set_wanted(on)

    def close(self) -> None:
        for c in self.children:
            if hasattr(c, "close"):
                c.close()

    def _select(self, now: float) -> None:
        for c in self.children:
            if c.has_fix(now):
                if self._fix_since[c.name] is None:
                    self._fix_since[c.name] = now
            else:
                self._fix_since[c.name] = None
        cur = self.selected
        pick = cur
        if cur is None or self._fix_since[cur.name] is None:
            pick = next((c for c in self.children if self._fix_since[c.name] is not None), None)
        else:
            for c in self.children:
                if c is cur:
                    break
                since = self._fix_since[c.name]
                if since is not None and now - since >= self.cfg.switch_up_s:
                    pick = c
                    break
        if pick is not cur:
            self.switches += 1
            self.last_switch = {"from": cur.name if cur else None, "to": pick.name if pick else None}
            if pick is not None:
                logger.info("position feeder: GNSS source %s -> %s", cur.name if cur else "-", pick.name)
            elif cur is not None:
                logger.info("position feeder: GNSS source %s lost, no source has a fix", cur.name)
            self.selected = pick

    def drain(self, now: float) -> List[Dict[str, Any]]:
        batches = {c.name: c.drain(now) for c in self.children}
        self._select(now)
        if self.selected is None:
            return []
        out = []
        for m in batches[self.selected.name]:
            ts = m.get("ts_mono_ns", 0)
            if ts <= self._last_ts:
                continue
            self._last_ts = ts
            out.append(m)
        return out

    def has_fix(self, now: float) -> bool:
        return self.selected is not None and self.selected.has_fix(now)

    def status(self, now: float) -> Dict[str, Any]:
        sel = self.selected
        return {"has_fix": self.has_fix(now), "selected": sel.name if sel else None,
                "order": [c.name for c in self.children], "switches": self.switches,
                "last_switch": self.last_switch,
                "last_fix_age_s": sel.status(now).get("last_fix_age_s") if sel else None,
                "sources": {c.name: c.status(now) for c in self.children}}


def parse_source_list(value: str) -> Tuple[str, ...]:
    """``"headunit, phone"`` -> ("headunit", "phone"); ValueError for unknown
    names, duplicates, or synthetic / none inside a list."""
    names = tuple(t.strip().lower() for t in (value or "").split(",") if t.strip())
    if not names:
        raise ValueError("no position source given")
    for n in names:
        if n not in SOURCES:
            raise ValueError("position source %r unknown (%s)" % (n, ", ".join(SOURCES)))
    if len(set(names)) != len(names):
        raise ValueError("position source listed twice")
    if len(names) > 1 and any(n not in REAL_SOURCES for n in names):
        raise ValueError("only %s can be combined; synthetic and none stand alone" % ", ".join(REAL_SOURCES))
    return names


def _make_one(cfg: PositionFeederConfig, name: str) -> GnssSource:
    if name == "headunit":
        return HeadunitGnssSource(cfg)
    if name == "phone":
        from .phone_gnss import PhoneGnssSource
        return PhoneGnssSource(cfg)          # type: ignore[return-value]
    if name == "synthetic":
        return SyntheticGnssSource(cfg)
    if name == "none":
        return NoGnssSource()
    raise ValueError("position source must be one of " + ", ".join(SOURCES))


def make_source(cfg: PositionFeederConfig) -> GnssSource:
    names = parse_source_list(cfg.source)
    if len(names) == 1:
        return _make_one(cfg, names[0])
    return SourceSelector(cfg, [_make_one(cfg, n) for n in names])


# ── the feeder ───────────────────────────────────────────────────────────────

class PositionFeeder:
    """Sends motion and GNSS to mapd from its own thread while active.

    :meth:`step` does one cycle and is what the thread calls at ``motion_hz``
    (tests call it directly with a fake clock). ``publish_status(dict)`` is
    called with the status on change, at most every ``status_s``.

    Synthetic session (:meth:`start_synthetic` / :meth:`stop_synthetic`, the
    authenticated ``POST /api/v1/position/synthetic``): replaces the configured
    source by a synthetic drive at run time, for testing without GNSS. It is
    refused unless the feeder is active and the car is parked (CAN speed at or
    below ``synthetic_moving_mps`` and, when a fresh 0x120 gear exists, gear P);
    it ends -- the configured source comes back and sends ``fix: none`` at
    once -- when the real car moves, when roadsense stops (feeder inactive),
    after ``synthetic_session_s``, or on stop. A source configured as
    ``synthetic`` in the environment is not switchable here.
    """

    def __init__(self, cfg: PositionFeederConfig, source: GnssSource,
                 tap: Optional[CanMotionTap] = None, feed: Optional[PositionFeed] = None,
                 clock: Callable[[], float] = time.monotonic,
                 publish_status: Optional[Callable[[Dict[str, Any]], None]] = None,
                 wall: Callable[[], float] = time.time,
                 on_gnss: Optional[Callable[[Dict[str, Any]], None]] = None):
        self.cfg = cfg
        self._on_gnss = on_gnss                # every fix sent to mapd (trip recorder, opt-in)
        self.source = source
        self.base_source = source
        self._wall = wall
        self._lock = threading.RLock()        # source swap (API thread) vs. step (feeder thread)
        self.session: Optional[Dict[str, Any]] = None      # runtime synthetic session
        self._session_until = 0.0                          # mono time it expires
        self.last_session_end: Optional[Dict[str, Any]] = None
        self.tap = tap
        self.feed = feed or PositionFeed(cfg.rundir, name="prius-backend", retry_s=cfg.retry_s,
                                         provides=PROVIDES)
        self._clock = clock
        self._publish_status = publish_status
        self._active = False
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._fix_ok: Optional[bool] = None
        self._last_none = -1e9
        self._last_motion_ts = 0
        self._last_status_t = -1e9
        self._last_status: Optional[Dict[str, Any]] = None
        self._was_connected = False
        self.suspended: Optional[str] = None
        self.counts = {"motion": 0, "gnss": 0, "none": 0, "reset": 0,
                       "controls": 0, "body": 0, "vehicle": 0, "objects": 0, "powertrain": 0}
        # roadsense vehicle input API 1.1 (per connection, from mapd's hello)
        self._described_conn: Optional[int] = None      # feed.connects of the connection the description went to
        self._last_controls: Tuple[Optional[Dict[str, Any]], float] = (None, -1e9)
        self._last_body: Tuple[Optional[Dict[str, Any]], float] = (None, -1e9)
        self._last_powertrain: Tuple[Optional[Dict[str, Any]], float] = (None, -1e9)
        self._sensors: List[Dict[str, Any]] = []        # range-sensor mounts for the description (set_sensors)
        self._objects: deque = deque(maxlen=8)          # scans waiting to go out (submit_objects)
        # roadsense position-input `reset` owed to mapd after a synthetic
        # session started / ended: sent once the connection's hello lists it
        self._reset_pending: Optional[str] = None
        self.last_reset: Optional[Dict[str, Any]] = None
        self.yaw_input: Optional[str] = None
        if source.name == "synthetic":
            logger.warning("position feeder: SYNTHETIC GNSS + motion source (test/demo only; "
                           "tagged 'synthetic', suspended while the real car moves)")

    # ── control ──────────────────────────────────────────────────────────

    @property
    def active(self) -> bool:
        return self._active

    def set_active(self, on: bool) -> None:
        on = bool(on)
        if on != self._active:
            logger.info("position feeder %s (source %s)", "active" if on else "idle", self.source.name)
            if not on:
                self.stop_synthetic("roadsense_stopped")
            self._active = on
            self._wake.set()
        if hasattr(self.base_source, "set_wanted"):      # phone GNSS: on while roadsense runs
            self.base_source.set_wanted(on)

    # ── runtime synthetic session ────────────────────────────────────────

    @property
    def synthetic_control(self) -> bool:
        """The run-time switch exists (enabled, and the configured source is
        not itself synthetic)."""
        return bool(self.cfg.synthetic_control) and self.base_source.name != "synthetic"

    def parked_reason(self, now: Optional[float] = None) -> Optional[str]:
        """None when the car counts as parked for a synthetic start, else why
        not: ``car_moving`` (fresh CAN speed above ``synthetic_moving_mps``),
        ``not_in_park`` (fresh 0x120 gear other than P). CAN dark (car off,
        bench) counts as parked: nothing moves the car without its CAN."""
        tap = self.tap
        if tap is None:
            return None
        now = self._clock() if now is None else now
        v = tap.speed_mps(now, self.cfg.stale_s)
        if v is not None and v > self.cfg.synthetic_moving_mps:
            return "car_moving"
        g = tap.gear
        if g is not None and now - g[1] <= self.cfg.gear_stale_s and g[0] != "P":
            return "not_in_park"
        return None

    def start_synthetic(self, by: str = "api", now: Optional[float] = None) -> Tuple[bool, Optional[str]]:
        """Start (or renew) a synthetic session. Returns ``(ok, reason)``;
        reasons: ``control_disabled``, ``configured``, ``roadsense_not_running``,
        ``car_moving``, ``not_in_park``."""
        now = self._clock() if now is None else now
        if not self.cfg.synthetic_control:
            return False, "control_disabled"
        if self.base_source.name == "synthetic":
            return False, "configured"
        if not self._active:
            return False, "roadsense_not_running"
        why = self.parked_reason(now)
        if why is not None:
            return False, why
        with self._lock:
            if self.session is None:
                self.source = SyntheticGnssSource(self.cfg, wall=self._wall)
                self.session = {"by": str(by)[:32], "started": round(self._wall(), 1)}
                self._queue_reset("synthetic session started")
                self._fix_ok = None
                self._last_motion_ts = 0
                self.suspended = None
                logger.warning("position feeder: SYNTHETIC session started by %s (test only; tagged "
                               "'synthetic'; ends when the car moves, roadsense stops or after %.0f s)",
                               by, self.cfg.synthetic_session_s)
            self._session_until = now + self.cfg.synthetic_session_s
            self.session["until"] = round(self._wall() + self.cfg.synthetic_session_s, 1)
        self._wake.set()
        self._status(now, force=True)
        return True, None

    def stop_synthetic(self, reason: str = "stopped", now: Optional[float] = None) -> bool:
        """End the synthetic session (False when none runs). The configured
        source is back at once and reports ``fix: none`` until it has a fix."""
        with self._lock:
            if self.session is None:
                return False
            self.session = None
            self.source = self.base_source
            self._fix_ok = None                 # -> fix "none" on the next cycle (no usable fix yet)
            self._last_motion_ts = 0
            self.suspended = None
            self.last_session_end = {"reason": reason, "at": round(self._wall(), 1)}
            self._queue_reset("synthetic session ended: %s" % reason)
        logger.warning("position feeder: synthetic session ended (%s); source %s again",
                       reason, self.base_source.name)
        self._status(self._clock() if now is None else now, force=True)
        return True

    def _queue_reset(self, reason: str) -> None:
        """Owe mapd a position ``reset`` (a newer reason replaces an unsent one)."""
        self._reset_pending = reason

    def _flush_reset(self) -> None:
        """Send the owed ``reset`` once this connection's hello reply says mapd
        accepts it. An older mapd (no ``reset`` in ``accepts``) is never sent
        one: it is dropped and the status says so. Not connected or no reply
        yet: kept for a later cycle (the motion stream opens the connection)."""
        reason = self._reset_pending
        if reason is None:
            return
        f = self.feed
        if not f.connected:
            return
        accepts = getattr(f, "accepts", None)
        if accepts is None:
            if hasattr(f, "poll"):
                f.poll()
            accepts = getattr(f, "accepts", None)
            if accepts is None:
                return
        self._reset_pending = None
        if "reset" not in accepts:
            self.last_reset = {"reason": reason, "at": round(self._wall(), 1), "sent": False,
                               "why": "not_accepted"}
            logger.info("position feeder: mapd does not accept reset (older roadsense); not sent (%s)", reason)
            return
        ok = self._send({"type": "reset", "reason": reason}, "reset")
        self.last_reset = {"reason": reason, "at": round(self._wall(), 1), "sent": bool(ok)}
        if ok:
            logger.info("position feeder: reset sent to mapd (%s)", reason)
        else:
            self._reset_pending = reason         # dropped (connection lost): next connection

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="position-feeder", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None
        if hasattr(self.base_source, "close"):
            try:
                self.base_source.close()
            except Exception:  # noqa: BLE001
                logger.exception("position feeder: closing the GNSS source failed")
        self.feed.close()

    # ── vehicle input API 1.1 ────────────────────────────────────────────

    def vehicle_api(self) -> bool:
        """True while the connected roadsense takes the vehicle input API 1.1
        messages (its hello reply lists them). An older roadsense, no reply
        yet, or ``vehicle_api`` off in the config: the feeder speaks v1."""
        if not self.cfg.vehicle_api:
            return False
        accepts = getattr(self.feed, "accepts", None)
        return accepts is not None and all(t in accepts for t in VEHICLE_API_TYPES)

    def set_sensors(self, sensors: Sequence[Dict[str, Any]]) -> None:
        """Declare the car's range sensors for the ``vehicle`` description:
        ``[{"id": "front_radar", "kind": "radar", "x_m": 3.6, "y_m": 0.0,
        "z_m": 0.5, "yaw_deg": 0.0}]`` (vehicle frame of roadsense
        docs/VEHICLE_API.md: x forward from the rear axle, y left). Entry
        point for a future radar; the description is sent again."""
        with self._lock:
            self._sensors = [dict(x) for x in sensors]
            self._described_conn = None

    def submit_objects(self, sensor: str, objects: Sequence[Dict[str, Any]], kind: Optional[str] = None,
                       t_mono: Optional[float] = None, tracked: Optional[bool] = None) -> None:
        """One scan of a range sensor (radar object list: ``range_m``,
        ``azimuth_deg`` positive left, ``range_rate_mps`` negative = closing,
        optional ``id``; an empty list = the sensor sees nothing). Thread-safe;
        goes out on the next feeder cycle, the newest 8 scans at most. Entry
        point for a future radar: nothing calls it yet."""
        m: Dict[str, Any] = {"type": "objects", "sensor": str(sensor), "objects": [dict(o) for o in objects],
                             "ts_mono_ns": int((self._clock() if t_mono is None else t_mono) * 1e9),
                             "source": MOTION_TAG}
        if kind is not None:
            m["kind"] = kind
        if tracked is not None:
            m["tracked"] = bool(tracked)
        self._objects.append(m)

    def _vehicle(self, now: float) -> None:
        """Description once per connection, `controls` / `body` on change and
        as a heartbeat, pending range-sensor scans. Only with a roadsense that
        accepts them. `powertrain` (driver log) the same way, and only when
        the receiver's hello lists it in `accepts` (an integrator without it
        answers an unknown type with an error)."""
        if not self.vehicle_api():
            self._objects.clear()
            if self.tap is not None:
                self.tap.want_powertrain = False
            return
        f = self.feed
        conn = getattr(f, "connects", 0)
        if self._described_conn != conn:
            if self._send(vehicle_description(self.cfg, self._sensors), "vehicle"):
                self._described_conn = conn
                self._last_controls = self._last_body = self._last_powertrain = (None, -1e9)
        tap = self.tap
        if tap is not None:
            kinds = [("controls", tap.controls, "_last_controls", self.cfg.controls_repeat_s),
                     ("body", tap.body, "_last_body", self.cfg.body_repeat_s)]
            tap.want_powertrain = POWERTRAIN_TYPE in (getattr(f, "accepts", None) or ())
            if tap.want_powertrain:                 # a receiver that knows the type
                kinds.append((POWERTRAIN_TYPE, tap.powertrain, "_last_powertrain", self.cfg.powertrain_repeat_s))
            for kind, build, attr, repeat in kinds:
                m = build(now, self.cfg)
                if m is None:
                    continue
                sig = {k: v for k, v in m.items() if k != "ts_mono_ns"}
                last, t_last = getattr(self, attr)
                if sig != last or now - t_last >= repeat:
                    if self._send(m, kind):
                        setattr(self, attr, (sig, now))
        if "objects" in (getattr(f, "accepts", None) or ()):
            while self._objects:
                self._send(self._objects.popleft(), "objects")
        else:
            self._objects.clear()

    # ── one cycle ────────────────────────────────────────────────────────

    def _send(self, msg: Dict[str, Any], kind: str) -> bool:
        ok = self.feed.send(msg)
        if ok:
            self.counts[kind] += 1
        return ok

    def _motion(self, now: float) -> None:
        src = self.source
        if src.provides_motion:
            real = self.tap.speed_mps(now, self.cfg.stale_s) if self.tap is not None else None
            if real is not None and real > self.cfg.synthetic_moving_mps and self.session is not None:
                # a run-time session never survives real motion: end it, CAN motion takes over
                logger.warning("position feeder: the real car moves (%.1f m/s on CAN)", real)
                self.stop_synthetic("car_moving", now)
                m = self.tap.sample(now, self.cfg, full=self.vehicle_api()) if self.tap is not None else None
                if m is not None and m["ts_mono_ns"] > self._last_motion_ts:
                    self._last_motion_ts = m["ts_mono_ns"]
                    self._send(m, "motion")
                return
            if real is not None and real > self.cfg.synthetic_moving_mps:
                if self.suspended is None:
                    logger.warning("position feeder: synthetic drive suspended, the real car moves "
                                   "(%.1f m/s on CAN)", real)
                self.suspended = "car_moving"
                return
            if self.suspended is not None:
                logger.info("position feeder: synthetic drive resumed")
                self.suspended = None
            m = src.motion(now)
        elif self.tap is not None:
            m = self.tap.sample(now, self.cfg, full=self.vehicle_api())
        else:
            m = None
        if m is None:
            self.yaw_input = None
            return
        if m["ts_mono_ns"] <= self._last_motion_ts:       # no new speed frame since the last send
            return
        self._last_motion_ts = m["ts_mono_ns"]
        unused = [k for k, v in (m.get("quality") or {}).items() if v in ("unverified", "invalid")]
        yaw = [k for k, f in (("gyro", "yaw_rate_rps"), ("wheels", "wheel_speeds_mps"),
                              ("steer", "steering_wheel_deg")) if f in m and f not in unused]
        self.yaw_input = "+".join(yaw) or None
        self._send(m, "motion")

    def _gnss(self, now: float) -> None:
        src = self.source
        self._flush_reset()                     # before the first fix of the new source
        if self.suspended is not None:
            return
        for g in src.drain(now):
            self._send(g, "gnss")
            if self._on_gnss is not None:
                try:
                    self._on_gnss(g)
                except Exception:  # noqa: BLE001 - never kill the feeder
                    logger.exception("position feeder: on_gnss hook failed")
        if not src.reports_fix:
            return
        ok = src.has_fix(now)
        if not ok and (self._fix_ok is not False or now - self._last_none >= self.cfg.none_repeat_s):
            self._last_none = now
            self._send({"type": "gnss", "fix": "none", "ts_mono_ns": int(now * 1e9),
                        "source": src.tag}, "none")
        if ok != self._fix_ok and self._fix_ok is not None:
            logger.info("position feeder: %s fix %s", src.name, "acquired" if ok else "lost")
        self._fix_ok = ok

    def step(self, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        with self._lock:
            if self.session is not None and now >= self._session_until:
                self.stop_synthetic("expired", now)
            self._motion(now)
            self._gnss(now)
            self._vehicle(now)
        conn = self.feed.connected
        if conn != self._was_connected:
            logger.info("position feeder: %s %s", "connected to" if conn else "lost", self.feed.path)
            self._was_connected = conn
        self._status(now)

    # ── status ───────────────────────────────────────────────────────────

    def status(self, now: Optional[float] = None) -> Dict[str, Any]:
        now = self._clock() if now is None else now
        f = self.feed
        motion: Dict[str, Any] = {"yaw_input": self.yaw_input}
        if self.tap is not None:
            sp = self.tap.speed
            motion["can_age_s"] = None if sp is None else round(now - sp[1], 1)
            motion["can_frames"] = self.tap.frames
        last_err = f.errors[-1].get("reason") if f.errors else None
        src = self.source
        if isinstance(src, SourceSelector):
            gnss_source = src.selected.name if src.selected is not None else None
        else:
            gnss_source = src.name if src.reports_fix and src.has_fix(now) else None
        return {"enabled": True, "source": self.source.name, "synthetic": self.source.name == "synthetic",
                "gnss_source": gnss_source,
                "base_source": self.base_source.name, "synthetic_control": self.synthetic_control,
                "session": dict(self.session) if self.session else None,
                "last_session_end": self.last_session_end,
                "active": self._active, "suspended": self.suspended,
                "connected": f.connected, "socket": f.path,
                "sent": f.sent, "dropped": f.dropped, "connects": f.connects,
                "motion_sent": self.counts["motion"], "gnss_sent": self.counts["gnss"],
                "none_sent": self.counts["none"], "errors": f.errors_total, "last_error": last_err,
                "reset_sent": self.counts["reset"], "reset_pending": self._reset_pending is not None,
                "last_reset": self.last_reset,
                "mapd_accepts": list(f.accepts) if getattr(f, "accepts", None) is not None else None,
                # who answers on position.sock: "chris-integrator" (L44 layout) or "roadsense-mapd" (legacy)
                "server": (getattr(f, "server", None) or {}).get("server"),
                "vehicle_api": self.vehicle_api(),
                "controls_sent": self.counts["controls"], "body_sent": self.counts["body"],
                "powertrain_sent": self.counts["powertrain"],
                "vehicle_sent": self.counts["vehicle"], "objects_sent": self.counts["objects"],
                "motion": motion, "gnss": self.source.status(now)}

    def raw_fix(self, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """The newest raw fix of the current source (REST only: coordinates are
        kept out of the state mirror)."""
        now = self._clock() if now is None else now
        r = self.source.last_raw
        if r is None:
            return None
        return {"lat": r[0], "lon": r[1], "hacc_m": r[2], "age_s": round(now - r[3], 1),
                "source": self.source.tag or self.source.name}

    def _status(self, now: float, force: bool = False) -> None:
        if self._publish_status is None:
            return
        if not force and now - self._last_status_t < self.cfg.status_s:
            return
        self._last_status_t = now
        st = self.status(now)
        if st != self._last_status:
            self._last_status = st
            try:
                self._publish_status(st)
            except Exception:  # noqa: BLE001 - never kill the feeder
                logger.exception("position feeder status publish failed")

    # ── thread ───────────────────────────────────────────────────────────

    def _run(self) -> None:
        period = 1.0 / max(1.0, min(50.0, self.cfg.motion_hz))
        nxt = self._clock()
        while not self._stop.is_set():
            if not self._active:
                if self.feed.connected:
                    self.feed.close()
                self._fix_ok = None
                self._status(self._clock(), force=True)
                self._wake.wait(1.0)
                self._wake.clear()
                nxt = self._clock()
                continue
            try:
                self.step()
            except Exception:  # noqa: BLE001 - never kill the feeder
                logger.exception("position feeder step failed")
            nxt += period
            now = self._clock()
            if nxt < now:
                nxt = now + period
            self._stop.wait(nxt - now)
        self.feed.close()
