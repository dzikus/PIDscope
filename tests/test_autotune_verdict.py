"""Does the flown tune need changing (PSautotuneVerdict), ported from PIDscope's tests/test_PSautotuneVerdict.m."""
import numpy as np

from pidscope.autotune import verdict
from pidscope.chirp.identify import ChirpId


def mkid(tau=0.002, k=180.13977, P=46, I=66, D=0, F=0, dMax=0, fTrust=300):
    f = np.arange(0, 600.0001, 0.2)
    w = 2 * np.pi * f
    with np.errstate(divide='ignore', invalid='ignore'):
        G = k * np.exp(-1j * w * tau) / (1j * w)
    G[0] = 1e9
    return ChirpId(ok=True, freq=f, G_plant=G, C_track=np.ones_like(f), FsPid=2000,
                   gains=dict(axis=0, P=P, I=I, D=D, F=F, dMax=dMax), axisIdx=0, axisName='Roll', fTrust=fTrust,
                   durSec=20, chirpTime=20, gyroVar=5e3, satFrac=0, thrStd=8, nSeg=70, axisD=np.ones(10),
                   pidsumLimit=800)


def text(m):
    return ' '.join(m).lower()


def test_healthy_loop_says_nothing():
    needs, msgs, _ = verdict.autotune_verdict(mkid(P=26))
    assert not needs and msgs == []


def test_tight_loop_flagged_on_phase_margin():
    needs, msgs, _ = verdict.autotune_verdict(mkid(P=90))
    assert needs and 'phase margin' in text(msgs)


def test_floor_measured_and_settable():
    a, _, info = verdict.autotune_verdict(mkid(P=26))
    assert not a
    b, msgs, _ = verdict.autotune_verdict(mkid(P=26), dict(pmFloor=info['pm'] + 5))
    assert b and 'phase margin' in text(msgs)


def test_modelled_overshoot_decides_nothing():
    needs, msgs, info = verdict.autotune_verdict(mkid(P=20, I=160))
    assert info['pm'] > 38 and info['ms'] < 2.3 and info['overshoot'] > 0.25
    assert not needs


def test_no_plant_no_verdict():
    bad = mkid()
    bad.G_plant = None
    needs, msgs, _ = verdict.autotune_verdict(bad)
    assert not needs and msgs
