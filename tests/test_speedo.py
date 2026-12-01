"""Cruise speeds in speedometer units (cyberpunk_computer/ui/scene/speedo.py).

Pure Python; the fit test reads the 2026-11-13 drive from the repo."""

import gzip
import json
import os

import pytest

from cyberpunk_computer.ui.scene.speedo import (
    LEARN_MIN_SAMPLES, SPEEDO_GAIN, SPEEDO_OFFSET_KMH, Speedometer, base_display_kmh)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def drive(sp: Speedometer, true_kmh: float, display_kmh: float, seconds: float, t0: float = 0.0,
          dt: float = 0.1) -> float:
    """Steady driving: one frame every dt; returns the end time."""
    t = t0
    while t < t0 + seconds:
        sp.observe(true_kmh, display_kmh, t)
        t += dt
    return t


def test_base_model_matches_the_cruise_holds():
    # 2026-11-16: speedometer 49 while 21D3 B = 45, 46 while B = 42
    sp = Speedometer()
    assert sp.display_kmh(45) == 49 and sp.display_kmh(42) == 46
    assert sp.display_kmh(50) == 55 and sp.display_kmh(80) == 87 and sp.display_kmh(100) == 109
    assert sp.display_kmh(None) is None and sp.display_kmh(0) is None
    assert base_display_kmh(0.0) == 0.0


def _pairs_2026_11_13():
    """(true, FE:24) on the steady samples of the 2026-11-13 drive: the CAN
    0x0B4 fixture and the BEAN capture aligned on the FE:26 value changes."""
    rows = []
    with gzip.open(os.path.join(ROOT, "tests/fixtures/fuel_drive_2026-11-13.csv.gz"), "rt") as f:
        for line in f:
            if line.startswith("#"):
                continue
            p = line.strip().split(",")
            if len(p) == 4:
                rows.append(p)
    can = [(float(t), (int(d[10:12], 16) * 256 + int(d[12:14], 16)) * 0.01)
           for t, b, i, d in rows if b == "C" and i == "0B4"]
    f26 = [(float(t), d) for t, b, i, d in rows if b == "B" and i == "FE:26"]
    b24, b26 = [], []
    with gzip.open(os.path.join(ROOT, "docs/data/bean/2026-11-13_drive_ig_on.ndjson.gz"), "rt") as f:
        for line in f:
            e = json.loads(line)
            if e.get("type") != "frame" or not e.get("ok") or e["dst"] != "FE":
                continue
            if e["mes"] == "24":
                b24.append((e["ts"], int(e["data"][:2], 16)))
            elif e["mes"] == "26":
                b26.append((e["ts"], e["data"]))

    def first_change(seq, data):
        return next(t for t, d in seq if d == data)

    off = first_change(b26, "11DC") - first_change(f26, "11DC")
    ct = [t + off for t, _ in can]
    cv = [v for _, v in can]

    def at(t):
        import bisect
        k = bisect.bisect_left(ct, t)
        if k <= 0 or k >= len(ct) or ct[k] - ct[k - 1] > 0.5:
            return None
        a = (t - ct[k - 1]) / (ct[k] - ct[k - 1])
        return cv[k - 1] + a * (cv[k] - cv[k - 1])

    out = []
    for t, disp in b24:
        v, v0, v1 = at(t), at(t - 1.0), at(t + 1.0)
        if None in (v, v0, v1) or v <= 15 or abs(v1 - v0) / 2 >= 0.5:
            continue
        out.append((v, disp))
    return out


def test_base_model_is_the_fit_of_the_2026_11_13_drive():
    pairs = _pairs_2026_11_13()
    assert len(pairs) >= 80
    n = len(pairs)
    sx = sum(x for x, _ in pairs)
    sy = sum(y for _, y in pairs)
    sxx = sum(x * x for x, _ in pairs)
    sxy = sum(x * y for x, y in pairs)
    gain = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    offset = (sy - gain * sx) / n
    assert gain == pytest.approx(SPEEDO_GAIN, abs=0.01)
    assert offset == pytest.approx(SPEEDO_OFFSET_KMH, abs=0.3)
    # the shown (rounded) reading is the speedometer's on most steady samples, never 2 off
    err = [abs(int(base_display_kmh(x) + 0.5) - y) for x, y in pairs]
    assert sum(e == 0 for e in err) / n > 0.75 and max(err) <= 1
    # a plain +12 % is worse
    err12 = [abs(int(1.12 * x + 0.5) - y) for x, y in pairs]
    assert sum(err12) > sum(err)


def test_learns_the_band_and_updates_a_base_value_once():
    sp = Speedometer()
    assert sp.display_kmh(100) == 109                       # base: 108.5
    assert sp.correction(100.0) is None
    t = drive(sp, 100.0, 110.0, 5.0)                         # < LEARN_MIN_SAMPLES samples
    assert sp.correction(100.0) is None and sp.display_kmh(100) == 109
    drive(sp, 100.0, 110.0, 20.0, t)
    assert sp.correction(100.0) == pytest.approx(1.5)
    assert sp.display_kmh(100) == 110                        # the one recompute
    assert sp.display_kmh(97) == 107                         # 105.3 + 1.5 (same band)


def test_held_value_does_not_flicker():
    sp = Speedometer()
    t = drive(sp, 100.0, 110.0, 30.0)
    assert sp.display_kmh(100) == 110
    # the residual drifts across the rounding edge: the shown number stays
    for disp in (109.0, 111.0, 109.0, 111.0):
        t = drive(sp, 100.0, disp, 30.0, t)
        assert sp.display_kmh(100) == 110
    # a new set speed gets a fresh number; no cruise speed at all drops the held ones
    assert sp.cruise(None, None) == (None, None)
    t = drive(sp, 100.0, 108.0, 120.0, t)
    assert sp.correction(100.0) < 0.5 and sp.display_kmh(100) == 109


def test_only_steady_driving_teaches():
    sp = Speedometer()
    t, v = 0.0, 60.0
    while t < 60.0:                                          # accelerating 1 km/h/s
        sp.observe(v, v * 1.3, t)
        t += 0.1
        v += 0.1
    assert sp.correction(80.0) is None and sp.correction(100.0) is None
    drive(sp, 15.0, 30.0, 60.0, t)                           # too slow
    assert sp.correction(15.0) is None and sp.correction(20.0) is None
    sp.observe(70.0, None, 200.0)                            # FE:24 unknown: nothing
    assert sp._ref is None


def test_one_sample_per_half_second():
    sp = Speedometer()
    drive(sp, 50.0, 55.0, 10.0, dt=0.01)                     # 1000 frames, ~20 samples
    m, n = sp._bands[5]
    assert 18 <= n <= 21


def test_correction_interpolates_between_bands_and_stays_local():
    sp = Speedometer()
    t = drive(sp, 50.0, base_display_kmh(50.0) + 1.0, 30.0)
    t = drive(sp, 70.0, base_display_kmh(70.0) - 1.0, 30.0, t)
    assert sp.correction(60.0) == pytest.approx(0.0, abs=1e-9)
    assert sp.correction(55.0) == pytest.approx(0.5)
    assert sp.correction(78.0) == pytest.approx(-1.0)        # nearest band within 10 km/h
    assert sp.correction(100.0) is None                      # too far from any band
    assert sp.display_kmh(100) == 109


def test_learning_tracks_this_cars_needle_end_to_end():
    """The car at a steady true 100 km/h with the needle at 111: SET 100 reads 111."""
    sp = Speedometer()
    drive(sp, 100.4, 111.0, 30.0)
    assert sp.cruise(100, None) == (111, None)
