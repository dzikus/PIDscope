"""The Bode window's numbers (PSplotBode, PSrunChirpAnalysis).

measured  the tracking response's step (from G_track to 300 Hz), its overshoot and 2 % settling time
predict   the closed loop for any gains around the measured plant: response, step, overshoot, settling, phase and
          gain margin inside the trusted band. With feedforward logged (G_ff) and a flown F above 0, F is the
          measured response scaled by the new F over the flown one, as the window does
"""
import numpy as np

from ..autotune import controller, loop
from ..chirp.trust import trust_band


def step_metrics(t, s):
    """(overshoot %, 2 % settling ms or None): settling is the first sample within 2 % past a tenth of the span."""
    t, s = np.asarray(t, dtype=float), np.asarray(s, dtype=float)
    if s.size == 0:
        return 0.0, None
    over = float(max(0.0, (s.max() - 1) * 100))
    k = np.nonzero((np.abs(s - 1) < 0.02) & (t > t[-1] * 0.1))[0]
    return over, (float(t[k[0]]) if k.size else None)


def measured(id_):
    t, s = loop.step_from_frd(id_.freq, id_.G_track, 300)
    over, settle = step_metrics(t, s)
    return dict(t=t, step=s, overshoot=over, settling=settle)


def _ftrust(id_):
    f = id_.fTrust
    return f if f is not None and np.isfinite(f) else trust_band(id_.freq, id_.C_track)


def predict(id_, gains):
    freq = id_.freq
    ft = _ftrust(id_)
    g = dict(gains)
    if g.get('axis') is None:
        g['axis'] = id_.gains.get('axis') if id_.gains else 0
    A, D, F = controller.build_controller(g, id_.fp, id_.FsPid, freq)
    f0 = id_.gains['F'] if id_.gains else 0
    if id_.G_ff is not None and f0 > 0:
        F = id_.G_ff * (g['F'] / f0)
    T, L, S, _ = loop.predict_closed_loop(id_.G_plant, A, D, F)
    t, s = loop.step_from_frd(freq, T, min(ft, 300))
    over, settle = step_metrics(t, s)
    m = (freq > 0) & (freq <= ft)
    gm, pm, wcg, wcp = loop.margins_from_L(freq[m], L[m])
    ms = float(np.max(np.abs(S[m]))) if m.any() else np.nan
    return dict(T=T, F=F, t=t, step=s, overshoot=over, settling=settle, pm=pm, wcp=wcp, gm=gm, wcg=wcg, ms=ms,
                fTrust=ft)
