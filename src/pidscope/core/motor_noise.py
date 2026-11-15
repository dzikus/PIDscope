"""The Motor / Prop Noise window's numbers (PSplotMotorNoise).

Per motor the PSD of its mean-removed command, its level over 100..600 Hz (10 log10 of the mean linear PSD), the
same over the bands 20-80 (propwash), 80-200, 200-500 and 500-fMax Hz (upper edges open), the noisiest and quietest
motor, and per gyro axis the coherence of each motor with it (Welch, 1024 points, half overlap, segment means
removed, floor((N - nfft) / step) segments as the window takes them).
"""
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from ..octave import hann, nan_down, oround
from .spectrum import spec2d


def _centred(x):
    """x less its mean; nothing stays nothing (a range of no samples: numpy warned on the mean of nothing)."""
    return x - x.mean() if x.size else x


def _segments(x, nfft):
    """mscohere_simple's segments of x (half overlap, each one's mean removed, Hann), transformed to their nfft/2+1
    bins; None under one segment."""
    from scipy.fft import rfft

    x = np.asarray(x, dtype=float).ravel()
    step = nfft - int(oround(nfft * 0.5))
    nseg = (len(x) - nfft) // step
    if nseg < 1:
        return None
    xs = x[np.arange(nseg)[:, None] * step + np.arange(nfft)[None, :]]
    return rfft((xs - xs.mean(axis=1, keepdims=True)) * hann(nfft), axis=1, workers=-1)


def _coherence(X, Y, nhalf):
    if X is None or Y is None:
        return np.zeros(nhalf)
    Sxx = np.sum((X * np.conj(X)).real, axis=0)
    Syy = np.sum((Y * np.conj(Y)).real, axis=0)
    Sxy = np.sum(Y * np.conj(X), axis=0)
    return np.abs(Sxy) ** 2 / (Sxx * Syy + 1e-12)


def coherence(x, y, fs, nfft=1024):
    """(Cxy, f) as mscohere_simple in PSplotMotorNoise.m."""
    nhalf = nfft // 2 + 1
    return _coherence(_segments(x, nfft), _segments(y, nfft), nhalf), np.arange(nhalf) * fs / nfft


def _level(f, s, lo, hi, upper_open):
    if f is None:
        return 0.0  # under 4 samples there is no spectrum, and the window reads 0 dB
    m = (f >= lo) & ((f < hi) if upper_open else (f <= hi))
    with np.errstate(divide='ignore'):  # no power in the band (a constant motor): -inf dB
        return float(10 * np.log10(np.mean(10 ** (s[m] / 10)))) if m.any() else 0.0


def analyse(T, sel, fs):
    """fs in Hz. Raises ValueError without motor columns."""
    n_mot = max([m + 1 for m in range(4) if f'motor_{m}_' in T], default=0)
    if n_mot == 0:
        raise ValueError('No motor data in log')
    F = fs / 1000
    mot = [T[f'motor_{m}_'][sel] for m in range(n_mot)]
    gyr = [T[f'gyroADC_{a}_'][sel] for a in range(3)]
    # the spectra side by side: their transforms let go of the GIL
    with ThreadPoolExecutor(4) as pool:
        specs = list(pool.map(lambda x: spec2d(_centred(x), F, True), mot + gyr))
    mspec, gspec = specs[:n_mot], specs[n_mot:]
    fmax = min(fs / 2, 1000)
    rms = np.array([_level(f, s, 100, 600, False) for f, s in mspec])
    worst, best = int(np.argmax(rms)), int(np.argmin(rms))
    bands = [(20, 80), (80, 200), (200, 500), (500, int(oround(fmax)))]
    band_db = np.array([[_level(f, s, lo, hi, True) for lo, hi in bands] for f, s in mspec])
    # each signal's segments transformed once for all its pairs (each pair cut its own: 0.6 s of a 4 min flight)
    M = [_segments(_centred(m), 1024) for m in mot]
    coh = []
    for g in gyr:
        G = _segments(_centred(g), 1024)
        coh.append(dict(Cxy=[_coherence(X, G, 513) for X in M], f=np.arange(513) * fs / 1024))
    with np.errstate(invalid='ignore'):  # -inf dB both (motors of no power): NaN
        spread = float(rms[worst] - rms[best])
    return dict(nMotors=n_mot, fMax=fmax, motor_spec=mspec, gyro_spec=gspec, rms_db=rms, noisiest=worst,
                quietest=best, spread=spread, bands=bands, band_db=band_db, coherence=coh)


HARMONICS = 3


def _window_psd(x, nw, win, fs):
    w = hann(win)
    P = np.abs(np.fft.fft(np.asarray(x, float)[:nw * win].reshape(nw, win) * w, axis=1)[:, :win // 2 + 1]) ** 2
    P = P / (fs * win)
    P[:, 1:-1] *= 2
    with np.errstate(divide='ignore'):
        return 10 * np.log10(P)


def _at_harmonics(P, f_win, df):
    """P read at h x each window's motor frequency, linearly between the two bins around it (NaN outside)."""
    nw, half = P.shape
    out = np.full((nw, HARMONICS), np.nan)
    for j in range(HARMONICS):
        ft = f_win * (j + 1)
        b = ft / df
        lo = np.floor(b).astype(int)
        fr = b - lo
        ok = (ft > 0) & (lo >= 0) & (lo < half - 1)
        k = np.nonzero(ok)[0]
        out[k, j] = P[k, lo[k]] * (1 - fr[k]) + P[k, lo[k] + 1] * fr[k]
    return out


def harmonics(T, sel, setup_info, fs, motors=None):
    """The Spectral Analyzer's Motor Noise column (PSplotSpec2D): the gyro's PSD in Hann windows of min(512, N/4)
    samples, read at the 1st, 2nd and 3rd harmonic of each window's mean motor frequency (eRPM x 100 / pole pairs /
    60; motor_poles from the header, 14 when it lacks it); the mean and s.d. over the windows of the filtered and,
    where logged, the prefiltered gyro. motors: which (0-based) take part, all by default. None without eRPM.
    {'axes': [dict(avg, sd, avg_pre, sd_pre) or None] x 3, 'weights', 'q'} (the RPM filter's, as text)."""
    from ..octave import str2double

    if 'eRPM_0_' not in T:
        return None
    n_em = 0
    for m in range(8):
        if f'eRPM_{m}_' in T:
            n_em = m + 1
    n = int(np.sum(sel))
    poles = str2double(dict(setup_info).get('motor_poles', ''))
    poles = poles if poles >= 2 else 14
    rpm = np.column_stack([np.asarray(T[f'eRPM_{m}_'], float)[sel] if f'eRPM_{m}_' in T else np.zeros(n)
                           for m in range(n_em)]) * 100 / (poles / 2) / 60
    win = min(512, n // 4)
    nw = n // win if win else 0
    if nw < 2:
        nw, win = 1, n
    if win < 4:
        return None
    cols = [m for m in (motors if motors is not None else range(n_em)) if m < n_em] or list(range(min(4, n_em)))
    f_win = rpm[:nw * win, cols].mean(axis=1).reshape(nw, win).mean(axis=1)
    df = fs / win
    axes = []
    for a in range(3):
        g = f'gyroADC_{a}_'
        if g not in T:
            axes.append(None)
            continue
        post = _at_harmonics(_window_psd(np.asarray(T[g])[sel], nw, win, fs), f_win, df)
        # a harmonic no window reached (above Nyquist) is NaN: nanmean and nanstd of nothing
        d = dict(avg=nan_down(np.nanmean, post), sd=nan_down(np.nanstd, post, 2, ddof=1), avg_pre=None, sd_pre=None)
        pf = f'gyroPrefilt_{a}_'
        if pf in T:
            pre = _at_harmonics(_window_psd(np.asarray(T[pf])[sel], nw, win, fs), f_win, df)
            d.update(avg_pre=nan_down(np.nanmean, pre), sd_pre=nan_down(np.nanstd, pre, 2, ddof=1))
        axes.append(d)
    si = dict(setup_info)
    return dict(axes=axes, weights=si.get('rpm_filter_weights', ''), q=si.get('rpm_filter_q', ''))
