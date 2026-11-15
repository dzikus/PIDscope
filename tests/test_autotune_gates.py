"""Whether a measurement is fit to tune from (PSautotuneGates), ported from PIDscope's
tests/test_PSautotuneGates.m. The gates judge the measurement; the scan's constraints judge the loop."""
import numpy as np

from pidscope.autotune import gates
from pidscope.chirp.identify import ChirpId


def mkid(P=46, I=66, D=32, F=0, dMax=0, ok=True, msg='', nSeg=70, fTrust=125, gyroVar=5e5, satFrac=0,
         durSec=20, chirpTime=20, thrStd=8, coh=0.99, FsPid=2000, fReached=np.nan):
    f = np.arange(0, 400.0001, 0.4)
    one = np.ones_like(f)
    return ChirpId(ok=ok, msg=msg, freq=f, G_track=one, C_track=coh * one, G_plant=one, G_uw=one, C_uw=coh * one,
                   gains=dict(axis=0, P=P, I=I, D=D, F=F, dMax=dMax), FsPid=FsPid, axisIdx=0, axisName='Roll',
                   i0=0, i1=39999, nSamp=40000, durSec=durSec, chirpTime=chirpTime, gyroVar=gyroVar,
                   satFrac=satFrac, thrStd=thrStd, nSeg=nSeg, fTrust=fTrust, axisD=np.ones(100), pidsumLimit=800,
                   fReached=fReached)


def text(msgs):
    return ' '.join(msgs).lower()


def test_a_good_log_passes():
    ok, msgs, _ = gates.autotune_gates(mkid())
    assert ok and msgs == []


def test_failed_identification_carries_its_reason():
    ok, msgs, _ = gates.autotune_gates(mkid(ok=False, msg='No chirp data found'))
    assert not ok and 'No chirp data found' in ' '.join(msgs)


def test_an_axis_that_was_not_swept():
    ok, msgs, _ = gates.autotune_gates(mkid(gyroVar=137))
    assert not ok and 'swept' in text(msgs)
    assert gates.autotune_gates(mkid(gyroVar=3523))[0]


def test_a_short_sweep():
    ok, msgs, _ = gates.autotune_gates(mkid(durSec=11, chirpTime=20))
    assert not ok and 'sweep' in text(msgs)
    assert gates.autotune_gates(mkid(durSec=19.5, chirpTime=20))[0]


def test_a_stopped_sweep_judged_by_its_reach():
    ok, msgs, info = gates.autotune_gates(mkid(durSec=18.8, chirpTime=20, fReached=419))
    assert ok and 'stopped' in text(msgs) and info['sweepStopped']
    assert not gates.autotune_gates(mkid())[2]['sweepStopped']
    ok2, msgs2, _ = gates.autotune_gates(mkid(durSec=11, chirpTime=20, fReached=16))
    assert not ok2 and 'stopped' in text(msgs2)


def test_a_log_without_a_chirp_length_has_no_chirp():
    # a log without chirp_time_seconds has no chirp; Octave said "The sweep stopped after 10.3 s of NaN s"
    ok, msgs, _ = gates.autotune_gates(mkid(durSec=10.3, chirpTime=np.nan))
    assert not ok and msgs == ['No chirp in this log: its header has no chirp length (chirp_time_seconds)']


def test_saturation():
    ok, msgs, _ = gates.autotune_gates(mkid(satFrac=0.02))
    assert not ok and 'satur' in text(msgs)


def test_too_few_segments():
    ok, msgs, _ = gates.autotune_gates(mkid(nSeg=3))
    assert not ok and 'average' in text(msgs)


def test_narrow_band():
    ok, msgs, _ = gates.autotune_gates(mkid(fTrust=30))
    assert not ok and 'band' in text(msgs)


def test_coherence():
    ok, msgs, _ = gates.autotune_gates(mkid(coh=0.5))
    assert not ok and 'coherence' in text(msgs)
    assert gates.autotune_gates(mkid(coh=0.9))[0]


def test_gains_that_cannot_be_scaled():
    okP, mP, _ = gates.autotune_gates(mkid(P=0))
    okI, mI, _ = gates.autotune_gates(mkid(I=0))
    assert not okP and not okI and 'gain' in text(mP + mI)


def test_dynamic_d_warns_and_clamps():
    ok, msgs, info = gates.autotune_gates(mkid(D=20, dMax=35))
    assert ok and 'dynamic' in text(msgs) and info['dClampHi'] == 1.0
    assert gates.autotune_gates(mkid(D=20, dMax=0))[2]['dClampHi'] > 1.0


def test_implausible_loop_rate():
    ok, msgs, _ = gates.autotune_gates(mkid(FsPid=60))
    assert not ok and 'loop rate' in text(msgs)


def test_thresholds_overridable():
    assert not gates.autotune_gates(mkid(fTrust=80), dict(fTrustMin=100))[0]
