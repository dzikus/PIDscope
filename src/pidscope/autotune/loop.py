"""The closed loop around a measured plant and its margins (PSpredictClosedLoop, PSmarginsFromL, PSstepFromFRD).

The firmware runs u = (A+F) r - (A+D) y with y = P u: L = P (A+D), S = 1/(1+L), T = P (A+F) S, Guw = (A+F) S.
"""
import numpy as np


def predict_closed_loop(P, A, D, F):
    P, A, D, F = (np.asarray(x).ravel() for x in (P, A, D, F))
    with np.errstate(invalid='ignore', divide='ignore', over='ignore'):
        L = P * (A + D)
        S = 1 / (1 + L)
        T = P * (A + F) * S
        Guw = (A + F) * S
    # the integrator is infinite at DC: the loop tracks and the controller inverts the plant
    op = ~np.isfinite(L)
    S[op] = 0
    T[op] = 1
    with np.errstate(invalid='ignore', divide='ignore'):
        Guw[op] = 1 / P[op]
    return T, L, S, Guw


def interp2(x0, x1, y0, y1, x):
    """Octave's interp1 on two points: the abscissae sorted ascending, then y = y_lo + s (y_hi - y_lo)."""
    flip = x1 < x0
    xa, xb = np.where(flip, x1, x0), np.where(flip, x0, x1)
    ya, yb = np.where(flip, y1, y0), np.where(flip, y0, y1)
    with np.errstate(invalid='ignore', divide='ignore'):
        s = (x - xa) / (xb - xa)
    return s * (yb - ya) + ya


def margins_from_L(freq, L):
    """(gm_dB, pm_deg, wcg, wcp). The first 0 dB crossing; the phase as its principal value (a quad rate loop is
    past -180 deg at the bottom of the band, so unwrapping from there puts every later value a turn out); the gain
    margin at the first phase crossover above the gain crossover. NaN where there is no crossing."""
    freq = np.asarray(freq, dtype=float).ravel()
    L = np.asarray(L).ravel()
    mag = 20 * np.log10(np.abs(L) + 1e-12)
    nan = float('nan')
    wcp = pm = wcg = gm = nan
    ch = np.nonzero(np.diff(np.sign(mag)) != 0)[0]
    if ch.size:
        ci = ch[0]
        wcp = float(interp2(mag[ci], mag[ci + 1], freq[ci], freq[ci + 1], 0.0))
        Lc = interp2(freq[ci], freq[ci + 1], L[ci], L[ci + 1], wcp)
        pm = 180 + np.angle(Lc) * 180 / np.pi
        if pm > 180:
            pm -= 360
        pm = float(pm)
    crossed = np.nonzero((np.diff(np.sign(L.imag)) != 0) & (L.real[:-1] < 0))[0]
    if not np.isnan(wcp):
        crossed = crossed[freq[crossed] > wcp]
    if crossed.size:
        ci = crossed[0]
        wcg = float(interp2(L.imag[ci], L.imag[ci + 1], freq[ci], freq[ci + 1], 0.0))
        gm = float(-interp2(freq[ci], freq[ci + 1], mag[ci], mag[ci + 1], wcg))
    return gm, pm, wcg, wcp


def step_from_frd(freq, G, fmax=None):
    """(t_ms, step) up to 500 ms: G band-limited at fmax, mirrored, inverse FFT, cumulative sum, unit DC."""
    freq = np.asarray(freq, dtype=float).ravel()
    G = np.asarray(G, dtype=complex).ravel().copy()
    if fmax is None:
        fmax = freq.max()
    G[freq > fmax] = 0
    full = np.r_[G, np.conj(G[-2:0:-1])]
    step = np.cumsum(np.real(np.fft.ifft(full)))
    if abs(G[0]) > 1e-10:
        step = step / abs(G[0])
    t = np.arange(len(step)) * (1 / (2 * freq[-1])) * 1000
    m = t <= 500
    return t[m], step[m]
