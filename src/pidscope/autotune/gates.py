"""Whether a measurement is fit to tune from (PSautotuneGates, with the chirp-gate fix: a stopped sweep whose
header says where it got is judged by that band, not refused by the clock).

The numbers come from the pichim corpus (18 axes, 6 logs, 3 airframes) except where structural.
"""
import numpy as np

from ..io.params import ADRC
from ..octave import sprintf

DEFAULTS = dict(gyroVarMin=500,      # swept axes score 3523..6188, coupling reaches 137
                sweepFrac=0.95,      # structural: a short sweep has no top of band, bar a header reach
                satFracMax=0.01,     # structural: saturation makes the plant a fiction
                nSegMin=8,           # the corpus runs 70 on every axis
                cohMin=0.78,         # the corpus sits at 0.999 median
                fTrustMin=60,        # the corpus runs 106..164 Hz
                FsPidRange=(500, 16000))


def _num(v):
    return np.nan if v is None else float(v)


def autotune_gates(id_, opt=None):
    """(ok, msgs, info): ok False refuses the axis; msgs with ok True are warnings; info echoes the thresholds and
    what the log scored."""
    o = dict(DEFAULTS)
    for k, v in (opt or {}).items():
        if k in o and v is not None:
            o[k] = v
    info = dict(o, dClampHi=1.25, gyroVar=_num(id_.gyroVar), satFrac=_num(id_.satFrac), thrStd=_num(id_.thrStd),
                nSeg=_num(id_.nSeg), fTrust=_num(id_.fTrust), fReached=_num(id_.fReached), sweepStopped=False,
                cohMedian=np.nan)
    warn = []
    if not id_.ok:
        return False, [id_.msg], info
    if id_.G_plant is None:
        return False, ['The PID terms are not in this log, so the plant cannot be measured'], info
    g = id_.gains
    if g.get('adrc'):
        return False, [ADRC], info
    if not (g['P'] > 0 and g['I'] > 0):
        return False, ['P and I must both be non-zero for a gain to be scaled'], info
    lo, hi = o['FsPidRange']
    fs_pid = _num(id_.FsPid)
    if not (fs_pid >= lo and fs_pid <= hi):
        return False, [sprintf('Loop rate reads %g Hz, which is outside %g..%g', fs_pid, float(lo), float(hi))], info
    if not (info['gyroVar'] > o['gyroVarMin']):
        return False, [sprintf('This axis was not swept in the run that was picked (gyro variance %.0f, needs %.0f)',
                               info['gyroVar'], float(o['gyroVarMin']))], info
    dur, ct = _num(id_.durSec), _num(id_.chirpTime)
    if not np.isfinite(ct):  # Octave said "stopped after 23.2 s of NaN s": a log with no chirp in it
        return False, ['No chirp in this log: its header has no chirp length (chirp_time_seconds)'], info
    if not (dur >= o['sweepFrac'] * ct):
        if not np.isfinite(info['fReached']):
            return False, [sprintf('The sweep stopped after %.1f s of %.1f s, so the top of the band is missing',
                                   dur, ct)], info
        info['fTrust'] = min(info['fTrust'], info['fReached'])
        if not (info['fTrust'] >= o['fTrustMin']):
            return False, [sprintf('The sweep stopped after %.1f s of %.1f s, at %.0f Hz, so the band ends below the '
                                   '%.0f Hz needed', dur, ct, info['fReached'], float(o['fTrustMin']))], info
        warn.append(sprintf('The sweep stopped after %.1f s of %.1f s, at %.0f Hz; the band above it is not used',
                            dur, ct, info['fReached']))
        info['sweepStopped'] = True
    if not (info['satFrac'] < o['satFracMax']):
        return False, [sprintf('The PID sum saturated for %.1f%% of the run, so the loop was not linear and the '
                               'plant measured through it is not real', 100 * info['satFrac'])], info
    if not (info['nSeg'] >= o['nSegMin']):
        return False, [sprintf('Only %d segments to average, needs %d', info['nSeg'], float(o['nSegMin']))], info
    if not (info['fTrust'] >= o['fTrustMin']):
        return False, [sprintf('The trusted band ends at %.0f Hz, needs %.0f', info['fTrust'],
                               float(o['fTrustMin']))], info
    # judged on the worse of the two estimates; the top follows fTrust
    top = min(150, info['fTrust'])
    band = (id_.freq > 2) & (id_.freq <= top)
    if band.any():
        C = id_.C_track if id_.C_uw is None else np.minimum(id_.C_track, id_.C_uw)
        info['cohMedian'] = float(np.median(C[band]))
    if not (info['cohMedian'] >= o['cohMin']):
        return False, [sprintf('Plant coherence is %.2f over 2..%.0f Hz, needs %.2f', info['cohMedian'], float(top),
                               float(o['cohMin']))], info
    msgs = warn
    # dynamic D: the log records the floor of a D that moved; the model covers only the static value
    if g.get('dMax') is not None and g['dMax'] > g['D']:
        info['dClampHi'] = 1.0
        msgs.append(sprintf('Dynamic D was active (d_max %g above D %g), so D is held at or below what was flown',
                            float(g['dMax']), float(g['D'])))
    return True, msgs, info
