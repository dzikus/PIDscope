"""Small conversions of the Octave PIDscope (PSPercent, PSphaseShiftDeg)."""
import numpy as np


def stick_percent(x):
    """RC command (-500..500) as percent of full stick, sign dropped."""
    return np.abs(np.asarray(x, dtype=float)) / 500 * 100


def phase_shift_deg(delay_ms, freq_hz):
    """The phase a delay costs at a frequency."""
    return delay_ms / (1000 / freq_hz) * 360
