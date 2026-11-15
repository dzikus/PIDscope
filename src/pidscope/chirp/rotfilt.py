"""Rotating demodulation filter (PSrotFiltFilt, after pichim/bf_controller_tuning apply_rotfiltfilt.m): keeps the
part of a signal that follows the chirp's phase."""
import numpy as np


def butter2_tustin(wn, D, Ts):
    """2nd-order lowpass wn^2 / (s^2 + 2 D wn s + wn^2), bilinear transform."""
    k = 2 / Ts
    k2, wn2 = k * k, wn * wn
    den = k2 + 2 * D * wn * k + wn2
    b = np.array([wn2, 2 * wn2, wn2]) / den
    a = np.array([1.0, 2 * (wn2 - k2) / den, (k2 - 2 * D * wn * k + wn2) / den])
    return b, a


def octave_filtfilt(b, a, x):
    """The signal package's filtfilt (1.4.7) step for step: odd reflection of 3*(n-1) samples (scipy pads 3*n by
    default), initial states from cumsum(b - kdc*a) (scipy solves a linear system for them)."""
    from scipy.signal import lfilter  # here, not on top: scipy.signal takes 1 s to import, the window opens without it

    b, a = np.asarray(b, dtype=float), np.asarray(a, dtype=float)
    n = max(len(a), len(b))
    lrefl = 3 * (n - 1)
    a = np.r_[a, np.zeros(n - len(a))]
    b = np.r_[b, np.zeros(n - len(b))]
    x = np.asarray(x)
    lx = len(x)
    if lx <= lrefl:
        raise ValueError(f'filtfilt: X must be a vector or matrix with length greater than {lrefl}')
    kdc = b.sum() / a.sum()
    si = np.cumsum((b - kdc * a)[::-1])[::-1][1:] if np.isfinite(kdc) else np.zeros(n - 1)
    v = np.r_[2 * x[0] - x[lrefl:0:-1], x, 2 * x[-1] - x[-2:-lrefl - 2:-1]]
    v = lfilter(b, a, v, zi=si * v[0])[0]
    v = lfilter(b, a, v[::-1], zi=si * v[-1])[0][::-1]
    return v[lrefl:lrefl + lx]


def rot_filt_filt(signal, sinarg, fs):
    b, a = butter2_tustin(2 * np.pi * 10, np.sqrt(3) / 2, 1 / fs)
    p = np.exp(1j * np.asarray(sinarg, dtype=float).ravel())
    s = np.asarray(signal, dtype=float).ravel()
    # Octave filters s p and s conj(p) and takes half the sum of the two turned back. The coefficients are real, so
    # the second is the first's conjugate, the two turned back are conjugates too, and half their sum is the real
    # part of one, to the bit: the filter runs once (it is most of a chirp's measurement, four signals an axis)
    return np.real(octave_filtfilt(b, a, s * p) * np.conj(p))
