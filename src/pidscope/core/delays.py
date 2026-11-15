"""The delays the 2D spectrum window prints (PSplotSpec2D), each the lag of the largest cross-correlation within
+-30 ms of two signals smoothed over 50 samples (the moving-average shim):

gyro_filter_ms   gyro against the prefiltered gyro (gyroUnfilt, or the debug channels in GYRO_SCALED mode); under
                 0.1 ms or without it: None. Octave takes debug[0] when gyroUnfilt is not logged, whatever the debug
                 mode put in it.
sp_smoothing_ms  setpoint against the prefiltered gyro; under 0.1 ms or without it: None
sp_gyro_ms       per axis gyro against setpoint; under 0.1 ms: 0
dterm_filter_ms  axisD against the D computed from the raw gyro (axisDpf); under 0.1 ms: None
and the phase the filter delays cost at 1000 / sp_gyro_ms[roll] Hz, plus the columns the notch overlay (FFT_FREQ
debug, INAV's gyroPeak fields) and the RPM overlay (RPM_FILTER) draw.
"""
import numpy as np

from ..io.header import in_mode
from ..octave import oround
from .smooth import smooth_moving
from .units import phase_shift_deg


def _exact(a, b, m):
    """c(m) = sum a(n+m) b(n), one dot product over the samples both have."""
    n = len(a)
    return np.dot(a[max(0, m):n + min(0, m)], b[max(0, -m):n - max(0, m)]) if abs(m) < n else 0.0


def xcorr(a, b, maxlag):
    """(lags, c): c(m) = sum a(n+m) b(n) for m = -maxlag..maxlag (the signal package's xcorr, no scaling)."""
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    lags = np.arange(-maxlag, maxlag + 1)
    return lags, np.array([_exact(a, b, m) for m in lags])


def _every_lag(a, b, maxlag):
    """xcorr(a, b, maxlag)'s c to about 1e-15 of |a| |b|, every lag at once: b cut into blocks, each against the
    stretch of a it meets within the lags, by transforms of the blocks' length (short ones, all blocks in one call:
    a transform of the whole signal cost more than the dot products it was to save at 2 kHz)."""
    from scipy import fft  # here, not on top: the window opens without scipy

    n = len(a)
    nf = fft.next_fast_len(max(8 * maxlag, 4096), real=True)
    size = nf - 2 * maxlag  # b's samples in a block; a's stretch is maxlag longer at each end
    k = -(-n // size)
    ap = np.zeros(k * size + 2 * maxlag)
    ap[maxlag:maxlag + n] = a
    whole = np.zeros(k * size)
    whole[:n] = b
    bp = np.zeros((k, nf))
    bp[:, maxlag:maxlag + size] = whole.reshape(k, size)
    fb = fft.rfft(bp, axis=1)
    np.conj(fb, out=fb)
    fb *= fft.rfft(np.lib.stride_tricks.sliding_window_view(ap, nf)[::size], axis=1)
    r = fft.irfft(fb.sum(axis=0), nf)
    return np.concatenate((r[nf - maxlag:], r[:maxlag + 1]))


def peak_lags(a, b, maxlag):
    """The lags at which xcorr(a, b, maxlag) is largest, as Octave's find(c == max(c)) gives them (max passes NaN
    over; none when every lag is NaN), without the whole of c: a dot product over the whole window for each lag was
    most of the delays (481 lags at 8 kHz, six pairs of signals), and many times slower with the cores busy.
    Transforms give every lag at once, to about 1e-15 of |a| |b|; the lags they put within 1e-9 of that from the
    top are the only ones that can be the largest, and among them the same dot products as before decide, so the
    answer is the same to the bit."""
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    n = len(a)
    lags = np.arange(-maxlag, maxlag + 1)
    if n and (not a.any() or not b.any()) and np.isfinite(a).all() and np.isfinite(b).all():
        return lags  # one of them all zeros (a stick never moved): every lag's sum is 0, all of them the largest
    if n > 8 * len(lags):  # under that the dot products are the quicker way
        r = _every_lag(a, b, maxlag)
        tol = 1e-9 * np.sqrt(np.dot(a, a) * np.dot(b, b))
        if np.isfinite(tol) and np.isfinite(r).all():  # else (a NaN or Inf sample) every lag, as before
            lags = lags[r >= r.max() - tol]
    c = np.array([_exact(a, b, m) for m in lags])
    ok = ~np.isnan(c)
    return lags[c == c[ok].max()] if ok.any() else lags[:0]


def _lag_ms(a, b, maxlag, period_us, first=True):
    hit = peak_lags(a, b, maxlag)
    with np.errstate(invalid='ignore'):
        if first:
            # Octave's [~, i] = max(c): the first of the largest; the first lag when every one is NaN (one NaN
            # sample, carried through the window by the moving average), which raised IndexError here
            return (hit[0] if len(hit) else -maxlag) * (period_us / 1000)
        return hit[0] * (period_us / 1000) if len(hit) == 1 else hit * (period_us / 1000)


def blank_under(d):
    """Under 0.1 ms the window prints a blank; NaN is not under it and prints NaN."""
    return None if d < 0.1 else float(d)


def zero_under(d):
    return 0.0 if d < 0.1 else float(d)


def phase_at(delay_ms, sp_gyro_ms):
    """round(PSphaseShiftDeg(delay, 1000 / sp_gyro_ms)), 0 where either is missing."""
    if delay_ms is None or not sp_gyro_ms or sp_gyro_ms <= 0 or not np.isfinite(delay_ms):
        return 0
    return int(oround(phase_shift_deg(delay_ms, 1000 / sp_gyro_ms)))


def filter_delays(T, sel, lograte, debug_mode, debug_idx, fw_major):
    with np.errstate(divide='ignore'):
        period = np.float64(1000) / np.float64(lograte)  # us per sample; a 0 kHz log: Inf, as Octave
    maxlag = int(oround(30000 / period))
    sm = lambda c: smooth_moving(T[c][sel], 50)  # noqa: E731
    out = dict(gyro_filter_ms=None, sp_smoothing_ms=None, sp_gyro_ms=[0.0, 0.0, 0.0], dterm_filter_ms=None,
               gyro_phase_deg=0, dterm_phase_deg=0, notch=None, rpm=None)
    # gyroPrefilt is in the flight only where the log has the prefiltered gyro (flight.ready)
    pg = sm('gyroPrefilt_0_') if 'gyroPrefilt_0_' in T else None
    try:
        g = [sm(f'gyroADC_{a}_') for a in range(3)]
        s = [sm(f'setpoint_{a}_') for a in range(3)]
        if len(g[0]) == 0:
            raise KeyError('empty window')  # xcorr on empty vectors fails in Octave: the initial zeros stay
        if pg is not None:
            out['gyro_filter_ms'] = blank_under(_lag_ms(g[0], pg, maxlag, period))
        if all(np.isfinite(x).any() for x in s):  # KISS logs no rates: its setpoint is NaN, these stay unmeasured
            if pg is not None:
                out['sp_smoothing_ms'] = blank_under(_lag_ms(s[0], pg, maxlag, period))
            out['sp_gyro_ms'] = [zero_under(_lag_ms(g[a], s[a], maxlag, period)) for a in range(3)]
        if 'axisDpf_0_' in T and 'axisD_0_' in T:
            d = _lag_ms(sm('axisD_0_'), sm('axisDpf_0_'), maxlag, period, first=False)
            # Octave takes every lag at the maximum here; one is the case that prints
            out['dterm_filter_ms'] = blank_under(d) if np.ndim(d) == 0 else None
    except KeyError:
        pass
    out['gyro_phase_deg'] = phase_at(out['gyro_filter_ms'], out['sp_gyro_ms'][0])
    out['dterm_phase_deg'] = phase_at(out['dterm_filter_ms'], out['sp_gyro_ms'][0])
    out.update(debug_overlays(T, sel, debug_mode, debug_idx, fw_major))
    return out


PEAKS = ('gyroPeakRoll', 'gyroPeakPitch', 'gyroPeakYaw')  # INAV 6+: each axis's dynamic notch centres, Hz


def debug_overlays(T, sel, debug_mode, debug_idx, fw_major):
    """The columns the overlays draw: the dynamic notch centres, one set per axis (roll, pitch, yaw), and the motor
    frequencies in RPM_FILTER mode (debug 0..3); None for what the log does not hold. The centres: INAV 6+'s
    gyroPeak* fields (0 until a peak is found), else the FFT_FREQ debug: three from debug FFT_FIRST times FFT_SCALE
    (Betaflight's from debug 1 since 1fb73b36f, Rotorflight's in tenths of a Hz), one axis's, drawn on all three
    as Octave does; with FFT_AXES (INAV 2.5-4.0) debug k is axis k's one centre."""
    dbg = lambda ks: np.column_stack([T[f'debug_{k}_'][sel] for k in ks])  # noqa: E731
    out = dict(notch=None, rpm=None)
    if all(f'{p}_0_' in T for p in PEAKS):
        peaks = [np.column_stack([np.asarray(T[f'{p}_{k}_'], float)[sel] for k in range(3)]) for p in PEAKS]
        if any((x > 0).any() for x in peaks):
            out['notch'] = peaks
    elif in_mode(debug_idx, debug_mode, 'FFT_FREQ'):
        first = debug_idx.get('FFT_FIRST', 1 if fw_major >= 2025 else 0)
        scale = debug_idx.get('FFT_SCALE', 1.0)
        if debug_idx.get('FFT_AXES'):
            out['notch'] = [dbg((first + a,)) * scale for a in range(3)]
        else:
            out['notch'] = [dbg((first, first + 1, first + 2)) * scale] * 3
        # every centre 0: the dynamic notch did not run (Betaflight 2026.6.0-6.2 on a 2 kHz PID loop); drawn at 0 Hz
        # it showed nothing, the box on and no word why
        if not any((np.asarray(x) > 0).any() for x in out['notch']):
            out['notch'], out['notch_off'] = None, True
    if in_mode(debug_idx, debug_mode, 'RPM_FILTER'):
        out['rpm'] = dbg((0, 1, 2, 3))
    return out
