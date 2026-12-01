"""
Speedometer units for the cruise speeds the driver reads.

The car's speedometer (BEAN ``FE:24``, ``vehicle.display_speed_kmh``)
over-reads the true speed (CAN 0x0B4, ``vehicle.real_speed_kmh``). The
cruise ECU's set and memory speeds (``21D3`` B) are true km/h, so a raw
"SET 45" sits next to a needle at 49. Everything the driver reads about
cruise goes through ``Speedometer.display_kmh``: the number equals what the
speedometer shows while the car holds that speed. Anything physical (limits,
time gaps, the perception stack) keeps the true value.

Model (docs/MFD_MAIN_SCREEN.md, "Cruise speeds in speedometer units"):

* base: ``display = 1.075 x true + 1.0`` km/h, the least-squares fit of
  ``FE:24`` against 0x0B4 on the steady samples (|dv/dt| < 0.5 km/h/s,
  15-52 km/h true, rms 0.4 km/h) of the 2026-11-13 drive
  (tests/fixtures/fuel_drive_2026-11-13.csv.gz aligned with
  docs/data/bean/2026-11-13_drive_ig_on.ndjson.gz). A plain factor (the
  "12 %" of the notes, 0x0B4 = 0.891 x FE:24) is the through-zero average
  of the same data; it over-states the reading above ~30 km/h (45 -> 51
  instead of 49).
* the cruise value converted is ``21D3`` B itself: on the 2026-11-16 drive
  the speedometer held 49 at B 45 and 46 at B 42; base(B) gives 49 and 46
  (base(B + 0.5) would give 50 and 47).
* learnt on the car: the residual ``FE:24 - base(0x0B4)`` per 10 km/h band
  from steady driving corrects the base where the bands have data (the fit
  above has none over 52 km/h). Not stored: every start begins from the base.

A shown value is computed once per raw value and held (no flicker as the
learnt residual moves); it is recomputed only once, when a value first shown
from the base alone becomes covered by learnt data, and the held values are
dropped when no cruise speed is left (main switch off).

Pure Python (no pygame).
"""

from __future__ import annotations

import time
from typing import Dict, Optional, Tuple

SPEEDO_GAIN = 1.075
SPEEDO_OFFSET_KMH = 1.0

BAND_KMH = 10.0          # learnt residual bands, centred on multiples of 10 km/h
LEARN_MIN_KMH = 20.0     # below this the integer FE:24 and the lag dominate
LEARN_MIN_SAMPLES = 20   # ~10 s of steady driving in a band before it counts
LEARN_WINDOW = 200       # EMA length (samples) once a band is full
SAMPLE_DT_S = 0.5        # FE:24 comes about every 0.5 s
STEADY_KMH_PER_S = 0.5   # |dv/dt| above this: FE:24 lags, no sample
STEADY_MAX_DT_S = 2.0
NEAREST_BAND_KMH = 10.0  # use a lone band's residual only this close to it
BRACKET_MAX_KMH = 30.0   # interpolate between two bands at most this far apart


def base_display_kmh(true_kmh: float) -> float:
    """The speedometer reading at a true speed, from the fitted base model."""
    if true_kmh <= 0:
        return 0.0
    return SPEEDO_GAIN * true_kmh + SPEEDO_OFFSET_KMH


class Speedometer:
    """Learnt speedometer curve + the held cruise numbers."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._bands: Dict[int, Tuple[float, int]] = {}    # band -> (mean residual, samples)
        self._ref: Optional[Tuple[float, float]] = None   # (t, true km/h) at the last sample instant
        self._held: Dict[int, Tuple[int, bool]] = {}      # raw -> (shown, learnt)

    # -- learning --------------------------------------------------------------

    def observe(self, true_kmh: Optional[float], display_kmh: Optional[float],
                now: Optional[float] = None) -> None:
        """One frame of the two live speeds (either None = not known)."""
        now = time.monotonic() if now is None else now
        if true_kmh is None or display_kmh is None:
            self._ref = None
            return
        ref = self._ref
        if ref is not None and 0 <= now - ref[0] < SAMPLE_DT_S:
            return                       # at most one sample per FE:24 period
        self._ref = (now, true_kmh)
        if ref is None:
            return
        dt = now - ref[0]
        if not 0 < dt <= STEADY_MAX_DT_S or abs(true_kmh - ref[1]) / dt > STEADY_KMH_PER_S:
            return
        if true_kmh < LEARN_MIN_KMH:
            return
        band = int(true_kmh / BAND_KMH + 0.5)
        mean, n = self._bands.get(band, (0.0, 0))
        n += 1
        r = display_kmh - base_display_kmh(true_kmh)
        mean += (r - mean) / min(n, LEARN_WINDOW)
        self._bands[band] = (mean, n)

    def correction(self, true_kmh: float) -> Optional[float]:
        """Learnt residual at a true speed, or None where no band covers it."""
        full = sorted((b * BAND_KMH, m) for b, (m, n) in self._bands.items() if n >= LEARN_MIN_SAMPLES)
        lo = [c for c in full if c[0] <= true_kmh]
        hi = [c for c in full if c[0] >= true_kmh]
        if lo and hi:
            (x0, y0), (x1, y1) = lo[-1], hi[0]
            if x1 == x0:
                return y0
            if x1 - x0 <= BRACKET_MAX_KMH:
                return y0 + (y1 - y0) * (true_kmh - x0) / (x1 - x0)
        near = min(full, key=lambda c: abs(c[0] - true_kmh), default=None)
        if near is not None and abs(near[0] - true_kmh) <= NEAREST_BAND_KMH:
            return near[1]
        return None

    def estimate(self, true_kmh: float) -> Tuple[float, bool]:
        """(speedometer reading at a true speed, learnt correction used)."""
        c = self.correction(true_kmh)
        return base_display_kmh(true_kmh) + (c or 0.0), c is not None

    # -- what the driver reads ---------------------------------------------------

    def display_kmh(self, raw_kmh: Optional[float]) -> Optional[int]:
        """A cruise speed (21D3 B, true km/h) in speedometer units, held."""
        if not raw_kmh or raw_kmh <= 0:
            return None
        raw = int(raw_kmh)
        held = self._held.get(raw)
        if held is not None and held[1]:
            return held[0]
        v, learnt = self.estimate(float(raw))
        if held is not None and not learnt:
            return held[0]
        shown = int(v + 0.5)
        self._held[raw] = (shown, learnt)
        return shown

    def cruise(self, set_kmh: Optional[float], mem_kmh: Optional[float]) -> Tuple[Optional[int], Optional[int]]:
        """(set, memory) in speedometer units; no cruise speed at all drops the held values."""
        if not set_kmh and not mem_kmh:
            self._held.clear()
            return None, None
        return self.display_kmh(set_kmh), self.display_kmh(mem_kmh)


# The one instance the screens share (scene inputs feed it every frame).
SPEEDO = Speedometer()


__all__ = ["SPEEDO", "SPEEDO_GAIN", "SPEEDO_OFFSET_KMH", "Speedometer", "base_display_kmh"]
