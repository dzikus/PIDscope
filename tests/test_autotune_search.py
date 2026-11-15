"""The P x D scan (PSautotuneSearch), ported from PIDscope's tests/test_PSautotuneSearch.m. Every expected number
comes from phase algebra on the fixture plant, an integrator with delay P(f) = k exp(-j w tau) / (j w), for which
P-only control gives PM = 90 deg - w tau (180/pi): the target fixes the crossover, the crossover fixes P."""
import numpy as np
import pytest

from pidscope.autotune import controller, loop, search
from pidscope.chirp.identify import ChirpId

FS = 2000


def mkfix(k=180.13977, tau=0.002, P=40, I=0, D=0, F=0, dMax=0, fTrust=300, fp=None, mode=0, modeQ=3,
          axisD=1, notch=0):
    freq = np.arange(0, 600.0001, 0.2)
    w = 2 * np.pi * freq
    s = 1j * w
    with np.errstate(divide='ignore', invalid='ignore'):
        G = k * np.exp(-1j * w * tau) / (1j * w)
    G[0] = 1e9
    if mode > 0:
        wn = 2 * np.pi * mode
        G = G / (1 + s / (modeQ * wn) + (s / wn) ** 2)
    if notch > 0:
        wz = 2 * np.pi * notch
        G = G * (s ** 2 + wz ** 2) / (s ** 2 + s * wz / 3 + wz ** 2)
    return ChirpId(ok=True, freq=freq, C_track=np.ones_like(freq), G_plant=G,
                   gains=dict(axis=0, P=P, I=I, D=D, F=F, dMax=dMax), fp=fp, FsPid=FS, axisIdx=0,
                   axisName='Roll', i0=0, i1=39999, nSamp=40000, durSec=20, gyroVar=5e5, nSeg=70, fTrust=fTrust,
                   axisD=axisD * np.ones(1000), pidsumLimit=800)


def picorner(gains, fp, fs, freq):
    f = freq[freq > 0]
    gp, gi = dict(gains, I=0), dict(gains, P=0)
    d = np.abs(controller.build_controller(gp, fp, fs, f)[0]) - np.abs(controller.build_controller(gi, fp, fs, f)[0])
    k = np.nonzero((d[:-1] < 0) & (d[1:] >= 0))[0]
    if not k.size:
        return np.nan
    k = k[0]
    return f[k] + (0 - d[k]) * (f[k + 1] - f[k]) / (d[k + 1] - d[k])


def test_t1_target_hit_where_the_algebra_says():
    res = search.autotune_search(mkfix(), dict(pmTarget=50, msMax=3))
    assert res.ok, res.reason
    assert res.gains['P'] == 60
    assert abs(res.wcp - 55.096) < 0.3
    assert 50 < res.pm < 50.5


def test_t2_three_targets_three_answers():
    got = [search.autotune_search(mkfix(), dict(pmTarget=t, msMax=3)).gains['P'] for t in (50, 60, 72.5)]
    assert got == [60, 45, 26]


def test_t3_ms_binds_on_a_resonant_plant():
    res = search.autotune_search(mkfix(mode=110, modeQ=3), dict(pmTarget=50))
    assert res.ok, res.reason
    assert 1.9 < res.ms <= 2.0 + 1e-9
    assert res.pm > 60 and res.gains['P'] != 60


def test_t4_an_over_tuned_loop_comes_down():
    res = search.autotune_search(mkfix(P=80), dict(pmTarget=60))
    assert res.ok and res.scale['P'] < 1 and res.gains['P'] == 45


def test_t9_and_t10_d_buys_bandwidth_its_filter_takes_some_back():
    kk = 67.2743
    o = dict(pmTarget=60)
    rP = search.autotune_search(mkfix(k=kk, tau=0.006, P=40, D=0), o)
    r2 = search.autotune_search(mkfix(k=kk, tau=0.006, P=40, D=12), o)
    assert rP.ok and r2.ok
    assert abs(rP.wcp - 13.72) < 0.3
    assert r2.wcp > 1.5 * rP.wcp and r2.gains['D'] != 12
    fp = dict(dterm_lpf1_type=0, dterm_lpf1_hz=30, dterm_lpf2_type=0, dterm_lpf2_hz=0, dterm_notch_hz=0,
              dterm_notch_cut=0)
    rF = search.autotune_search(mkfix(k=kk, tau=0.006, P=40, D=12, fp=fp), o)
    assert r2.wcp > rF.wcp > rP.wcp


def test_t13_multi_crossing_cells_never_chosen():
    res = search.autotune_search(mkfix(notch=30), dict(pmTarget=50))
    assert (res.grid['nCross'] > 1).any()
    if res.ok:
        assert res.grid['nCross'][res.iD, res.iP] == 1
    assert not res.grid['okMask'][res.grid['nCross'] > 1].any()


def test_d_noise_budget():
    res = search.autotune_search(mkfix(k=67.2743, tau=0.006, P=40, D=15, axisD=700), dict(pmTarget=60))
    assert res.ok and res.gains['D'] <= 15
    assert 'pidsum' in ' '.join(res.notes).lower()


def test_i_follows_the_loop():
    fx = mkfix(P=80, I=120)
    res = search.autotune_search(fx, dict(pmTarget=60))
    assert res.ok and res.gains['I'] != 120
    before = res.wcp0 / picorner(fx.gains, fx.fp, fx.FsPid, fx.freq)
    after = res.wcp / picorner(dict(res.gains), fx.fp, fx.FsPid, fx.freq)
    assert abs(after - before) / before < 0.1


def test_opening_the_lower_clamp_only_adds_answers():
    wide = search.autotune_search(mkfix(), dict(pmTarget=50, msMax=3, pClamp=[0.2, 2.0]))
    tight = search.autotune_search(mkfix(), dict(pmTarget=50, msMax=3, pClamp=[0.5, 2.0]))
    assert wide.ok and tight.ok
    assert (wide.gains['P'], wide.gains['D']) == (tight.gains['P'], tight.gains['D'])
    rT = search.autotune_search(mkfix(P=120), dict(pmTarget=60, msMax=3, pClamp=[0.5, 2.0]))
    rW = search.autotune_search(mkfix(P=120), dict(pmTarget=60, msMax=3, pClamp=[0.25, 2.0]))
    assert not rT.ok and rW.ok and rW.gains['P'] == 45


def test_modelled_step_reported_not_tuned_to():
    res = search.autotune_search(mkfix(P=80, I=120), dict(pmTarget=60))
    assert res.ok and np.isfinite(res.peak) and np.isfinite(res.peak0)
    assert res.pm >= 60 - 1e-6


def test_the_cell_picked_is_the_cell_reported():
    res = search.autotune_search(mkfix(P=30, I=80), dict(pmTarget=50))
    assert res.ok
    assert res.grid['I'][res.iD, res.iP] == res.gains['I']
    assert abs(res.grid['pm'][res.iD, res.iP] - res.pm) < 1e-6


def test_reason_codes():
    r = search.autotune_search(mkfix(P=40), dict(pmTarget=60, pClamp=[1, 1]))
    assert r.reason in ('already-tuned', 'ok')
    r2 = search.autotune_search(mkfix(), dict(pmTarget=179))
    assert not r2.ok and r2.reason == 'no-candidate'


def test_a_nan_plant_has_no_margin_and_no_tune():
    # an unexcited axis gives a plant of 0/0: no crossover, no margin, no tune. (Octave reports such a margin as
    # NA or as 180 depending on how its complex NaNs narrow; no decision ever rests on it.)
    f = np.arange(1, 11, 1.0)
    L = np.full(10, np.nan + 1j * np.nan)
    gm, pm, wcg, wcp = loop.margins_from_L(f, L)
    assert np.isnan(wcp) and np.isnan(pm)
    c = search.eval_grid(np.ones(10), f, L[None, :], np.zeros(10), np.zeros(10))
    assert np.isnan(c['wcp'][0]) and np.isnan(c['pm'][0])
    fx = mkfix()
    fx.G_plant = np.full_like(fx.G_plant, np.nan)
    r = search.autotune_search(fx, dict(pmTarget=42))
    assert not r.ok and r.reason == 'no-crossover'


def test_margins_from_the_integer_gains():
    res = search.autotune_search(mkfix(), dict(pmTarget=50))
    fx = mkfix()
    keep = (fx.freq > 0) & (fx.freq <= fx.fTrust)
    A, D, F = controller.build_controller(dict(res.gains), fx.fp, fx.FsPid, fx.freq[keep])
    _, L, _, _ = loop.predict_closed_loop(fx.G_plant[keep], A, D, F)
    gm, pm, wcg, wcp = loop.margins_from_L(fx.freq[keep], L)
    assert abs(pm - res.pm) < 1e-9 and abs(wcp - res.wcp) < 1e-9


@pytest.mark.parametrize('fx, o', [
    (dict(), dict(pmTarget=50, msMax=3)),
    (dict(P=30, I=80), dict(pmTarget=50)),
    (dict(k=67.2743, tau=0.006, P=40, D=12, I=50), dict(pmTarget=42, pClamp=[0.25, 3.5], dClamp=[0.6, 3.5])),
    (dict(mode=110, I=40, D=10), dict(pmTarget=45)),
])
def test_the_whole_grid_matches_the_cell_by_cell_scan(fx, o):
    """The vectorised grid against a plain loop over cells, as the Octave code walks it."""
    res = search.autotune_search(mkfix(**fx), o)
    ref = search.autotune_search_cells(mkfix(**fx), o)
    for k in ('P', 'I', 'D', 'pm', 'ms', 'wcp', 'gm', 'peakDb', 'nCross', 'magTrustDb', 'dRatio', 'okMask'):
        a, b = res.grid[k], ref.grid[k]
        assert np.array_equal(np.isnan(a), np.isnan(b)) if a.dtype.kind == 'f' else True, k
        if a.dtype.kind == 'f':
            assert np.allclose(a[~np.isnan(a)], b[~np.isnan(b)], rtol=1e-12, atol=1e-12), k
        else:
            assert np.array_equal(a, b), k
    assert res.gains == ref.gains and res.reason == ref.reason
