"""Step response by deconvolution (PSstepcalc), its stride (PSstepSubsample) and its numbers (PSstepMetrics)."""
import numpy as np
import pytest

from pidscope.core import step


def stick(n, lograte, seed=1, amp=300):
    """Stick-like setpoint: held values that change every 50-400 ms."""
    rng = np.random.default_rng(seed)
    out = np.zeros(n)
    i = 0
    while i < n:
        k = int(rng.integers(int(lograte * 50), int(lograte * 400)))
        out[i:i + k] = rng.uniform(-amp, amp)
        i += k
    return out


def first_order(x, tau_samples, delay):
    y = np.zeros_like(x)
    a = 1 / tau_samples
    for i in range(1, len(x)):
        y[i] = y[i - 1] + a * (x[max(i - delay, 0)] - y[i - 1])
    return y


def test_time_axis():
    _, t = step.step_response(np.zeros(100), np.zeros(100), 2.0)
    assert len(t) == 1001 and t[-1] == 500 and t[1] == 0.5
    _, t = step.step_response(np.zeros(100), np.zeros(100), 1.6)
    assert len(t) == 801 and abs(t[-1] - 500) < 1e-9


def test_identity_is_a_unit_step():
    lr = 2.0
    sp = stick(60000, lr)
    S, t = step.step_response(sp, sp.copy(), lr, subsample=5)
    assert S.shape[1] == 1 + 500 * lr and S.shape[0] > 10
    m = step.step_metrics(S, t)
    # the 1e-4 in |S|^2 + 1e-4 takes a few percent off where the setpoint has little power: under 1, flat
    assert 0.9 < m['settleMin'] <= m['settleMax'] < 1.0 and m['settleMax'] - m['settleMin'] < 0.02
    assert m['latency'] == 0


def test_lag_and_delay_show_as_latency():
    lr = 2.0
    sp = stick(60000, lr, seed=3)
    gy = first_order(sp, tau_samples=20, delay=10)  # 5 ms delay + 10 ms lag at 2 kHz
    S, t = step.step_response(sp, gy, lr, subsample=5)
    m = step.step_metrics(S, t)
    # half height of a 10 ms first-order lag behind a 5 ms delay: 5 + 10 ln 2 = 11.9 ms
    assert 10.5 < m['latency'] < 13.5, m['latency']
    assert m['peak'] < 1.1


def test_segments_outside_the_rate_band_are_skipped():
    lr = 2.0
    sp = stick(60000, lr, amp=30)  # under the 40 deg/s floor everywhere
    S, t = step.step_response(sp, sp.copy(), lr)
    assert S.shape == (0, 1001)
    S, _ = step.step_response(sp, sp.copy(), lr, min_rate=10)
    assert S.shape[0] > 0


def test_short_log_gives_nothing():
    S, t = step.step_response(np.ones(1000) * 100, np.ones(1000) * 100, 2.0)
    assert S.shape == (0, 1001) and len(t) == 1001


def test_y_correction_scales_by_two_minus_the_steady_state():
    lr = 2.0
    sp = stick(60000, lr, seed=5)
    S0, t = step.step_response(sp, 0.9 * sp, lr)
    S1, _ = step.step_response(sp, 0.9 * sp, lr, y_correction=True)
    w = (t > 200) & (t < 500)
    ss = S0[:, w].mean(axis=1)
    assert np.allclose(S1, S0 * (2 - ss)[:, None], rtol=1e-9)


def test_a_log_rate_of_zero():
    # Octave rounded a log written under 50 Hz to lograte 0, divided into Inf and got no segments; this must not
    # raise either
    assert step.step_subsample(1000, 0.0) == 3
    S, t = step.step_response(np.ones(1000) * 100, np.ones(1000) * 100, 0.0)
    assert S.shape[0] == 0


def test_a_log_rate_off_the_100_hz_steps_gives_a_window_as_long_as_its_time_axis():
    # 247 Hz: the 500 ms window is 123.5 samples; the time axis 0:1/0.247:500 has 124 points, the segments the same
    sp = stick(4000, 0.247, seed=5)
    S, t = step.step_response(sp, first_order(sp, tau_samples=2, delay=1), 0.247, subsample=2)
    assert S.shape[0] > 0 and S.shape[1] == len(t)


def test_subsample_stride():
    assert step.step_subsample(20 * 2000, 2.0) == 10
    assert step.step_subsample(20 * 2000 + 1, 2.0) == 7
    assert step.step_subsample(60 * 2000, 2.0) == 7
    assert step.step_subsample(61 * 2000, 2.0) == 3


def test_metrics():
    t = np.arange(0, 500.5, 0.5)
    s1 = np.clip(t / 20, 0, 1.2)
    s2 = np.clip(t / 10, 0, 1.0)
    m = step.step_metrics(np.vstack([s1, s2]), t)
    mean = (s1 + s2) / 2
    assert np.allclose(m['mean'], mean)
    assert np.allclose(m['sd'], np.std(np.vstack([s1, s2]), axis=0, ddof=1))
    assert m['peak'] == pytest.approx(1.1) and m['peakTime'] == t[np.argmax(mean[t < 150])]
    assert m['peakStd'] == pytest.approx(np.std([1.2, 1.0], ddof=1))
    assert m['latencyStd'] == pytest.approx(np.std([10.5, 5.5], ddof=1))
    assert m['settleMin'] == pytest.approx(1.1) and m['settleMax'] == pytest.approx(1.1)
    assert m['latency'] == 7.0  # 0.075 t > 0.5 first at 7.0 ms
    m = step.step_metrics(s1[None, :], t)
    assert np.isnan(m['latency']) and m['mean'] is None


def test_xcorr_latency():
    # finddelay(H, G) / lograte: gyro 10 samples behind the setpoint at 2 kHz is 5 ms
    lr = 2.0
    sp = stick(20000, lr, seed=4)
    gy = np.r_[np.zeros(10), sp[:-10]]
    assert step.xcorr_latency(sp, gy, lr) == 5.0
    assert step.xcorr_latency(gy, sp, lr) == -5.0


def test_xcorr_latency_needs_steps_to_measure():
    # a hover with a slow drift between setpoint and gyro: the largest correlation lay seconds away (9395 ms shown)
    lr = 2.0
    n = 40000
    rng = np.random.default_rng(6)
    sp = np.zeros(n)
    sp[3000:3400] = 30
    gy = rng.standard_normal(n)
    gy[30000:30400] += 60
    none = np.zeros((0, 1001))
    assert abs(step.xcorr_latency(sp, gy, lr)) > 1000
    assert np.isnan(step.steps_xcorr_latency(none, sp, gy, lr))
    assert np.isnan(step.steps_xcorr_latency(np.ones((1, 1001)), sp, gy, lr)), 'one step gives no half height either'
    # and with steps: a lag outside the step's 0..500 ms is no latency (a gyro ahead of its setpoint, 110 s behind it)
    assert np.isnan(step.steps_xcorr_latency(np.ones((5, 1001)), sp, gy, lr))
    sp = stick(20000, lr, seed=4)
    late = np.r_[np.zeros(10), sp[:-10]]
    assert step.steps_xcorr_latency(np.ones((5, 1001)), sp, late, lr) == 5.0
    assert np.isnan(step.steps_xcorr_latency(np.ones((5, 1001)), late, sp, lr))


def test_xcorr_latency_of_a_signal_with_nan():
    # a NaN anywhere makes the FFT correlation all NaN, whose argmax is the first lag: the same answer without
    # scipy's warning (a KISS log's step response)
    import warnings

    sp = stick(2000, 2.0, seed=4)
    gy = sp.copy()
    gy[100] = np.nan
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        assert step.xcorr_latency(sp, gy, 2.0) == (len(gy) - 1) / 2.0


def test_xcorr_latency_at_a_zero_log_rate():
    # finddelay(H, G) / 0: a lag of +-k samples is +-Inf ms, a lag of 0 is NaN, as Octave divides
    sp = stick(4000, 2.0, seed=4)
    gy = np.r_[np.zeros(10), sp[:-10]]
    assert step.xcorr_latency(sp, gy, 0.0) == np.inf
    assert np.isnan(step.xcorr_latency(sp, sp, 0.0))
    # a log written every 30 ms reads its own rate, 33 Hz (Octave rounded it to 0 kHz and printed Inf ms): the gyro
    # 2 samples behind the setpoint is 60 ms behind
    from pidscope.io.flight import ready
    n = 400
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': np.arange(n) * 30000.0}
    for a in range(3):
        T[f'setpoint_{a}_'] = np.sin(np.arange(n) / 3.0) * 100
        T[f'gyroADC_{a}_'] = np.r_[np.zeros(2), T[f'setpoint_{a}_'][:-2]]
    L = ready(T, [('Firmware revision', 'Betaflight 4.5.0 (x) F4')])
    assert L.lograte == pytest.approx(1 / 30)
    assert step.step_all(L)[0]['xcorrLatency'] == pytest.approx(60)


def test_xcorr_latency_replaces_the_half_height():
    t = np.arange(0, 500.5, 0.5)
    s = np.vstack([np.clip(t / 20, 0, 1), np.clip(t / 20, 0, 1)])
    assert step.step_metrics(s, t, xcorr_lag=4.25)['latency'] == 4.25
