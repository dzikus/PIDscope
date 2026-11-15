"""PIDscope's smooth() shim (src/compat/smooth.m): what the Octave app runs, not MATLAB's Curve Fitting smooth.

The span is clipped to the signal length, then made odd. 'moving' cuts the window on the clipped side only at the
edges (MATLAB shrinks it symmetrically). 'lowess' is a first-degree Savitzky-Golay filter (sgolayfilt), whose edge
samples come from the line fitted to the first and last span samples; when sgolayfilt refuses (the odd span came
out longer than the signal) the shim runs the moving average three times.
"""
import functools

import numpy as np

from ..octave import oround


def _span(span, n):
    span = max(min(int(oround(span)), n), 1)
    return span + 1 if span % 2 == 0 else span


def _moving(y, span):
    """The mean over span samples centred on each one (span odd, at most len(y) + 1), the window cut on the clipped
    side at the ends: differences of the cumulative sum, as the shim takes them. The middle (every window whole)
    is two slices of the sums; the ends through their indices. Looked up through an index for every sample, a 4 min
    flight took 10 ms a signal."""
    n = len(y)
    half = span // 2
    cs = np.empty(n + 1)
    cs[0] = 0.0
    np.cumsum(y, out=cs[1:])
    out = np.empty(n)
    with np.errstate(invalid='ignore'):  # an -inf (a bin without power, in dB): NaN around it, as Octave's
        if n > 2 * half:
            out[half:n - half] = (cs[span:] - cs[:n - span + 1]) / span
        i = np.r_[np.arange(min(half, n)), np.arange(max(n - half, min(half, n)), n)]  # the ends
        lo = np.maximum(0, i - half)
        hi = np.minimum(n - 1, i + half)
        out[i] = (cs[hi + 1] - cs[lo]) / (hi - lo + 1)
    return out


def smooth_moving(y, span=5):
    y = np.asarray(y, dtype=float).ravel()
    return _moving(y, _span(span, len(y)))


@functools.lru_cache(maxsize=64)
def sgolay(p, n):
    """The Savitzky-Golay set as the signal package builds it (sgolay.m): row r is the first row of pinv of the
    Vandermonde matrix centred on point r, for the first half; the second half is the first flipped. Built once per
    (p, n) and shared, so read-only: the spectrogram smooths its 2400 windows with one (0.7 s of its 1.6)."""
    F = np.zeros((n, n))
    k = n // 2
    for r in range(k + 1):
        C = (np.arange(n) - r).astype(float)[:, None] ** np.arange(p + 1)[None, :]
        F[r] = np.linalg.pinv(C)[0]
    F[k + 1:] = F[k - 1::-1, ::-1]
    F.flags.writeable = False
    return F


def sgolayfilt(x, p, n):
    """The signal package's sgolayfilt (1.4.7): the middle row as an FIR filter, the first and last n//2 samples
    from the end rows on the end windows. NaN and Inf pass through as IEEE arithmetic carries them (scipy's
    savgol_filter refuses them), which is what a PSD with an empty bin needs."""
    from scipy.signal import lfilter  # here, not on top: scipy.signal takes 1 s to import, the window opens without it

    x = np.asarray(x, dtype=float).ravel()
    F = sgolay(p, n)
    k = n // 2
    z = lfilter(F[k, ::-1], [1.0], x)
    with np.errstate(invalid='ignore', over='ignore'):
        return np.r_[F[:k] @ x[:n], z[n - 1:], F[k + 1:] @ x[len(x) - n:]]


def smooth_lowess(y, span=5, degree=1):
    y = np.asarray(y, dtype=float).ravel()
    n = len(y)
    span = _span(span, n)
    if span <= degree:
        return y.copy()
    if span > n:
        return _moving(_moving(_moving(y, span), span), span)
    return sgolayfilt(y, degree, span)


def smooth_lowess_rows(Y, span=5, degree=1):
    """smooth_lowess of each row of Y, to the bit: the middle of every row through the filter in one call (it runs
    the same convolution row by row), each row's first and last samples from the end rows as sgolayfilt takes
    them. The spectrogram smooths its 1640 windows of a 4 min flight this way, a fifth of the time row by row."""
    from scipy.signal import lfilter

    Y = np.asarray(Y, dtype=float)
    n = Y.shape[1]
    sp = _span(span, n)
    if not Y.shape[0] or sp <= degree or sp > n:  # no filter to share: as each row does it
        return np.array([smooth_lowess(y, span, degree) for y in Y]).reshape(Y.shape)
    F = sgolay(degree, sp)
    k = sp // 2
    out = np.empty_like(Y)
    out[:, k:n - k] = lfilter(F[k, ::-1], [1.0], Y, axis=1)[:, sp - 1:]
    with np.errstate(invalid='ignore', over='ignore'):
        for y, o in zip(Y, out):  # row by row: all rows in one matrix product sum in another order
            o[:k] = F[:k] @ y[:sp]
            o[n - k:] = F[k + 1:] @ y[n - sp:]
    return out
