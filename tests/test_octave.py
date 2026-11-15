"""Octave behaviours kept by the port (pidscope.octave)."""
import numpy as np

from pidscope import octave


def test_hann_is_octaves_formula():
    # hanning.m: 0.5 - 0.5 cos(2 pi (0:m-1) / N), N = m-1 symmetric, m periodic; scipy builds it from linspace and
    # differs in the last bits, which shows in the deepest PSD bins
    m = 600
    assert np.array_equal(octave.hann(m), 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(m) / (m - 1)))
    assert np.array_equal(octave.hann(m, periodic=True), 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(m) / m))
    assert np.array_equal(octave.hann(1), [1.0])


def test_colon():
    assert list(octave.colon(1, 0.5, 3)) == [1, 1.5, 2, 2.5, 3]
    assert len(octave.colon(0, 0.1, 1)) == 11  # 3 eps of tolerance keeps the end
    assert octave.colon(3, 1, 1).size == 0


def test_sprintf():
    assert octave.sprintf('%.1f s of %.1f s', 10.3, float('nan')) == '10.3 s of NaN s'
    assert octave.sprintf('%d of %d', 3.0, float('inf')) == '3 of Inf'
