"""The P and D that widen the loop without spending its margins (PSautotuneSearch).

Maximises the 0 dB crossover under hard limits on phase margin, the sensitivity peak and the closed-loop peak
(PM >= target, not == target: maximising bandwidth presses PM onto the target by itself). Whole gains are walked,
not scale factors. I is settled inside the scan: scaled with P to find where the cell crosses over, then put back
at the flown PI-corner fraction of that crossover, and the cell is judged on the I it will be given.

autotune_search scores the whole P x D grid at once; autotune_search_cells walks it cell by cell like the Octave
code and is kept as the reference the grid is tested against. The result carries P, I, D and F and nothing else
(Betaflight issue #5258 was a filter cutoff derived from chirp coherence; here there is nowhere to put one).
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from ..octave import oround
from ..octave import oround_array as _oround
from . import controller, loop

DEFAULTS = dict(pmTarget=60, msMax=2.0, peakMaxDb=6, magAtTrustDb=-6, wcpFracTrust=0.5, wcpMaxRatio=3,
                dDomRatio=2.0, pClamp=(0.25, 2.0), dClamp=(0.6, 1.25), iClamp=(0.25, 2.0), pidsumFrac=0.9,
                zeroRatio=None)


@dataclass
class SearchResult:
    ok: bool = False
    reason: str = 'no-candidate'
    gains: dict = None
    scale: dict = None
    notes: list = field(default_factory=list)
    pm: float = np.nan
    gm: float = np.nan
    ms: float = np.nan
    wcp: float = np.nan
    wcg: float = np.nan
    peakDb: float = np.nan
    peak: float = np.nan
    peak0: float = np.nan
    pm0: float = np.nan
    gm0: float = np.nan
    ms0: float = np.nan
    wcp0: float = np.nan
    wcg0: float = np.nan
    peakDb0: float = np.nan
    iD: int = None
    iP: int = None
    grid: dict = None
    opt: dict = None


def _interp_extrap(x, xp, fp):
    """interp1(xp, fp, x, 'linear', 'extrap') for ascending xp."""
    x = np.asarray(x, dtype=float)
    y = np.interp(x, xp, fp)
    lo, hi = x < xp[0], x > xp[-1]
    if lo.any():
        y = np.where(lo, fp[0] + (x - xp[0]) * (fp[1] - fp[0]) / (xp[1] - xp[0]), y)
    if hi.any():
        y = np.where(hi, fp[-2] + (x - xp[-2]) * (fp[-1] - fp[-2]) / (xp[-1] - xp[-2]), y)
    return y


def _interp_at(freq, v, x):
    """interp1(freq, v, x, 'linear') for x inside freq, NaN outside (elementwise over x)."""
    x = np.asarray(x, dtype=float)
    k = np.clip(np.searchsorted(freq, x, side='right') - 1, 0, len(freq) - 2)
    inside = (x >= freq[0]) & (x <= freq[-1])
    xa, xb = freq[k], freq[k + 1]
    ya, yb = np.take_along_axis(v, k[..., None], -1)[..., 0], np.take_along_axis(v, (k + 1)[..., None], -1)[..., 0]
    with np.errstate(invalid='ignore', divide='ignore'):
        y = (x - xa) / (xb - xa) * (yb - ya) + ya
    return np.where(inside, y, np.nan)


def eval_one(P, freq, A, D, F):
    """One cell, as Octave's evalOne."""
    T, L, S, _ = loop.predict_closed_loop(P, A, D, F)
    gm, pm, wcg, wcp = loop.margins_from_L(freq, L)
    mag = 20 * np.log10(np.abs(L) + 1e-12)
    c = dict(gm=gm, pm=pm, wcg=wcg, wcp=wcp, ms=float(np.max(np.abs(S))),
             peakDb=float(20 * np.log10(np.max(np.abs(T)) + 1e-12)),
             nCross=int(np.sum(np.diff(np.sign(mag)) != 0)), magTrustDb=float(mag[-1]), dRatio=0.0)
    if not np.isnan(wcp):
        aW = float(_interp_at(freq, np.abs(A), wcp))
        dW = float(_interp_at(freq, np.abs(D), wcp))
        c['dRatio'] = dW / max(aW, 1e-12)
    return c


def eval_grid(Pk, fk, A, D, F):
    """Many cells at once: A, D and F broadcast to (..., nf). The same quantities as eval_one, as arrays."""
    with np.errstate(invalid='ignore', divide='ignore', over='ignore'):
        L = Pk * (A + D)
        S = 1 / (1 + L)
        T = Pk * (A + F) * S
    shape = L.shape[:-1]
    mag = 20 * np.log10(np.abs(L) + 1e-12)
    ch = np.diff(np.sign(mag), axis=-1) != 0
    has = ch.any(-1)
    ci = np.argmax(ch, axis=-1)
    take = lambda v, k: np.take_along_axis(v, k[..., None], -1)[..., 0]  # noqa: E731
    m0, m1 = take(mag, ci), take(mag, ci + 1)
    f0, f1 = fk[ci], fk[ci + 1]
    wcp = np.where(has, loop.interp2(m0, m1, f0, f1, 0.0), np.nan)
    L0, L1 = take(L, ci), take(L, ci + 1)
    Lc = loop.interp2(f0, f1, L0, L1, wcp)
    pm = 180 + np.angle(Lc) * 180 / np.pi
    pm = np.where(pm > 180, pm - 360, pm)
    pm = np.where(has, pm, np.nan)
    im = L.imag
    cr = (np.diff(np.sign(im), axis=-1) != 0) & (L.real[..., :-1] < 0)
    cr &= np.isnan(wcp)[..., None] | (fk[:-1] > np.where(np.isnan(wcp), -np.inf, wcp)[..., None])
    hasg = cr.any(-1)
    gi = np.argmax(cr, axis=-1)
    wcg = loop.interp2(take(im, gi), take(im, gi + 1), fk[gi], fk[gi + 1], 0.0)
    gm = -loop.interp2(fk[gi], fk[gi + 1], take(mag, gi), take(mag, gi + 1), wcg)
    wcg, gm = np.where(hasg, wcg, np.nan), np.where(hasg, gm, np.nan)
    absA = np.broadcast_to(np.abs(A), L.shape)
    absD = np.broadcast_to(np.abs(D), L.shape)
    aW = _interp_at(fk, absA, wcp)
    dW = _interp_at(fk, absD, wcp)
    dRatio = np.where(np.isnan(wcp), 0.0, dW / np.maximum(aW, 1e-12))
    return dict(gm=gm, pm=pm, wcg=wcg, wcp=wcp, ms=np.max(np.abs(S), axis=-1),
                peakDb=20 * np.log10(np.max(np.abs(T), axis=-1) + 1e-12), nCross=ch.sum(-1).reshape(shape),
                magTrustDb=mag[..., -1], dRatio=dRatio)


def _zero_freq(b, P, I):
    """The PI corner: where |P Ap| = |I Ai|."""
    if P <= 0 or I <= 0:
        return np.nan
    d = np.abs(P * b['Ap']) - np.abs(I * b['Ai'])
    k = np.nonzero((d[:-1] < 0) & (d[1:] >= 0))[0]
    if not k.size:
        return np.nan
    k = k[0]
    return float(loop.interp2(d[k], d[k + 1], b['freq'][k], b['freq'][k + 1], 0.0))


def _i_from_zero(b, P, fz):
    ap = _interp_extrap(fz, b['freq'], np.abs(b['Ap']))
    ai = _interp_extrap(fz, b['freq'], np.abs(b['Ai']))
    return np.maximum(1, _oround(P * ap / np.maximum(ai, 1e-12)))


def _admissible(c, o, f_trust, wcp0):
    with np.errstate(invalid='ignore'):
        return (~np.isnan(c['pm']) & (c['pm'] >= o['pmTarget']) & (c['ms'] <= o['msMax'])
                & (c['peakDb'] <= o['peakMaxDb']) & (c['nCross'] == 1) & (c['magTrustDb'] <= o['magAtTrustDb'])
                & (c['wcp'] <= o['wcpFracTrust'] * f_trust) & (c['wcp'] <= o['wcpMaxRatio'] * wcp0)
                & (c['dRatio'] <= o['dDomRatio']))


def _neighbours(m):
    n = np.zeros(m.shape, dtype=int)
    n[1:, :] += m[:-1, :]
    n[:-1, :] += m[1:, :]
    n[:, 1:] += m[:, :-1]
    n[:, :-1] += m[:, 1:]
    return n


def _step_peak(id_, gains):
    if id_.G_plant is None:
        return np.nan
    A, D, F = controller.build_controller(gains, id_.fp, id_.FsPid, id_.freq)
    T, _, _, _ = loop.predict_closed_loop(id_.G_plant, A, D, F)
    _, s = loop.step_from_frd(id_.freq, T, min(id_.fTrust, 300))
    return float(np.max(s)) if s.size else np.nan


def _setup(id_, opt):
    o = dict(DEFAULTS)
    for k, v in (opt or {}).items():
        if k in o and v is not None:
            o[k] = v
    res = SearchResult(opt=o, notes=[])
    g = id_.gains
    P0, I0, D0, F0 = g['P'], g['I'], g['D'], g['F']
    res.gains = dict(axis=g.get('axis'), P=P0, I=I0, D=D0, F=F0)
    keep = (id_.freq > 0) & (id_.freq <= id_.fTrust)
    if keep.sum() < 16:
        res.notes.append('trust band too narrow to evaluate a loop in')
        return res, None
    fk, Pk = id_.freq[keep], id_.G_plant[keep]
    b = controller.basis(g, id_.fp, id_.FsPid, fk)
    base = eval_one(Pk, fk, P0 * b['Ap'] + I0 * b['Ai'], D0 * b['D1'], F0 * b['F1'])
    res.pm0, res.gm0, res.ms0 = base['pm'], base['gm'], base['ms']
    res.wcp0, res.wcg0, res.peakDb0 = base['wcp'], base['wcg'], base['peakDb']
    if np.isnan(base['wcp']):
        res.reason = 'no-crossover'
        res.notes.append('the flown loop never crosses 0 dB inside the trust band')
        return res, None
    d_hi = o['dClamp'][1]
    if D0 > 0 and g.get('dMax') is not None and g['dMax'] > D0:
        # the log records the floor of a D that moved; the model covers only the static value
        d_hi = min(d_hi, 1.0)
        res.notes.append('dynamic D was active, so D is held at or below the logged value')
    if D0 > 0 and id_.axisD is not None and len(id_.axisD) and np.isfinite(id_.pidsumLimit) \
            and id_.pidsumLimit > 0:
        peak_d = np.max(np.abs(id_.axisD))
        if peak_d > 0:
            budget = o['pidsumFrac'] * id_.pidsumLimit / peak_d
            if budget < d_hi:
                d_hi = max(o['dClamp'][0], budget)
                res.notes.append(f'D capped at {d_hi:.2f}x by the measured pidsum budget')
    lo, hi = max(1, oround(o['pClamp'][0] * P0)), oround(o['pClamp'][1] * P0)
    Pc = np.arange(lo, hi + 1) if hi >= lo else np.array([max(1, P0)])
    lo, hi = oround(o['dClamp'][0] * D0), oround(d_hi * D0)
    Dc = np.arange(lo, hi + 1) if hi >= lo else np.array([D0])
    i_lo = max(1, oround(o['iClamp'][0] * I0))
    i_hi = max(i_lo, oround(o['iClamp'][1] * I0))
    z = o['zeroRatio']
    if z is None:
        fz = _zero_freq(b, P0, I0)
        z = base['wcp'] / fz if np.isfinite(fz) and fz > 0 and np.isfinite(base['wcp']) else np.nan
    if not np.isfinite(z):
        res.notes.append('no PI corner in the flown tune, so I follows P')
    return res, dict(o=o, fk=fk, Pk=Pk, b=b, base=base, P0=P0, I0=I0, D0=D0, F0=F0, Pc=Pc.astype(float),
                     Dc=Dc.astype(float), i_lo=i_lo, i_hi=i_hi, z=z)


def _finish(res, id_, s, grid):
    o = s['o']
    ok = (grid['P'] >= 1) & _admissible(grid, o, id_.fTrust, s['base']['wcp'])
    grid['okMask'] = ok
    sel = ok & ((_neighbours(ok) >= 1) | (ok.size == 1))
    res.grid = grid
    if not sel.any():
        res.notes.append('nothing on the grid clears the targets')
        return res
    w = np.where(sel, grid['wcp'], -np.inf)
    best = w.max()
    tie = sel & (w >= best * 0.99)
    iD, iP = np.argwhere(tie)[0]  # row-major: smallest D, then smallest P
    res.iD, res.iP = int(iD), int(iP)
    res.gains = dict(res.gains, P=int(grid['P'][iD, iP]), I=int(grid['I'][iD, iP]), D=int(grid['D'][iD, iP]))
    flown = dict(id_.gains)
    res.peak0 = _step_peak(id_, flown)
    res.peak = _step_peak(id_, dict(res.gains, tpa=flown.get('tpa')))
    ratio = lambda new, old: new / old if old != 0 else 1  # noqa: E731
    res.scale = dict(P=ratio(res.gains['P'], s['P0']), I=ratio(res.gains['I'], s['I0']),
                     D=ratio(res.gains['D'], s['D0']), F=1)
    b = s['b']
    fin = eval_one(s['Pk'], s['fk'], res.gains['P'] * b['Ap'] + res.gains['I'] * b['Ai'],
                   res.gains['D'] * b['D1'], res.gains['F'] * b['F1'])
    res.pm, res.gm, res.ms = fin['pm'], fin['gm'], fin['ms']
    res.wcp, res.wcg, res.peakDb = fin['wcp'], fin['wcg'], fin['peakDb']
    res.ok = True
    same = (res.gains['P'], res.gains['I'], res.gains['D']) == (s['P0'], s['I0'], s['D0'])
    res.reason = 'already-tuned' if same else 'ok'
    return res


def _first_i(s, P):
    return _oround(P / s['P0'] * s['I0']) if s['P0'] > 0 else np.full_like(P, float(s['I0']))


def autotune_search(id_, opt=None):
    res, s = _setup(id_, opt)
    if s is None:
        return res
    b, Pk, fk = s['b'], s['Pk'], s['fk']
    Pc, Dc = s['Pc'], s['Dc']
    nD, nP, nf = len(Dc), len(Pc), len(fk)
    keys = ('pm', 'ms', 'wcp', 'gm', 'peakDb', 'magTrustDb', 'dRatio')
    grid = {k: np.full((nD, nP), np.nan) for k in keys}
    grid['nCross'] = np.zeros((nD, nP), dtype=int)
    grid['P'] = np.broadcast_to(Pc, (nD, nP)).copy()
    grid['D'] = np.broadcast_to(Dc[:, None], (nD, nP)).copy()
    grid['I'] = np.zeros((nD, nP))
    Fv = s['F0'] * b['F1']
    I1 = _first_i(s, Pc)
    # a block of D rows of at most a million cells x frequencies (~0.1 GB of temporaries), four blocks side by
    # side: numpy lets go of the GIL over arrays this size, and a cell does not depend on its neighbours (a log
    # flown at P ~270 and D ~260 scanned 73,000 cells x 1250 frequencies, twice, in 12 s on one thread)
    rows = max(1, int(1_000_000 // max(1, nP * nf)))

    def block(r0):
        r = slice(r0, min(nD, r0 + rows))
        Dv = Dc[r, None, None] * b['D1']
        A = Pc[None, :, None] * b['Ap'] + I1[None, :, None] * b['Ai']
        c = eval_grid(Pk, fk, A, Dv, Fv)
        I = np.broadcast_to(I1, c['wcp'].shape).astype(float)
        if np.isfinite(s['z']):
            fz = c['wcp'] / s['z']
            Ij = np.clip(_i_from_zero(b, Pc[None, :], np.where(np.isnan(fz), 1.0, fz)), s['i_lo'], s['i_hi'])
            move = ~np.isnan(c['wcp']) & (Ij != I)
            if move.any():
                I = np.where(move, Ij, I)
                A2 = Pc[None, :, None] * b['Ap'] + I[..., None] * b['Ai']
                c2 = eval_grid(Pk, fk, A2, Dv, Fv)
                for k in c:
                    c[k] = np.where(move, c2[k], c[k])
        return r, c, I

    starts = range(0, nD, rows)
    with ThreadPoolExecutor(min(4, len(starts))) as pool:
        for r, c, I in pool.map(block, starts):
            grid['I'][r] = I
            for k in keys:
                grid[k][r] = c[k]
            grid['nCross'][r] = c['nCross']
    return _finish(res, id_, s, grid)


def autotune_search_cells(id_, opt=None):
    """The same scan, cell by cell (the Octave loop): the reference for the grid."""
    res, s = _setup(id_, opt)
    if s is None:
        return res
    b, Pk, fk = s['b'], s['Pk'], s['fk']
    Pc, Dc = s['Pc'], s['Dc']
    nD, nP = len(Dc), len(Pc)
    keys = ('pm', 'ms', 'wcp', 'gm', 'peakDb', 'magTrustDb', 'dRatio')
    grid = {k: np.full((nD, nP), np.nan) for k in keys}
    grid['nCross'] = np.zeros((nD, nP), dtype=int)
    grid['P'], grid['I'], grid['D'] = (np.zeros((nD, nP)) for _ in range(3))
    Fv = s['F0'] * b['F1']
    for iD, Di in enumerate(Dc):
        Dv = Di * b['D1']
        for iP, Pi in enumerate(Pc):
            Ii = float(_first_i(s, np.array([Pi]))[0])
            c = eval_one(Pk, fk, Pi * b['Ap'] + Ii * b['Ai'], Dv, Fv)
            if np.isfinite(s['z']) and not np.isnan(c['wcp']):
                Ij = float(min(max(_i_from_zero(b, Pi, c['wcp'] / s['z']), s['i_lo']), s['i_hi']))
                if Ij != Ii:
                    Ii = Ij
                    c = eval_one(Pk, fk, Pi * b['Ap'] + Ii * b['Ai'], Dv, Fv)
            grid['P'][iD, iP], grid['I'][iD, iP], grid['D'][iD, iP] = Pi, Ii, Di
            for k in keys:
                grid[k][iD, iP] = c[k]
            grid['nCross'][iD, iP] = c['nCross']
    return _finish(res, id_, s, grid)
