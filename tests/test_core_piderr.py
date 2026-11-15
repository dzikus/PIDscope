"""The PID Error window's numbers (PSplotPIDerror) and the kstest2 shim it uses (src/compat/kstest2.m)."""
import numpy as np
import pytest

from pidscope.core import piderr


def table(n=5000, seed=1):
    rng = np.random.default_rng(seed)
    T = {}
    for a in range(3):
        T[f'setpoint_{a}_'] = rng.uniform(-300, 300, n)
        T[f'piderr_{a}_'] = rng.normal(0, 5 + a, n)
    return T


def test_hist_bins_by_octaves_arithmetic():
    # with 11+ equally spaced centres Octave bins by ceil((y - cutoff(1)) / d): 2.5000000000000004 + 999.5 rounds
    # to 1002 and lands in the bin of 2, not of 3 as an exact comparison would put it
    y = np.array([2.5000000000000004, 2.5, 2.4999999999999996, 3.0000000001])
    x, c = piderr.hist_centres(y, piderr.CENTRES)
    assert c[1002] == 3 and c[1003] == 1


def test_distribution():
    T = table()
    sel = np.ones(5000, bool)
    d = piderr.distribution(T, sel, 100)
    y, sd = d[0]['y'], d[0]['sd']
    assert y.max() == 1
    keep = np.ones(5000, bool)
    for a in range(3):
        keep &= (np.abs(T[f'setpoint_{a}_']) < 100) & (np.abs(T[f'piderr_{a}_']) < 100)
    assert sd == pytest.approx(np.std(T['piderr_0_'][keep], ddof=1))
    assert d[0]['n'] == keep.sum()


def test_hist_edges_go_down():
    # Octave's hist with centres: a value on the midpoint between two centres counts in the LOWER one (checked on
    # x2: hist([0.5 0.5 -0.5 2], -2:2) = 0 1 2 0 1)
    x, y = piderr.hist_centres(np.array([0.5, 0.5, -0.5, 2.0]), np.arange(-2, 3))
    assert list(y) == [0, 1, 2, 0, 1]


def test_error_vs_stick():
    T = table()
    m, se = piderr.error_vs_stick(T, np.ones(5000, bool))
    assert m.shape == (3, 10) and se.shape == (3, 10)
    sp = np.vstack([T[f'setpoint_{a}_'] for a in range(3)])
    er = np.vstack([T[f'piderr_{a}_'] for a in range(3)])
    lim = np.abs(sp).max() * 0.5
    keep = (np.abs(sp) < lim).all(0) & (np.abs(er) < lim).all(0)
    assert m[1, 4] == pytest.approx(np.mean(np.abs(er[1, keep])))
    assert se[1, 4] == pytest.approx(np.std(np.abs(er[1, keep]), ddof=1) / np.sqrt(keep.sum()))


def test_kstest2():
    rng = np.random.default_rng(3)
    a, b = rng.normal(0, 1, 400), rng.normal(0, 1, 500)
    h, p, d = piderr.kstest2(a, b)
    assert not h and 0.05 < p <= 1 and 0 < d < 0.1
    h, p, d = piderr.kstest2(a, b + 1)
    assert h and p < 1e-6
    # the statistic: largest gap of the two empirical CDFs, read at the last of tied values
    h, p, d = piderr.kstest2(np.array([1.0, 2, 3]), np.array([1.0, 2, 3]))
    assert d == 0 and p == 1
