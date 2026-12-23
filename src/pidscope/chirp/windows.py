"""The chirp runs in a log (PSchirpWindows) and the ones that swept an axis (PSfindChirpWindow).

sinarg (debug[0] / 5000) is a phase wrapping through [0, 2 pi], so it touches zero on every cycle; only a gap of
more than 50 samples separates two runs. Indices here are 0-based and i1 is inclusive.
"""
import numpy as np

from ..octave import str2double

MAX_GAP = 50
TURN = 5000 * 2 * np.pi  # the phase as logged runs 0..31416
RISING = 0.75  # of its steps: 0.999 and up in 24 chirp logs, 0.6 at most in 61 flights of other debug modes


def _hnum(si, key):
    for k, v in si or ():
        if k.strip() == key:
            return str2double(v)
    return float('nan')


def is_phase(sinarg_raw):
    """Whether debug[0] holds a chirp's phase: it only rises, turn after turn, and stays within one. Asked of the
    signal, not of debug_mode: development builds had CHIRP under other numbers."""
    s = np.asarray(sinarg_raw, dtype=float).ravel()
    s = s[s != 0]
    if s.size < 2 or np.percentile(s, 1) < 0 or np.percentile(s, 99) > 1.01 * TURN:
        return False
    d = np.diff(s)
    d = d[d > -TURN / 2]  # not the steps where a turn ends
    return bool(d.size and np.mean(d > 0) > RISING)


def chirp_windows(sinarg_raw, gyro, axis_sum=None, thr=None, fs=None, si=None, axis=None):
    """One dict per run: i0, i1, nSamp, durSec, chirpTime, complete, fStart, fReached, gyroVar, satFrac,
    pidsumLimit, thrStd. What cannot be worked out is NaN, and complete is then False."""
    s = np.asarray(sinarg_raw, dtype=float).ravel()
    gyro = np.asarray(gyro, dtype=float).ravel()
    act = np.nonzero(s != 0)[0]
    if act.size == 0:
        return []
    brk = np.nonzero(np.diff(act) > MAX_GAP)[0]
    starts = act[np.r_[0, brk + 1]]
    ends = act[np.r_[brk, act.size - 1]]
    nan = float('nan')
    chirp_time = pidsum_limit = f0 = f1 = nan
    if si:
        chirp_time = _hnum(si, 'chirp_time_seconds')
        f0 = _hnum(si, 'chirp_frequency_start_deci_hz') / 10
        f1 = _hnum(si, 'chirp_frequency_end_deci_hz') / 10
        # yaw runs on its own limit
        if axis == 2:
            pidsum_limit = _hnum(si, 'pidsum_limit_yaw')
        elif axis is not None:
            pidsum_limit = _hnum(si, 'pidsum_limit')
    have_fs = fs is not None and fs > 0
    can_sat = axis_sum is not None and len(axis_sum) > 0 and np.isfinite(pidsum_limit) and pidsum_limit > 0
    thr = None if thr is None or len(thr) == 0 else np.asarray(thr, dtype=float).ravel()
    out = []
    for i0, i1 in zip(starts, ends):
        n = int(i1 - i0 + 1)
        dur = n / fs if have_fs else nan
        w = dict(i0=int(i0), i1=int(i1), nSamp=n, durSec=dur, chirpTime=chirp_time,
                 complete=bool(dur >= 0.95 * chirp_time), fStart=nan, fReached=nan)
        # the firmware sweeps f0*(f1/f0)^(t/T): the clock says how far up a stopped run got
        if f0 > 0 and f1 > f0 and chirp_time > 0 and np.isfinite(dur):
            w['fStart'] = f0
            w['fReached'] = f0 * (f1 / f0) ** (min(dur, chirp_time) / chirp_time)
        g = gyro[i0:i1 + 1]
        w['gyroVar'] = float(np.var(g, ddof=1)) if n > 1 else 0.0
        w['satFrac'] = float(np.mean(np.abs(np.asarray(axis_sum)[i0:i1 + 1]) >= 0.98 * pidsum_limit)) \
            if can_sat else nan
        w['pidsumLimit'] = pidsum_limit
        if thr is not None:
            t = thr[i0:i1 + 1]
            w['thrStd'] = float(np.std(t, ddof=1)) if n > 1 else 0.0
        else:
            w['thrStd'] = nan
        out.append(w)
    return out


def find_chirp_window(sinarg_raw, gyro, var_thresh=500):
    """(i0, i1, cand): cand are the runs that swept this axis (gyro variance over var_thresh, 100+ samples) as
    indices into chirp_windows(sinarg_raw, gyro), loudest first; (i0, i1) is the loudest, else the first run,
    else the whole log."""
    w = chirp_windows(sinarg_raw, gyro)
    if not w:
        return 0, len(sinarg_raw) - 1, []
    v = np.array([x['gyroVar'] for x in w])
    n = np.array([x['nSamp'] for x in w])
    cand = np.nonzero((v > var_thresh) & (n >= 100))[0]
    # Octave's sort is stable: equal variances keep their order
    cand = [int(c) for c in cand[np.argsort(-v[cand], kind='stable')]]
    first = w[cand[0]] if cand else w[0]
    return first['i0'], first['i1'], cand
