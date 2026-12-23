"""The plant and the tracking response measured from a chirp run (PSidentifyChirp, with the chirp-gate fixes of
PIDscope branch worktree-chirp-gates: run picked by the widest band, band judged from 1.25x the sweep's start with
the plant carried down as an integrator below it, band clipped where a stopped sweep got to)."""
from dataclasses import dataclass

import numpy as np

from ..core import freqresp
from ..io import params
from . import rotfilt, trust, windows

AXES = ('Roll', 'Pitch', 'Yaw')


@dataclass
class ChirpId:
    ok: bool = False
    msg: str = ''
    freq: np.ndarray = None
    G_track: np.ndarray = None
    C_track: np.ndarray = None
    G_plant: np.ndarray = None
    G_uw: np.ndarray = None
    C_uw: np.ndarray = None
    G_ff: np.ndarray = None
    gains: dict = None
    fp: dict = None
    FsPid: float = None
    axisIdx: int = None
    axisName: str = ''
    i0: int = None  # 0-based, i1 inclusive
    i1: int = None
    nSamp: int = None
    durSec: float = float('nan')
    chirpTime: float = float('nan')
    gyroVar: float = float('nan')
    satFrac: float = float('nan')
    thrStd: float = float('nan')
    nSeg: int = 0
    fTrust: float = float('nan')
    axisD: np.ndarray = None
    pidsumLimit: float = float('nan')
    fStart: float = float('nan')
    fReached: float = float('nan')
    fTrustLo: float = float('nan')


def _copy(id_):
    return ChirpId(**id_.__dict__)


def identify_chirp(T, si, fs, sel, axis):
    """T: the flight's columns; si: header pairs; fs: log rate in Hz; sel: boolean mask of the samples to use;
    axis: 0 roll, 1 pitch, 2 yaw."""
    sx = f'_{axis}_'
    id_ = ChirpId(axisIdx=axis, axisName=AXES[axis])
    if 'debug_0_' not in T:
        id_.msg = 'No debug data in the log: chirp analysis needs debug_mode = CHIRP'
        return id_
    sel = np.asarray(sel, dtype=bool)
    sin_raw = np.asarray(T['debug_0_'], dtype=float)[sel]
    sinarg = sin_raw / 5000
    if sinarg.size == 0 or np.max(np.abs(sinarg)) < 0.1:
        id_.msg = 'No chirp data found in debug_0_ (sinarg ≈ 0). Set debug_mode = CHIRP in BF.'
        return id_
    if not windows.is_phase(sin_raw):
        id_.msg = 'No chirp in this log: its debug data are another debug mode\'s. Set debug_mode = CHIRP in BF.'
        return id_
    gyro = np.asarray(T['gyroADC' + sx], dtype=float)[sel]
    sp = np.asarray(T['setpoint' + sx], dtype=float)[sel]
    axis_sum = d_term = f_term = None
    if 'axisP' + sx in T and 'axisI' + sx in T:
        P = T['axisP' + sx][sel]
        I_ = T['axisI' + sx][sel]
        d_term = T['axisD' + sx][sel] if 'axisD' + sx in T else np.zeros(len(P))
        f_term = T['axisF' + sx][sel] if 'axisF' + sx in T else np.zeros(len(P))
        axis_sum = P + I_ + d_term + f_term
    thr = T['setpoint_3_'][sel] if 'setpoint_3_' in T else None

    w = windows.chirp_windows(sin_raw, gyro, axis_sum, thr, fs, si, axis)
    i0, i1, cand = windows.find_chirp_window(sin_raw, gyro)
    args = (sinarg, sp, gyro, axis_sum, d_term, f_term, fs)
    if not cand:
        wi = next((x for x in w if x['i0'] == i0), None)
        id_ = _measure(id_, i0, i1, wi, *args)
    else:
        # of two runs on one axis, the one that measured the wider band; within 10% the loudest stays
        best = None
        for c in cand:
            m = _measure(_copy(id_), w[c]['i0'], w[c]['i1'], w[c], *args)
            if best is None or m.fTrust > 1.1 * best.fTrust:
                best = m
        id_ = best
    if si:
        id_.fp = params.filter_params(si)
        # the throttle the chirp flew (the mixer's, setpoint[3] / 1000): where a dynamic D-term lowpass sat
        id_.fp['throttle'] = (float(np.median(thr[id_.i0:id_.i1 + 1])) / 1000
                              if thr is not None and id_.i1 >= id_.i0 else None)
        id_.FsPid = id_.fp['pid_rate_hz']
        if id_.FsPid <= 0:
            id_.FsPid = fs
        id_.gains = params.pid_gains(si, axis)
    id_.ok = True
    return id_


def _measure(id_, i0, i1, w, sinarg, sp, gyro, axis_sum, d_term, f_term, fs):
    id_.i0, id_.i1, id_.nSamp = i0, i1, i1 - i0 + 1
    if w is not None:
        for k in ('durSec', 'chirpTime', 'gyroVar', 'satFrac', 'thrStd', 'pidsumLimit', 'fStart', 'fReached'):
            setattr(id_, k, w[k])
    r = slice(i0, i1 + 1)
    s_w = sinarg[r]
    sp_f = rotfilt.rot_filt_filt(sp[r], s_w, fs)
    gy_f = rotfilt.rot_filt_filt(gyro[r], s_w, fs)
    id_.G_track, id_.C_track, id_.freq, id_.nSeg = freqresp.estimate(sp_f, gy_f, fs)
    if axis_sum is not None:
        as_f = rotfilt.rot_filt_filt(axis_sum[r], s_w, fs)
        id_.G_uw, id_.C_uw, _, _ = freqresp.estimate(sp_f, as_f, fs)
        with np.errstate(invalid='ignore', divide='ignore'):
            id_.G_plant = id_.G_track / (id_.G_uw + 1e-12)
        id_.axisD = d_term[r]
        fw = f_term[r]
        if np.any(fw != 0):
            ff_f = rotfilt.rot_filt_filt(fw, s_w, fs)
            id_.G_ff, _, _, _ = freqresp.estimate(sp_f, ff_f, fs)

    # under the sweep's start nothing was excited: from 1.25x the start the band is judged as measured; below,
    # a rate loop's plant is an integrator, carried down from the first bin above with its phase eased back to
    # -90 deg at 0 Hz
    f_lo = 1.25 * id_.fStart
    if id_.G_plant is not None and np.isfinite(f_lo):
        f = id_.freq
        above = np.nonzero(f >= f_lo)[0]
        lo = (f > 0) & (f < f_lo)
        if above.size and lo.any():
            j1 = above[0]
            G = id_.G_plant.copy()
            ph1 = np.angle(G[j1])
            ph = -np.pi / 2 + (ph1 + np.pi / 2) * f[lo] / f[j1]
            G[lo] = np.abs(G[j1]) * f[j1] / f[lo] * np.exp(1j * ph)
            id_.G_plant = G
        id_.fTrustLo = f_lo

    # the plant is the ratio of two estimates: trustworthy only where both are, and not above the sweep's reach
    C = id_.C_track if id_.C_uw is None else np.minimum(id_.C_track, id_.C_uw)
    id_.fTrust = trust.trust_band(id_.freq, C, f_lo=id_.fTrustLo)
    if np.isfinite(id_.fReached):
        id_.fTrust = min(id_.fTrust, id_.fReached)
    return id_
