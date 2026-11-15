"""The Motor / Prop Noise window's numbers (PSplotMotorNoise)."""
import numpy as np
import pytest

from pidscope.core import motor_noise, spectrum


def table(n=8000, fs=2000.0, seed=5):
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    T = {}
    for m in range(4):
        # motor 3 carries a strong 300 Hz line, the others noise only
        T[f'motor_{m}_'] = 40 + rng.normal(0, 0.5, n) + (5 * np.sin(2 * np.pi * 300 * t) if m == 2 else 0)
    for a in range(3):
        T[f'gyroADC_{a}_'] = rng.normal(0, 1, n) + 0.5 * T['motor_2_'] * (a == 0)
    return T


def test_motor_noise():
    T = table()
    r = motor_noise.analyse(T, np.ones(8000, bool), 2000.0)
    assert r['nMotors'] == 4 and r['fMax'] == 1000
    assert r['noisiest'] == 2 and r['spread'] > 10
    m = T['motor_2_'] - T['motor_2_'].mean()
    f, s = spectrum.spec2d(m, 2.0, True)
    band = (f >= 100) & (f <= 600)
    assert r['rms_db'][2] == pytest.approx(10 * np.log10(np.mean(10 ** (s[band] / 10))))
    # the band table: 20-80, 80-200, 200-500, 500-fMax, upper edges open
    assert r['band_db'].shape == (4, 4) and np.argmax(r['band_db'][:, 2]) == 2
    # coherence of motor 3 with roll gyro is high at its line
    C, fc = r['coherence'][0]['Cxy'][2], r['coherence'][0]['f']
    assert C[np.argmin(np.abs(fc - 300))] > 0.9


def test_coherence_segments_like_the_window():
    # floor((N - nfft) / step) segments, one fewer than Welch would take when it divides evenly
    x = np.random.default_rng(1).standard_normal(1024 + 512 * 3)
    C, f = motor_noise.coherence(x, x, 2000.0, 1024)
    assert len(f) == 513 and f[1] == pytest.approx(2000 / 1024)
    assert np.allclose(C[1:-1], 1, atol=1e-9)
    C, f = motor_noise.coherence(x[:1500], x[:1500], 2000.0, 1024)
    assert not C.any()


def test_every_pair_is_coherence_of_the_pair():
    # analyse cuts each signal's segments once for all its pairs: the numbers coherence() gives pair by pair
    T = table(n=9000)
    sel = np.ones(9000, bool)
    sel[:700] = False
    r = motor_noise.analyse(T, sel, 2000.0)
    for a in range(3):
        g = T[f'gyroADC_{a}_'][sel]
        for m in range(4):
            x = T[f'motor_{m}_'][sel]
            C, f = motor_noise.coherence(x - x.mean(), g - g.mean(), 2000.0, 1024)
            assert np.allclose(r['coherence'][a]['Cxy'][m], C, rtol=1e-9, atol=1e-12), (a, m)
            assert np.array_equal(r['coherence'][a]['f'], f)
    for m in range(4):
        x = T[f'motor_{m}_'][sel]
        f, s = spectrum.spec2d(x - x.mean(), 2.0, True)
        assert np.array_equal(r['motor_spec'][m][1], s)


def test_too_short_for_a_spectrum():
    # under 4 samples PSSpec2d gives nothing and every level reads 0 dB
    T = table(n=3)
    r = motor_noise.analyse(T, np.ones(3, bool), 2000.0)
    assert not r['rms_db'].any() and not r['band_db'].any()


def test_silent_on_an_empty_range_a_dead_band_and_an_unreached_harmonic():
    # what the corpus smoke printed on x2, the numbers kept: a 0.1 s section (its default range, 2.0 to -0.9 s,
    # holds nothing: x.mean() of nothing), a motor with no power in a band (-inf dB), a 3rd harmonic above Nyquist
    # in every window (NaN: nanmean and nanstd over nothing)
    import warnings

    T = table()
    dead = table()
    dead['motor_1_'] = np.full(8000, 40.0)
    fs, n = 2000.0, 6000
    rng = np.random.default_rng(4)
    H = {f'gyroADC_{a}_': rng.standard_normal(n) for a in range(3)}
    for m in range(4):
        H[f'eRPM_{m}_'] = np.full(n, 2000.0)  # 476 Hz: 3 x 476 above 1000
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        r = motor_noise.analyse(T, np.zeros(8000, bool), 2000.0)
        d = motor_noise.analyse(dead, np.ones(8000, bool), 2000.0)
        h = motor_noise.harmonics(H, np.ones(n, bool), [], fs)
    assert not r['rms_db'].any()  # nothing to measure: 0 dB, as under 4 samples
    assert d['rms_db'][1] == -np.inf and np.isfinite(d['rms_db'][0])
    roll = h['axes'][0]
    assert np.isfinite(roll['avg'][:2]).all() and np.isnan(roll['avg'][2]) and np.isnan(roll['sd'][2])


def test_no_motors():
    with pytest.raises(ValueError):
        motor_noise.analyse({'gyroADC_0_': np.zeros(10)}, np.ones(10, bool), 2000.0)


def test_gyro_noise_at_each_motor_harmonic():
    # PSplotSpec2D's Motor Noise: 512-sample Hann windows of the gyro (PSD in dB, one-sided), each read at h x the
    # window's mean motor frequency (eRPM x 100 / pole pairs / 60) by linear interpolation between bins; the mean and
    # s.d. over the windows, after and before the filters
    from pidscope.octave import hann

    fs, n = 2000.0, 6000
    t = np.arange(n) / fs
    rng = np.random.default_rng(4)
    erpm = 1200 + 300 * np.sin(2 * np.pi * t / 3)  # 14 poles: 286 Hz +- 71
    hz = erpm * 100 / 7 / 60
    phase = 2 * np.pi * np.cumsum(hz) / fs
    T = {'gyroADC_0_': np.sin(phase) + 0.05 * rng.standard_normal(n),
         'gyroPrefilt_0_': 3 * np.sin(phase) + 0.05 * rng.standard_normal(n)}
    for k in (1, 2):
        T[f'gyroADC_{k}_'] = 0.05 * rng.standard_normal(n)
    for m in range(4):
        T[f'eRPM_{m}_'] = erpm
    si = [('motor_poles', '14'), ('rpm_filter_weights', '100,0,80'), ('rpm_filter_q', '500')]
    r = motor_noise.harmonics(T, np.ones(n, bool), si, fs)
    assert r['weights'] == '100,0,80' and r['q'] == '500'
    roll = r['axes'][0]
    # by hand, as the window does, for the first harmonic of roll
    win = min(512, n // 4)
    nw = n // win
    w = hann(win)
    half = win // 2 + 1
    df = fs / win
    seg = T['gyroADC_0_'][:nw * win].reshape(nw, win) * w
    P = np.abs(np.fft.fft(seg, axis=1)[:, :half]) ** 2 / (fs * win)
    P[:, 1:-1] *= 2
    P = 10 * np.log10(P)
    f1 = hz[:nw * win].reshape(nw, win).mean(axis=1)
    b = f1 / df
    lo = np.floor(b).astype(int)
    fr = b - lo
    v = P[np.arange(nw), lo] * (1 - fr) + P[np.arange(nw), lo + 1] * fr
    assert roll['avg'][0] == pytest.approx(v.mean()) and roll['sd'][0] == pytest.approx(v.std(ddof=1))
    assert roll['avg_pre'][0] > roll['avg'][0]  # three times the amplitude before the filters
    assert r['axes'][1]['avg_pre'] is None  # no prefiltered gyro on pitch
    assert motor_noise.harmonics({'gyroADC_0_': np.zeros(10)}, np.ones(10, bool), si, fs) is None  # no eRPM
