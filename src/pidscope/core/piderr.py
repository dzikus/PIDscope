"""The PID Error window's numbers (PSplotPIDerror) and the two-sample KS test it prints (src/compat/kstest2.m).

distribution    per axis the PID error histogram on 1 deg/s centres from -1000 to 1000, over the samples where every
                axis has |setpoint| and |error| under max_degsec (100 in the window), scaled to its peak, with its s.d.
error_vs_stick  per axis the mean |error| and its standard error where every axis stays under 10..100 % of the
                largest stick rate in the window
"""
import math

import numpy as np

CENTRES = np.arange(-1000, 1001, dtype=float)
FRACTIONS = np.arange(1, 11) / 10


def hist_centres(y, centres):
    """Octave's hist(y, centres) (hist.m, Octave 11): bins split at the midpoints, a value on a midpoint counted in
    the lower bin, everything beyond the ends in the end bins. With 11 or more equally spaced centres it bins by
    ceil((y - cutoff(1)) / d) in floating point, so a value a rounding error above a midpoint still goes down. Kept:
    the counts are what the window shows."""
    centres = np.asarray(centres, dtype=float)
    n = len(centres)
    cut = (centres[:-1] + centres[1:]) / 2
    y = np.asarray(y, dtype=float)
    y = y[~np.isnan(y)]
    d = np.diff(centres)
    if n >= 11 and np.all(d == d[0]):
        step = 1.0 if n < 3 else (centres[-1] - centres[0]) / (n - 1)
        idx = np.clip(np.ceil((y - cut[0]) / step), 0, len(cut)).astype(int)
    else:
        idx = np.searchsorted(cut, y, side='left')
    return centres, np.bincount(idx, minlength=n).astype(float)


def _std(x):
    return float(np.std(x, ddof=1)) if len(x) > 1 else (0.0 if len(x) == 1 else float('nan'))


def distribution(T, sel, max_degsec=100):
    keep = np.ones(int(np.sum(sel)), dtype=bool)
    for a in range(3):
        keep &= (np.abs(T[f'setpoint_{a}_'][sel]) < max_degsec) & (np.abs(T[f'piderr_{a}_'][sel]) < max_degsec)
    out = []
    for a in range(3):
        e = T[f'piderr_{a}_'][sel][keep]
        x, y = hist_centres(e, CENTRES)
        with np.errstate(invalid='ignore', divide='ignore'):
            y = y / y.max()
        out.append(dict(axis=a, x=x, y=y, sd=_std(e), n=int(keep.sum())))
    return out


def error_vs_stick(T, sel):
    sp = np.vstack([T[f'setpoint_{a}_'][sel] for a in range(3)])
    er = np.vstack([T[f'piderr_{a}_'][sel] for a in range(3)])
    top = np.max(np.abs(sp)) if sp.size else np.nan
    m = np.full((3, len(FRACTIONS)), np.nan)
    se = np.full((3, len(FRACTIONS)), np.nan)
    for i, f in enumerate(FRACTIONS):
        lim = top * f
        keep = (np.abs(sp) < lim).all(axis=0) & (np.abs(er) < lim).all(axis=0)
        for a in range(3):
            pe = np.abs(er[a, keep])
            if pe.size:
                m[a, i] = pe.mean()
                se[a, i] = _std(pe) / math.sqrt(pe.size)
    return m, se


def _ks_survival(lam):
    if lam <= 0:
        return 1.0
    eps = np.finfo(float).eps
    s = 0.0
    if lam < 1:
        c = -math.pi ** 2 / (8 * lam ** 2)
        for k in range(1, 51):
            t = math.exp(c * (2 * k - 1) ** 2)
            s += t
            if t <= eps * s:
                break
        return 1 - math.sqrt(2 * math.pi) / lam * s
    c = -2 * lam ** 2
    for j in range(1, 51):
        t = math.exp(c * j ** 2)
        s += (-1) ** (j - 1) * t
        if t <= eps * abs(s):
            break
    return 2 * s


def kstest2(x1, x2, alpha=0.05):
    """(reject, p, statistic): the shim's asymptotic two-sample Kolmogorov-Smirnov test."""
    x1 = np.asarray(x1, dtype=float).ravel()
    x2 = np.asarray(x2, dtype=float).ravel()
    x1, x2 = x1[~np.isnan(x1)], x2[~np.isnan(x2)]
    n1, n2 = len(x1), len(x2)
    if n1 < 1 or n2 < 1:
        raise ValueError('kstest2: both samples must be non-empty')
    allx = np.r_[x1, x2]
    order = np.argsort(allx, kind='stable')
    xs = allx[order]
    in1 = order < n1
    last = np.r_[np.diff(xs) != 0, True]
    d = np.cumsum(in1) / n1 - np.cumsum(~in1) / n2
    stat = float(np.max(np.abs(d[last])))
    ne = n1 * n2 / (n1 + n2)
    lam = (math.sqrt(ne) + 0.12 + 0.11 / math.sqrt(ne)) * stat
    p = min(max(_ks_survival(lam), 0.0), 1.0)
    return p <= alpha, p, stat
