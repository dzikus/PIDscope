"""The Bode window's numbers (PSplotBode, PSrunChirpAnalysis): measured step metrics and a prediction for any gains."""
import numpy as np
import pytest

from pidscope.autotune import controller, loop
from pidscope.core import bode

from test_autotune_search import mkfix


def test_step_metrics():
    t = np.arange(0, 501, 1.0)
    s = 1 - np.exp(-t / 10) * np.cos(t / 8)
    over, settle = bode.step_metrics(t, s)
    assert over == pytest.approx(max(0, (s.max() - 1) * 100))
    k = np.nonzero((np.abs(s - 1) < 0.02) & (t > t[-1] * 0.1))[0][0]
    assert settle == t[k]
    assert bode.step_metrics(t, np.zeros_like(t)) == (0.0, None)


def test_prediction_for_the_flown_gains_reads_the_flown_margins():
    fx = mkfix(P=40, I=50, D=10)
    p = bode.predict(fx, dict(fx.gains))
    keep = (fx.freq > 0) & (fx.freq <= fx.fTrust)
    A, D, F = controller.build_controller(fx.gains, fx.fp, fx.FsPid, fx.freq[keep])
    _, L, _, _ = loop.predict_closed_loop(fx.G_plant[keep], A, D, F)
    gm, pm, wcg, wcp = loop.margins_from_L(fx.freq[keep], L)
    assert p['pm'] == pytest.approx(pm) and p['wcp'] == pytest.approx(wcp) and p['fTrust'] == 300
    # the peak sensitivity of the Autotune CUSTOM line: max |S| over the trusted band
    assert p['ms'] == pytest.approx(np.max(np.abs(1 / (1 + L)))) and p['ms'] >= 1


def test_measured_feedforward_scales_with_the_slider():
    fx = mkfix(P=40, I=50, D=10, F=100)
    fx.G_ff = np.full(len(fx.freq), 0.5 + 0j)
    a = bode.predict(fx, dict(fx.gains, F=100))
    b = bode.predict(fx, dict(fx.gains, F=50))
    assert np.allclose(a['F'], 0.5) and np.allclose(b['F'], 0.25)


def test_a_dynamic_dterm_lowpass_at_the_throttle_flown():
    # Betaflight 4.3+'s default D-term LPF 1 runs 75..150 Hz with the throttle (expo 5); the controller took its static
    # 75 Hz: a 4-inch flew its chirp at 0.28 throttle, 104 Hz, 9 deg less lag at 70 Hz on the D path
    from pidscope.core import filtersim

    f = np.linspace(1, 500, 200)
    fp = dict(dterm_lpf1_type=0, dterm_lpf1_hz=75, dterm_lpf1_dyn_min_hz=75, dterm_lpf1_dyn_max_hz=150,
              dterm_lpf1_dyn_expo=5)
    hz = float(filtersim.dyn_cutoff(0.28, 75, 150, 5))
    assert hz == pytest.approx(103.6, abs=0.1)
    want = controller._dterm_chain(dict(fp, dterm_lpf1_hz=hz, dterm_lpf1_dyn_min_hz=0), 8000, f)
    assert np.allclose(controller._dterm_chain(dict(fp, throttle=0.28), 8000, f), want)
    # no throttle known (Octave's way, the parity test): the static Hz
    static = controller._dterm_chain(dict(fp, dterm_lpf1_dyn_min_hz=0), 8000, f)
    assert np.allclose(controller._dterm_chain(fp, 8000, f), static)
