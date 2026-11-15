"""Top of the band a chirp measurement can be trusted to (PStrustBand).

It bounds where a prediction may be evaluated; it is never a filter cutoff (the chirp excitation falls about 20 dB
above 30 Hz, so coherence drops for reasons that have nothing to do with gyro noise; Betaflight issue #5258).
"""
import numpy as np


def trust_band(freq, C, coh_min=0.8, run_len=5, f_lo=None):
    """The last bin before the first run of run_len bins under coh_min above f_lo (at least 2 Hz); the second
    bin at the lowest; the top bin when no run is lost."""
    if f_lo is None or not f_lo > 2:
        f_lo = 2
    freq = np.asarray(freq, dtype=float).ravel()
    C = np.asarray(C, dtype=float).ravel()
    low = (freq > f_lo) & (C < coh_min)
    if len(low) >= run_len:
        hit = np.nonzero(np.convolve(low.astype(float), np.ones(run_len), 'valid') == run_len)[0]
        if hit.size:
            i_bad = hit[0] + 1  # 1-based, as in Octave
            return float(freq[max(i_bad - 1, 2) - 1])
    return float(freq.max())
