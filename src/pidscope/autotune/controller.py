"""The Betaflight PID controller as a frequency response (PSbuildController, PSbfFilters, PSnotchQ,
PSautotuneBasis). Output units match the logged axisP/axisI/axisD/axisF.

A = Kp + Ki/s on the error, D = Kd s Hdterm on the gyro (enters the loop with a minus sign), F = Kff s on the
setpoint. F is the weakest: the firmware differentiates the setpoint at the RX rate and smooths it; this models a
plain derivative at the PID rate.
"""
import numpy as np

PTERM_SCALE = 0.032029
ITERM_SCALE = 0.244381
DTERM_SCALE = 0.000529
FF_SCALE = 0.013754


def bf_filters(kind, fc, fs, Q=1 / np.sqrt(2)):
    """(b, a) of a BF filter: 'pt1', 'pt2', 'pt3', 'biquad', 'notch'; (1, 1) when fc is off or past Nyquist."""
    if fc <= 0 or fc >= fs / 2:
        return np.array([1.0]), np.array([1.0])
    Ts = 1 / fs
    kind = kind.lower()

    def pt1(f):
        k = Ts / (1 / (2 * np.pi * f) + Ts)
        return np.array([k, 0.0]), np.array([1.0, -(1 - k)])

    if kind == 'pt1':
        return pt1(fc)
    if kind in ('pt2', 'pt3'):
        n, corr = (2, 1.553773974) if kind == 'pt2' else (3, 1.961459177)
        b1, a1 = pt1(fc * corr)
        b, a = b1, a1
        for _ in range(n - 1):
            b, a = np.convolve(b, b1), np.convolve(a, a1)
        return b, a
    if kind in ('biquad', 'notch'):
        w0 = 2 * np.pi * fc / fs
        q = 1 / np.sqrt(2) if kind == 'biquad' else Q
        alpha = np.sin(w0) / (2 * q)
        a0 = 1 + alpha
        if kind == 'biquad':
            b = np.array([(1 - np.cos(w0)) / 2, 1 - np.cos(w0), (1 - np.cos(w0)) / 2]) / a0
        else:
            b = np.array([1, -2 * np.cos(w0), 1]) / a0
        return b, np.array([1, -2 * np.cos(w0) / a0, (1 - alpha) / a0])
    return np.array([1.0]), np.array([1.0])


def notch_q(center, cutoff):
    if center <= 0 or cutoff <= 0 or cutoff >= center:
        return 0
    return center * cutoff / (center ** 2 - cutoff ** 2)


def freqz(b, a, freq, fs):
    """Octave's freqz(b, a, f, Fs) on given frequencies: polynomials in z^-1."""
    zm1 = np.exp(-1j * 2 * np.pi * np.asarray(freq, dtype=float) / fs)
    return np.polyval(np.asarray(b)[::-1], zm1) / np.polyval(np.asarray(a)[::-1], zm1)


def _dterm_chain(fp, fs, freq):
    """The D-term filters. A dynamic LPF 1 (Betaflight 4.1+, the 4.3+ default 75..150 Hz) at fp['throttle'] (0..1, as
    flown where the plant was measured): the quad does not use its static Hz then; with no throttle given, the static
    Hz, as Octave takes it."""
    d = dict(dterm_lpf1_type=0, dterm_lpf1_hz=0, dterm_lpf2_type=0, dterm_lpf2_hz=0, dterm_notch_hz=0,
             dterm_notch_cut=0)
    if isinstance(fp, dict):
        d.update({k: fp[k] for k in d if fp.get(k) is not None})
        lo, hi = fp.get('dterm_lpf1_dyn_min_hz') or 0, fp.get('dterm_lpf1_dyn_max_hz') or 0
        if fp.get('throttle') is not None and hi > lo > 0:
            from ..core.filtersim import dyn_cutoff
            d['dterm_lpf1_hz'] = float(dyn_cutoff(fp['throttle'], lo, hi, fp.get('dterm_lpf1_dyn_expo') or 0))
    H = np.ones(len(freq), dtype=complex)
    q = notch_q(d['dterm_notch_hz'], d['dterm_notch_cut'])
    if q > 0:
        H = H * freqz(*bf_filters('notch', d['dterm_notch_hz'], fs, q), freq, fs)
    types = ('pt1', 'biquad', 'pt2', 'pt3')
    for t, hz in ((d['dterm_lpf1_type'], d['dterm_lpf1_hz']), (d['dterm_lpf2_type'], d['dterm_lpf2_hz'])):
        if hz > 0 and 0 <= t < len(types):
            H = H * freqz(*bf_filters(types[int(t)], hz, fs), freq, fs)
    return H


def build_controller(gains, fp, fs, freq):
    """(A, D, F). gains: P, I, D, F as entered, optional tpa and axis (yaw runs 2.5x the I gain)."""
    tpa = 1 if gains.get('tpa') is None else gains['tpa']
    axis = 0 if gains.get('axis') is None else gains['axis']
    Kp = gains['P'] * PTERM_SCALE * tpa
    Ki = gains['I'] * ITERM_SCALE
    Kd = gains['D'] * DTERM_SCALE * tpa
    Kf = gains['F'] * FF_SCALE * 0.01  # pid_init.c divides the slider by 100
    if axis == 2:
        Ki = Ki * 2.5
    Ts = 1 / fs
    freq = np.asarray(freq, dtype=float).ravel()
    zinv = np.exp(-2j * np.pi * freq * Ts)
    dc = freq == 0
    with np.errstate(divide='ignore', invalid='ignore'):
        A = Kp + Ki * Ts / (1 - zinv)
    if dc.any():
        A[dc] = np.inf if Ki > 0 else Kp
    deriv = (1 - zinv) / Ts
    D = Kd * deriv * _dterm_chain(fp, fs, freq)
    F = Kf * deriv
    return A, D, F


def basis(gains, fp, fs, freq):
    """The controller family as four fixed responses: A = p Ap + i Ai, D = d D1, F = f F1, on freq > 0."""
    freq = np.asarray(freq, dtype=float).ravel()
    keep = freq > 0
    f = freq[keep]
    g = dict(axis=0 if gains.get('axis') is None else gains['axis'], tpa=gains.get('tpa'))
    Ap, D1, F1 = build_controller(dict(g, P=1, I=0, D=1, F=1), fp, fs, f)
    Ai, _, _ = build_controller(dict(g, P=0, I=1, D=0, F=0), fp, fs, f)
    return dict(keep=keep, freq=f, Ap=Ap, Ai=Ai, D1=D1, F1=F1)
