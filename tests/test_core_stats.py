"""The Flight Stats window's numbers (PSplotStats): stick and throttle histograms, mean and s.d. per signal group."""
import numpy as np
import pytest

from pidscope.core import stats


def table(n=3000, seed=2):
    rng = np.random.default_rng(seed)
    T = {}
    for a in range(3):
        T[f'rcCommand_{a}_'] = rng.uniform(-500, 500, n)
        for c in ('gyroADC', 'axisP', 'axisI', 'axisF', 'setpoint'):
            T[f'{c}_{a}_'] = rng.normal(0, 10 + a, n)
    for a in range(2):
        T[f'axisD_{a}_'] = rng.normal(0, 3, n)
    T['setpoint_3_'] = rng.uniform(0, 1000, n)
    for m in range(4):
        T[f'motor_{m}_'] = rng.uniform(20, 80, n)
        T[f'debug_{m}_'] = rng.normal(0, 1, n)
    return T


def test_stick_histograms():
    T = table()
    h = stats.stick_histograms(T, np.ones(3000, bool))
    # throttle is setpoint[3] / 10, binned on 0..100
    assert h[3]['y'][:30].sum() == pytest.approx(np.mean(T['setpoint_3_'] / 10 <= 29.5), abs=1e-9)


def test_histograms_of_an_empty_range():
    # a 0.1 s section's default range holds nothing: 0 / 0 per bin, NaN as before, without numpy's warning
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter('error')
        h = stats.stick_histograms(table(), np.zeros(3000, bool))
    assert all(np.isnan(x['y']).all() for x in h)


def test_mean_sd():
    T = table()
    g = stats.mean_sd(T, np.ones(3000, bool))
    assert g['|Gyro|']['mean'][1] == pytest.approx(np.mean(np.abs(T['gyroADC_1_'])))
    assert g['|Gyro|']['sd'][1] == pytest.approx(np.std(np.abs(T['gyroADC_1_']), ddof=1))
    # the setpoint group has the throttle in percent as its fourth bar, not made absolute
    assert len(g['% RPYT']['mean']) == 4 and g['% RPYT']['mean'][3] == pytest.approx(np.mean(T['setpoint_3_'] / 10))
    assert g['Motors']['mean'][0] == pytest.approx(np.mean(T['motor_0_']))
    T.pop('axisF_2_')
    assert stats.mean_sd(T, np.ones(3000, bool))['|Fterm|']['mean'][2] == 0  # a missing column reads 0
