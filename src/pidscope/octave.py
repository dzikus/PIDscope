"""Small Octave behaviours the port keeps so its numbers and text match the Octave PIDscope."""
import math
import re

import numpy as np

_SPEC = re.compile(r'%(?:%|[-+ #0]*\d*(?:\.\d+)?[diouxXeEfgGcs])')


def oround(x):
    """Octave's round: halves away from zero (Python's round goes to even)."""
    return float(np.sign(x) * np.floor(np.abs(x) + 0.5))


def oround_array(x):
    x = np.asarray(x, dtype=float)
    return np.sign(x) * np.floor(np.abs(x) + 0.5)


def hann(m, periodic=False):
    """Octave's hanning (hann of the signal package calls it): 0.5 - 0.5 cos(2 pi (0:m-1) / N), N = m - 1, or m
    when periodic. scipy builds the window from linspace and differs in the last bits."""
    if m == 1:
        return np.ones(1)
    N = m if periodic else m - 1
    return 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(m) / N)


def colon(base, inc, limit):
    """base:inc:limit as Octave builds it: the count by a floor with 3 eps of tolerance (Range.cc), the elements
    base + k*inc, the last one never past limit."""
    if inc == 0 or (inc > 0 and base > limit) or (inc < 0 and base < limit):
        return np.zeros(0)
    q = (limit - base + inc) / inc
    n = int(np.floor(q + 3 * np.finfo(float).eps * abs(q)))
    r = base + np.arange(n) * inc
    if n and ((inc > 0 and r[-1] > limit) or (inc < 0 and r[-1] < limit)):
        r[-1] = limit
    return r


def nanmedian(x):
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    return float(np.median(x)) if x.size else float('nan')


def nan_down(fn, x, least=1, **kw):
    """fn (numpy's nanmean, nanstd, ...) down axis 0, NaN for a column of fewer than `least` values: the same
    numbers, without numpy's warning over those columns (an empty slice, degrees of freedom <= 0) nor over an -inf
    in one (-inf less -inf: NaN, as before)."""
    x = np.array(x, dtype=float, order='K')
    few = (~np.isnan(x)).sum(axis=0) < least
    x[:, few] = 0.0
    with np.errstate(invalid='ignore'):
        out = np.asarray(fn(x, axis=0, **kw), dtype=float)
    out[few] = np.nan
    return out


def strsplit(s, d):
    """Octave's strsplit: repeated delimiters count as one (CollapseDelimiters defaults to true)."""
    return re.split(re.escape(d) + '+', s)


def str2double(s):
    try:
        return float(s.strip())
    except (ValueError, AttributeError):
        return float('nan')


def sprintf(fmt, *args):
    """Octave's sprintf for the specs used here: a NaN or Inf prints as NaN / Inf / -Inf whatever the spec
    (Python prints nan, and %d refuses it)."""
    out, k, pos = [], 0, 0
    for m in _SPEC.finditer(fmt):
        out.append(fmt[pos:m.start()])
        spec = m.group(0)
        if spec == '%%':
            out.append('%')
        else:
            a = args[k]
            k += 1
            if isinstance(a, float) and not math.isfinite(a):
                out.append('NaN' if math.isnan(a) else ('Inf' if a > 0 else '-Inf'))
            elif spec[-1] in 'diouxXc' and isinstance(a, float):
                out.append(('%' + spec[1:-1] + 'g') % a if a != int(a) else (spec % int(a)))
            else:
                out.append(spec % a)
        pos = m.end()
    out.append(fmt[pos:])
    return ''.join(out)
