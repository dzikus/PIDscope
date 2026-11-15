"""Does the tune being flown need changing? (PSautotuneVerdict)

Separate from the search, which answers what else is reachable: a healthy loop with a faster tune available needs no
change, and the faster tune is optional. Over 41 chirp axes (11 logs, 8 airframes) phase margin separates the 4
mistuned axes cleanly (23.2..29.0 against 37.7..86.5); Ms overlaps. Step overshoot and the closed-loop peak are
reported, never decide: both carry the modelled integrator, which iterm_relax gates off on roll and pitch through a
sweep.
"""
import numpy as np

from ..octave import sprintf
from . import controller, loop

DEFAULTS = dict(pmFloor=35, msMax=2.7)


def autotune_verdict(id_, opt=None):
    """(needs_work, msgs, info)."""
    o = dict(DEFAULTS)
    for k, v in (opt or {}).items():
        if k in o and v is not None:
            o[k] = v
    info = dict(o, pm=np.nan, ms=np.nan, peakDb=np.nan, overshoot=np.nan)
    if not id_.ok or id_.G_plant is None:
        return False, ['The plant was not measured, so this tune cannot be judged'], info
    keep = (id_.freq > 0) & (id_.freq <= id_.fTrust)
    if keep.sum() < 16:
        return False, ['The trusted band is too narrow to judge this tune'], info
    fk = id_.freq[keep]
    A, D, F = controller.build_controller(id_.gains, id_.fp, id_.FsPid, fk)
    Tc, L, S, _ = loop.predict_closed_loop(id_.G_plant[keep], A, D, F)
    info['pm'] = loop.margins_from_L(fk, L)[1]
    info['ms'] = float(np.max(np.abs(S)))
    info['peakDb'] = float(20 * np.log10(np.max(np.abs(Tc)) + 1e-12))
    A, D, F = controller.build_controller(id_.gains, id_.fp, id_.FsPid, id_.freq)
    Tf, _, _, _ = loop.predict_closed_loop(id_.G_plant, A, D, F)
    _, s = loop.step_from_frd(id_.freq, Tf, min(id_.fTrust, 300))
    if s.size:
        info['overshoot'] = float(np.max(s) - 1)
    msgs = []
    needs = False
    if not np.isnan(info['pm']) and info['pm'] < o['pmFloor']:
        needs = True
        msgs.append(sprintf('Phase margin is %.0f deg, below the %.0f deg this tool treats as the floor',
                            info['pm'], float(o['pmFloor'])))
    if info['ms'] > o['msMax']:
        needs = True
        msgs.append(sprintf('Disturbances are amplified %.1fx at worst, over %.1fx', info['ms'], float(o['msMax'])))
    return needs, msgs, info
