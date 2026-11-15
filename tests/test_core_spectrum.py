"""Spectra as the Octave PIDscope computes them: PSSpec2d, PSthrSpec, PStimeFreqCalc, PSestimateRPM, PStpaDetect,
PSrc2deg, and the smoothing shims they use."""
import numpy as np
import pytest

from pidscope.core import smooth, spectrum


def test_spec2d_peak_and_scaling():
    F = 2.0  # kHz
    n = 2000
    t = np.arange(n) / 2000
    y = 3 * np.sin(2 * np.pi * 125 * t)
    f, a = spectrum.spec2d(y, F, psd=False)
    assert len(f) == n // 2 + 1 and f[1] == 1.0
    k = np.argmax(a)
    assert f[k] == 125
    # amplitude spectrum: |fft| / N of a Hann-tapered sine, 3 * 0.5 (Hann's mean) / 2 (one side)
    assert a[k] == pytest.approx(3 * 0.5 / 2, rel=1e-3)
    f, p = spectrum.spec2d(y, F, psd=True)
    assert np.argmax(p) == k


def test_spec2d_doubles_the_nyquist_bin_as_octave_does():
    # psdx(2:end-1) doubles over the whole FFT before it is cut to N/2+1 bins, so Nyquist is doubled too
    y = np.cos(np.pi * np.arange(16))  # all power at Nyquist
    _, p = spectrum.spec2d(y, 1.0, psd=True)
    w = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(16) / 15)
    Y = np.fft.fft(y * w)
    assert p[-1] == pytest.approx(10 * np.log10(2 * abs(Y[8]) ** 2 / (1000 * 16)))


def test_spec2d_too_short():
    assert spectrum.spec2d(np.ones(3), 2.0, True) == (None, None)


@pytest.mark.parametrize('n', [4, 5, 16, 1001, 4096, 5 * 17 * 59])
def test_spec2d_is_psspec2ds_full_transform(n):
    # PSSpec2d's lines on the whole FFT, kept to N/2+1 bins: what spec2d returns however it transforms
    y = np.random.default_rng(n).standard_normal(n) + 3
    Y = np.fft.fft(y * (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / (n - 1))))
    m = n // 2 + 1
    p = np.abs(Y) ** 2 / (2000 * n)
    p[1:-1] *= 2
    f, s = spectrum.spec2d(y, 2.0, True)
    assert np.array_equal(f, 2000 * np.arange(m) / n)
    assert np.allclose(s, 10 * np.log10(p[:m]), rtol=0, atol=1e-9)
    _, a = spectrum.spec2d(y, 2.0, False)
    assert np.allclose(a, np.abs(Y[:m]) / n, rtol=1e-12, atol=1e-15)


def ramp_log(F=2.0, dur=30, seed=0):
    """Throttle sweeping 0..100 % with a tone at 50 + 2 x throttle Hz."""
    n = int(dur * F * 1000)
    t = np.arange(n) / (F * 1000)
    thr = 100 * t / dur
    ph = 2 * np.pi * np.cumsum(50 + 2 * thr) / (F * 1000)
    y = 10 * np.sin(ph) + 0.1 * np.random.default_rng(seed).standard_normal(n)
    return thr, y


def test_thr_spec_follows_the_throttle():
    thr, y = ramp_log()
    freq, amp = spectrum.thr_spec(thr, y, 2.0, psd=False)
    assert amp.shape == (100, 300) and freq.shape == (100, 300)
    for i in (20, 50, 80):  # row i holds throttle (i-1 .. i+1]: tone near 50 + 2 i Hz
        f = freq[i - 1]
        assert abs(f[np.argmax(amp[i - 1])] - (50 + 2 * i)) <= 6
    # a throttle bin nobody flew stays zero
    thr2 = np.clip(thr, 0, 40)
    _, amp2 = spectrum.thr_spec(thr2, y, 2.0, psd=False)
    assert not amp2[60].any()


def test_thr_spec_at_a_log_rate_off_the_tenth_khz_steps():
    # the rate as written (LOG001: 2.006 kHz) gives a segment of 601.8 samples: it raised, and Freq x Throttle drew
    # nothing
    F = 2.006
    thr, y = ramp_log(F)
    freq, amp = spectrum.thr_spec(thr, y, F, psd=False)
    assert amp.shape == freq.shape == (100, 301)
    for i in (20, 50, 80):
        assert abs(freq[i - 1][np.argmax(amp[i - 1])] - (50 + 2 * i)) <= 6
    assert freq[49, 0] == 0 and freq[49, -1] == pytest.approx(F * 500 - F * 1000 / 602)  # the bin under Nyquist


def test_thr_spec_stride_follows_the_log_length():
    assert spectrum.thr_subsample(20 * 2000, 2.0) == 5
    assert spectrum.thr_subsample(21 * 2000, 2.0) == 3
    assert spectrum.thr_subsample(61 * 2000, 2.0) == 1


def test_time_freq_shape_and_times():
    _, y = ramp_log(dur=10)
    Tm, _, S = spectrum.time_freq(y, 2.0, smooth_factor=1, subsample=2)
    seg = 600
    starts = np.arange(1, len(y) - seg + 1, 300)
    assert np.allclose(Tm, starts / 2000)
    assert S.shape == (seg // 2 + 1, len(starts))


def test_time_freq_of_a_log_too_slow_for_its_segments():
    # ArduPilot's RATE at 10 Hz (log171.bin): 3 samples a 0.3 s segment, under spec2d's 4: frequencies None and the
    # Spectrogram tab failed on them; no column, as for a log too short
    rng = np.random.default_rng(0)
    Tm, f, S = spectrum.time_freq(rng.standard_normal(2383), 0.0099, 5, 2)
    assert f.size == 0 and S.size == 0


def test_time_windows_are_the_spectrogram_segments():
    # the overlay reads the motors over the samples each spectrogram column was computed from
    n, F = 20000, 2.0
    w = spectrum.time_windows(n, F, 2)
    Tm, _, S = spectrum.time_freq(np.random.default_rng(2).standard_normal(n), F, 1, 2)
    assert len(w) == len(Tm) == S.shape[1]
    assert w[0] == (0, 600) and w[1] == (300, 900)  # start 301 is under one segment: from the start
    assert w[2] == (601 - 1 - 300, 601 - 1 + 300)  # later ones centred on the start sample
    assert all(hi - lo == 600 for lo, hi in w)


def test_the_spectrogram_of_a_log_off_the_100_hz_steps():
    # an INAV log at 31 Hz: a 300 ms segment is 9.3 samples, and the columns took 9 from the start, 10 centred
    # (Octave's rounded rates always made it a multiple of 30 samples)
    F = 1000 / 32283
    w = spectrum.time_windows(5000, F, 2)
    assert len({hi - lo for lo, hi in w}) == 1
    Tm, f, S = spectrum.time_freq(np.random.default_rng(3).standard_normal(5000), F, 1, 2)
    assert S.shape == (len(f), len(Tm))


def test_motor_hz_from_erpm_or_the_rpm_filter_debug():
    n = 100
    T = {f'eRPM_{m}_': np.full(n, 600.0 + 100 * m) for m in range(4)}
    T.update({f'debug_{k}_': np.full(n, 50.0 + k) for k in range(8)})
    sel = np.ones(n, bool)
    si = [('motor_poles', '14')]
    hz = spectrum.motor_hz(T, sel, si, debug_mode=0, debug_idx={'RPM_FILTER': 46})
    assert hz.shape == (n, 4) and hz[0, 0] == pytest.approx(600 * 100 / 7 / 60)  # eRPM/100 per pole pair
    hz = spectrum.motor_hz(T, sel, [('motor_poles', '12')], 0, {'RPM_FILTER': 46})
    assert hz[0, 1] == pytest.approx(700 * 100 / 6 / 60)
    assert spectrum.motor_hz(T, sel, [], 0, {'RPM_FILTER': 46})[0, 0] == pytest.approx(600 * 100 / 7 / 60)
    dbg = spectrum.motor_hz(T, sel, si, debug_mode=46, debug_idx={'RPM_FILTER': 46})
    assert np.allclose(dbg[0], [50, 51, 52, 53])  # RPM_FILTER: debug 0..3 are the motors in Hz
    assert spectrum.motor_hz({'gyroADC_0_': np.zeros(n)}, sel, si, 0, {'RPM_FILTER': 46}) is None


def test_time_lines_average_each_motor_and_harmonic_per_window():
    n = 3000
    hz = np.column_stack([np.linspace(100, 200, n), np.full(n, 150.0)])
    hz[:300, 1] = 0  # motor 2 not spinning at first: no line there
    w = [(0, 600), (300, 900), (600, 1200), (900, 1500), (1200, 1800), (1500, 2100), (1800, 2400)]
    L = spectrum.time_lines(hz, w, fmax=400, harmonics=(1, 2, 3), span=1)
    assert L.shape == (7, 2, 3)
    assert L[0, 0, 0] == pytest.approx(hz[0:600, 0].mean())
    assert L[3, 1, 1] == pytest.approx(300)
    assert L[0, 1, 0] == pytest.approx(150)  # the zeros are left out of the mean
    assert np.isnan(L[0, 1, 2])  # 450 Hz lies above fmax: no line
    # Octave smooths the points a line has (5-point moving average), the gaps stay gaps
    hz3 = np.full((n, 1), 150.0) * np.linspace(1, 2, n)[:, None]
    hz3[600:1200] = 0
    sm = spectrum.time_lines(hz3, w, fmax=1000, harmonics=(1,), span=5)[:, 0, 0]
    raw = spectrum.time_lines(hz3, w, fmax=1000, harmonics=(1,), span=1)[:, 0, 0]
    assert np.isnan(raw[2]) and np.isnan(sm[2])
    ok = ~np.isnan(raw)
    assert np.allclose(sm[ok], smooth.smooth_moving(raw[ok], 5))


def test_estimate_rpm():
    f = np.arange(0, 1000, 2.0)
    amp = np.zeros((100, len(f)))
    for t in range(10, 90):
        f0 = 100 + 2 * t
        amp[t] = 1 + 10 * np.exp(-((f - f0) / 4) ** 2) + 6 * np.exp(-((f - 2 * f0) / 4) ** 2)
    fund, harm = spectrum.estimate_rpm(f, amp, 3)
    assert np.isnan(fund[5]) and abs(fund[50] - 200) <= 4
    assert np.allclose(harm[50], fund[50] * np.array([1, 2, 3]))


def test_no_motor_line_and_no_warning_where_the_signal_is_zero():
    # the spectrogram in dB of a stretch where the signal is 0 (a centred stick's setpoint) is -inf: its threshold
    # -inf + (-inf - -inf) * 0.3 warned (an INAV 2.0 log); no line there, as before
    import warnings

    f = np.arange(0, 1000, 2.0)
    amp = np.full((3, len(f)), -np.inf)
    amp[1] = -30 + 20 * np.exp(-((f - 200) / 4) ** 2)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        fund, _ = spectrum.estimate_rpm(f, amp, 3)
    assert np.isnan(fund[0]) and np.isnan(fund[2]) and abs(fund[1] - 200) <= 4


def test_tpa_detect():
    f = np.arange(0, 500, 2.0)
    amp = np.full((100, len(f)), -20.0)
    amp[60:, (f >= 30) & (f <= 80)] = -5.0
    flag, onset, ratio = spectrum.tpa_detect(amp, f, psd=True)
    assert flag and onset == 61 and ratio == pytest.approx(15 * 30 / 41)
    assert not spectrum.tpa_detect(np.full((100, len(f)), -20.0), f, True)[0]
    # one cell of no power (-inf dB) in a band: the mean over the cells with a value. Octave's -inf mean said
    # "+inf dB" (or nothing, from the low band), and a hint over the rest was lost with it
    amp[15, np.argmax(f >= 40)] = -np.inf
    assert spectrum.tpa_detect(amp, f, psd=True) == (True, 61, pytest.approx(15 * 30 / 41))


def test_tpa_hint_from_the_throttle_flown_only():
    # the rows never flown are thr_spec's zeros: counted in the band means, a flight at 26..70 % with the same noise
    # at every throttle got "TPA: +7 dB >26% thr", and with PSD every flight that never flew 10..30 % got a hint
    f = np.arange(0, 500, 2.0)
    flown = np.zeros(100, bool)
    flown[25:70] = True
    amp = np.zeros((100, len(f)))
    amp[25:70] = 0.3
    assert spectrum.tpa_detect(amp, f, False, flown) == (False, 0, pytest.approx(0))
    flown[:] = False
    flown[44:70] = True
    amp = np.zeros((100, len(f)))
    amp[44:70] = 25.0
    assert spectrum.tpa_detect(amp, f, True, flown) == (False, 0, 0)
    # the noise growing over 60 %, the flight at 15..80 %: the means over the rows flown, 11 of them quiet in the
    # high band and 20 loud
    flown[:] = False
    flown[14:80] = True
    amp = np.zeros((100, len(f)))
    amp[14:80] = -20.0
    amp[60:80, (f >= 30) & (f <= 80)] = -5.0
    assert spectrum.tpa_detect(amp, f, True, flown) == (True, 61, pytest.approx(-(11 * 20 + 20 * 5) / 31 + 20))


def test_a_silent_segment_leaves_the_throttle_row_its_level():
    # a segment of a constant 0 (the setpoint with the stick centred on a digital link) is -inf dB at every bin: the
    # row's dB mean went -inf with it, the smoothing spread that 7 rows each way and the <100 Hz readout said
    # mean=-inf
    rng = np.random.default_rng(3)
    X = np.full(6000, 50.0)
    Y = rng.standard_normal(6000)
    _, noisy = spectrum.thr_spec(X, Y, 1.0, True)
    Y[3000:3600] = 0.0
    _, amp = spectrum.thr_spec(X, Y, 1.0, True)
    assert np.isfinite(amp).all()
    assert abs(amp[49].mean() - noisy[49].mean()) < 1  # the level of the segments with a signal
    m = spectrum.filter2(spectrum.fspecial_gaussian((15, 3), 4), amp) - 40
    assert np.isfinite(spectrum.band_stats(m, 20, 60)).all()
    # every segment of the row silent: the floor, as a row never flown, not -inf
    _, amp = spectrum.thr_spec(X, np.zeros(6000), 1.0, True)
    assert (amp == 0).all()


def test_no_tpa_and_no_warning_for_a_flight_never_over_half_throttle():
    # amplitude maps leave the throttle bins nothing was flown at as 0: 20 log10(0 / e) warned on every redraw of a
    # gentle flight (INAV logs)
    import warnings

    f = np.arange(0, 500, 2.0)
    amp = np.zeros((100, len(f)))
    amp[:45] = 0.3
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        assert spectrum.tpa_detect(amp, f, psd=False) == (False, 0, 0)


def test_rc2deg():
    # Betaflight rates 1.0 / expo 0 / super 0.7 at full stick: 200 x 1 / (1 - 0.7)
    assert spectrum.rc2deg(np.array([500.0]), 100, 0, 70, 200)[0] == pytest.approx(666.666667)
    assert spectrum.rc2deg(np.array([0.0]), 100, 50, 70, 200)[0] == 0


def test_sgolayfilt_carries_infinities_like_octave():
    # a PSD in dB has -Inf where a bin is exactly zero; Octave's sgolayfilt filters through it, scipy refuses
    y = np.array([1.0, -np.inf, 3, 4, 5, 6, 7, 8, 9, 10, 11])
    s = smooth.smooth_lowess(y, 3)
    assert np.isinf(s[0:3]).all() and np.isfinite(s[3:]).all()  # the edge fit and the windows that hold it
    assert s[7] == pytest.approx(8) and s[10] == pytest.approx(11)  # a line is kept, edges included


def test_sgolay_set_built_once_per_shape(monkeypatch):
    # the spectrogram smooths each of its 2400 windows with the same filter: building the set for each (three
    # pseudo-inverses) was 0.7 s of its 1.6
    calls = []
    real = np.linalg.pinv
    monkeypatch.setattr(np.linalg, 'pinv', lambda a: calls.append(1) or real(a))
    smooth.sgolay.cache_clear()
    y = np.arange(40.0) ** 1.5
    first = smooth.smooth_lowess(y, 9)
    n = len(calls)
    assert n and np.array_equal(smooth.smooth_lowess(y, 9), first) and len(calls) == n
    with pytest.raises(ValueError):  # shared between callers: nobody may change it
        smooth.sgolay(1, 9)[0, 0] = 1


def test_throttle_mean_sums_in_order():
    # Octave's nanmean adds the samples one after another; a pairwise sum can land a segment's mean a bit off an
    # integer and move it into the next throttle bin
    x = np.array([0.1] * 10 + [0.3] * 7)
    assert spectrum.octave_nanmean(x) == np.cumsum(x)[-1] / 17


def test_thr_spec_at_a_zero_log_rate():
    f, a = spectrum.thr_spec(np.ones(100), np.ones(100), 0.0, True)
    assert f.shape == (100, 0) and a.shape == (100, 0)


def test_spectrum_of_any_signal_as_the_spectral_analyzer_draws_it():
    from pidscope.io.flight import ready

    n, F = 6000, 2.0
    t = np.arange(n) / 2000
    rng = np.random.default_rng(3)
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': np.arange(n) * 500.0 + 1e6}
    for a in range(3):
        for c in ('gyroADC', 'setpoint', 'axisP', 'axisI', 'axisD', 'axisF'):
            T[f'{c}_{a}_'] = np.sin(2 * np.pi * (60 + 20 * a) * t) + 0.1 * rng.standard_normal(n)
    T['setpoint_3_'] = np.full(n, 400.0)
    for m in range(4):
        T[f'motor_{m}_'] = 1000 + 50 * np.sin(2 * np.pi * 150 * t + m)
    L = ready(T, [('Firmware revision', 'Betaflight 2026.6.2 (x) STM32F7X2'), ('rollPID', '23,29,24')],
              name='btfl_001.01.csv')
    trim = (1.0, 3.5)
    sel = (L.tta > 1e6) & (L.tta < 3.5e6)
    # smoothing k: lowess over log10(n) * k^3 bins (PSplotSpec2D)
    for k in (1, 3, 5):
        out = spectrum.spec_signal(L, trim, 'gyroADC', smoothing=k, psd=True)
        f, raw = spectrum.spec2d(L.T['gyroADC_1_'][sel], F, True)
        assert np.allclose(out[1]['f'], f)
        assert np.allclose(out[1]['amp'], smooth.smooth_lowess(raw, np.log10(len(raw)) * k ** 3), equal_nan=True)
    # amplitude instead of PSD
    amp = spectrum.spec_signal(L, trim, 'axisP', smoothing=1, psd=False)
    assert np.allclose(amp[0]['amp'], smooth.smooth_lowess(spectrum.spec2d(L.T['axisP_0_'][sel], F, False)[1],
                                                           np.log10(len(amp[0]['amp']))))
    # no D-term on yaw; the motors are their average, the same in every axis' panel
    d = spectrum.spec_signal(L, trim, 'axisD', 3, True)
    assert d[2] is None and d[0] is not None
    mot = spectrum.spec_signal(L, trim, 'motorAvg', 3, True)
    avg = np.mean([L.T[f'motor_{m}_'][sel] for m in range(4)], axis=0)
    want = smooth.smooth_lowess(spectrum.spec2d(avg, F, True)[1], np.log10(len(mot[0]['amp'])) * 27)
    assert all(np.allclose(mot[a]['amp'], want) for a in range(3))
    # a signal the log does not have: nothing
    assert spectrum.spec_signal(L, trim, 'gyroPrefilt', 3, True) == [None, None, None]
    # smoothing 3 is the window's default, spec_all's
    sa = {(s['signal'], s['axis']): s for s in spectrum.spec_all(L, trim, max_points=10 ** 9)}
    g = spectrum.spec_signal(L, trim, 'gyroADC', 3, True)
    assert np.allclose(g[2]['amp'], sa[('gyroADC', 'Yaw')]['amp'])


def test_fspecial_and_filter2_as_octave_computes_them():
    # tests/fixtures/filter2_octave.mat: PIDscope's fspecial shim and Octave's filter2 on a 9 x 13 matrix, kernels
    # [5k k] with sigma 4 for k = 1..3 (the Freq x Throttle smoothing; 10 x 2 and 15 x 3 test the even alignment)
    import os

    from scipy.io import loadmat

    ref = loadmat(os.path.join(os.path.dirname(__file__), 'fixtures', 'filter2_octave.mat'))
    for k in (1, 2, 3):
        h = spectrum.fspecial_gaussian((5 * k, k), 4)
        assert np.allclose(h, ref[f'h{k}'], rtol=1e-12, atol=1e-15)
        assert np.allclose(spectrum.filter2(h, ref['A']), ref[f'f{k}'], rtol=1e-12, atol=1e-14)


def _throttle_flight(n=40000):
    from pidscope.io.flight import ready

    t = np.arange(n) / 2000
    rng = np.random.default_rng(5)
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': np.arange(n) * 500.0 + 1e6}
    thr = 300 + 400 * (0.5 + 0.5 * np.sin(2 * np.pi * t / 7))  # setpoint_3_ is throttle x 10
    for a in range(3):
        for c in ('gyroADC', 'setpoint', 'axisP', 'axisI', 'axisD', 'axisF'):
            T[f'{c}_{a}_'] = np.sin(2 * np.pi * (thr / 4) * t) + 0.2 * rng.standard_normal(n)
    T['setpoint_3_'] = thr
    return ready(T, [('Firmware revision', 'Betaflight 2026.6.2 (x) STM32F7X2'), ('rollPID', '23,29,24')],
                 name='btfl_001.01.csv')


def test_the_freq_x_throttle_column_as_the_window_draws_it():
    L = _throttle_flight()
    trim = (1.0, 19.0)
    sel = (L.tta > 1e6) & (L.tta < 19e6)
    for k, psd, base in ((3, True, -40.0), (1, False, 0.0), (2, True, -40.0)):
        col = spectrum.throttle_map(L, trim, 'gyroADC', smoothing=k, psd=psd)
        f, amp = spectrum.thr_spec(L.T['setpoint_3_'][sel] / 10, L.T['gyroADC_1_'][sel], L.lograte, psd)
        want = spectrum.filter2(spectrum.fspecial_gaussian((5 * k, k), 4), amp) + base
        # Octave's smoothing where the rows around were all flown, away from the frequency edges
        flown = f.any(axis=1)
        r = 5 * k // 2
        inner = np.array([flown[max(i - r, 0):i + r + 1].all() and r <= i < 100 - r for i in range(100)])
        assert inner.sum() > 20
        assert np.allclose(col[1]['map'][inner, k:-k], want[inner, k:-k])
        assert np.allclose(col[1]['f'], f[np.argmax(f.any(axis=1))])  # the frequencies of a flown row
    assert spectrum.throttle_map(L, trim, 'axisD', 3, True)[2] is None
    # the <100 Hz numbers: mean and peak over the bins of 20..60 Hz (3.33 Hz each), every throttle row
    ax = spectrum.throttle_map(L, trim, 'gyroADC', 3, True)[0]
    m = ax['map']
    mean, peak = spectrum.band_stats(m, 20, 60)
    band = m[:, round(20 / 3.33):round(60 / 3.33)]
    assert mean == pytest.approx(np.nanmean(band)) and peak == pytest.approx(np.max(band))
    # over the rows flown, as the window now takes them: the flight at 30..70 %; every row counted some 60 never
    # reached at the map's floor, -40 dB, above this quiet gyro's -48: the peak read was the floor's, not the flight's
    flown = ax['flown']
    assert 35 < flown.sum() < 50
    mean_f, peak_f = spectrum.band_stats(m, 20, 60, flown)
    assert mean_f == pytest.approx(np.nanmean(band[flown])) and peak_f == pytest.approx(np.max(band[flown]))
    assert peak == pytest.approx(-40, abs=0.5) and peak_f < -41 and mean_f < mean - 1


def test_the_map_smoothed_over_the_throttle_flown_only():
    # the smoothing took the rows never reached as zeros: a flight at 40..50 % with the same 80 Hz tone at every
    # throttle came out half as bright at the edges of its band as in its middle (medium smoothing)
    from pidscope.io.flight import ready

    n = 40000
    t = np.arange(n) / 2000
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': np.arange(n) * 500.0 + 1e6,
         'setpoint_3_': 400 + 100 * (0.5 + 0.5 * np.sin(2 * np.pi * t / 7))}
    for a in range(3):
        T[f'gyroADC_{a}_'], T[f'setpoint_{a}_'] = np.sin(2 * np.pi * 80 * t), np.zeros(n)
    L = ready(T, [('Firmware revision', 'Betaflight 2026.6.2 (x) STM32F7X2'), ('rollPID', '23,29,24')],
              name='btfl_001.01.csv')
    for psd in (False, True):
        ax = spectrum.throttle_map(L, (1.0, 19.0), 'gyroADC', smoothing=3, psd=psd)[0]
        tone = ax['map'][ax['flown'], np.argmin(abs(ax['f'] - 80))]
        assert 8 < len(tone) < 16
        assert np.ptp(tone) < 0.05 * abs(tone.max()) if not psd else np.ptp(tone) < 0.5  # dB
    # the rows far from any flown keep the floor
    assert (ax['map'][:20] == -40).all() and (ax['map'][70:] == -40).all()


def test_the_throttle_flown_does_not_depend_on_the_signal():
    # a signal of zeros (a D-term the log carries but never used) had no flown row at all, judged by its amplitude
    L = _throttle_flight()
    L.T['axisP_0_'] = np.zeros(len(L.tta))
    trim = (1.0, 19.0)
    zero = spectrum.throttle_map(L, trim, 'axisP', 3, False)[0]
    gyro = spectrum.throttle_map(L, trim, 'gyroADC', 3, False)[0]
    assert not zero['raw'].any() and zero['flown'].any()
    assert (zero['flown'] == gyro['flown']).all()


def test_motor_lines_by_throttle():
    # PSplotRPMOverlay's throttle mode: per 1..100 % bin the mean of h x f over the samples within 1 % of it, in
    # (0, fmax); then a 5-point moving average over the bins that have a line
    thr = np.repeat(np.arange(10, 31, dtype=float), 50)  # 10..30 %
    hz = np.column_stack([thr * 10, np.where(thr > 20, thr * 12, 0)])  # motor 2 stopped below 21 %
    L = spectrum.throttle_lines(hz, thr, fmax=500, harmonics=(1, 2), span=1)
    assert L.shape == (100, 2, 2)
    b = 15  # bin 15: samples 14..16 %
    near = np.abs(thr - b) <= 1
    assert L[b - 1, 0, 0] == pytest.approx(np.mean(hz[near, 0]))
    assert L[b - 1, 0, 1] == pytest.approx(np.mean(2 * hz[near, 0]))
    assert np.isnan(L[b - 1, 1, 0])  # nothing turning there
    assert np.isnan(L[60, 0, 0])  # no throttle flown there
    assert np.isnan(L[29, 1, 1])  # 2 x 360 Hz lies above fmax
    sm = spectrum.throttle_lines(hz, thr, fmax=500, harmonics=(1,), span=5)[:, 0, 0]
    raw = spectrum.throttle_lines(hz, thr, fmax=500, harmonics=(1,), span=1)[:, 0, 0]
    ok = ~np.isnan(raw)
    assert np.allclose(sm[ok], smooth.smooth_moving(raw[ok], 5))


def test_estimated_motor_lines_are_smoothed_as_the_window_does():
    # PSplotSpec: per harmonic a 7-point window, the mean of its finite positive values, NaN under two of them
    col = np.array([np.nan, 100, 102, np.nan, 0, 104, np.nan, np.nan, np.nan, np.nan, np.nan, 110])
    out = spectrum.smooth_estimate(np.column_stack([col, 2 * col]), 7)
    assert out[0, 0] == pytest.approx(np.mean([100, 102]))  # window 1..4: 100, 102 (the 0 is left out)
    assert out[3, 0] == pytest.approx(np.mean([100, 102, 104]))  # window 0..6
    assert np.isnan(out[10, 0])  # window 7..11 (7..13 cut): 110 alone
    assert out[3, 1] == pytest.approx(2 * out[3, 0])


def test_lowess_falls_back_to_three_moving_averages():
    # span 6 on 6 samples becomes 7 > n: sgolayfilt refuses, the shim runs smooth_moving three times
    y = np.array([1.0, 4, 2, 8, 5, 7])
    m = smooth.smooth_moving
    assert np.allclose(smooth.smooth_lowess(y, 6), m(m(m(y, 7), 7), 7))


def test_silent_where_a_signal_is_zero_or_a_band_unflown():
    # a segment of zeros is -inf dB and a throttle band nothing was flown at is NaN or -inf: the results stay what
    # they were (NaN, no TPA hint), only numpy's warnings went to the console (the INAV logs' smoke)
    import warnings

    f = np.arange(0, 500, 2.0)
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        # an 18-sample segment of a 61 Hz log's whole-degree gyro: one of its 10 bins without power, span 11
        s = smooth.smooth_lowess(np.r_[2.1, -0.1, -28.0, -32.4, -np.inf, -37.7, -30.0, -31.0, -29.0, -33.0], 11)
        assert np.isnan(s).any()
        assert all(np.isnan(spectrum.band_stats(np.full((100, 60), np.nan), 20, 60)))
        amp = np.full((100, len(f)), -np.inf)
        amp[:45] = -20.0
        assert spectrum.tpa_detect(amp, f, psd=True) == (False, 0, 0)
        amp[45:] = np.nan  # the band unflown as NaN (a KISS log): nanmean over nothing
        assert spectrum.tpa_detect(amp, f, psd=True) == (False, 0, 0)


def throttle_lines_as_written(hz, thr, fmax, harmonics=(1, 2, 3), span=5):
    """PSplotRPMOverlay's throttle mode a bin at a time over the whole flight, as it was ported."""
    hz, thr = np.asarray(hz, dtype=float), np.asarray(thr, dtype=float).ravel()
    out = np.full((spectrum.THROTTLE_BINS, hz.shape[1], len(harmonics)), np.nan)
    for b in range(1, spectrum.THROTTLE_BINS + 1):
        near = np.abs(thr - b) <= 1
        if not near.any():
            continue
        for j, h in enumerate(harmonics):
            v = hz[near] * h
            ok = (v > 0) & (v < fmax)
            cnt = ok.sum(axis=0)
            with np.errstate(invalid='ignore'):
                out[b - 1, :, j] = np.where(cnt > 0, np.where(ok, v, 0).sum(axis=0) / cnt, np.nan)
    for m in range(out.shape[1]):
        for j in range(out.shape[2]):
            line = out[:, m, j]
            ok = ~np.isnan(line)
            if span > 1 and ok.sum() >= span:
                line[ok] = smooth.smooth_moving(line[ok], span)
    return out


@pytest.mark.parametrize('harmonics', [(1, 2, 3), (1,)])
def test_motor_lines_by_throttle_are_the_same_from_the_throttle_sorted_once(harmonics):
    # a hundred passes over the whole flight, one for each throttle bin (0.8 s a flight of 4 min for the motors and
    # the notches): the throttle sorted once gives each bin its samples, in the order of the flight
    rng = np.random.default_rng(11)
    n = 60000
    thr = np.clip(50 + np.cumsum(rng.standard_normal(n)) * 0.6, -3, 104)
    thr[::7] = np.round(thr[::7])  # on a bin, and one bin away: the edge of "within 1 %"
    thr[5::11] = np.round(thr[5::11]) + 0.5
    thr[100:140] = np.nan
    hz = 80 + 4 * thr[:, None] + 20 * rng.standard_normal((n, 4))
    hz[rng.random((n, 4)) < 0.05] = 0  # a motor stopped
    hz[np.isnan(hz)] = 0
    for fmax in (1000, 250):
        got = spectrum.throttle_lines(hz, thr, fmax, harmonics=harmonics)
        assert np.array_equal(got, throttle_lines_as_written(hz, thr, fmax, harmonics=harmonics), equal_nan=True)
    few = spectrum.throttle_lines(hz[:3], [10.0, 10.5, np.nan], 1000)  # and where a bin has a sample or none
    assert np.array_equal(few, throttle_lines_as_written(hz[:3], [10.0, 10.5, np.nan], 1000), equal_nan=True)


def time_freq_as_written(Y, F, smooth_factor, subsample):
    """PStimeFreqCalc a window at a time, as it was ported."""
    Y = np.asarray(Y, dtype=float).ravel()
    Tm = spectrum._starts(len(Y), F, subsample)[1] / (F * 1000)
    rows = [Y[lo:hi] for lo, hi in spectrum.time_windows(len(Y), F, subsample)]
    if not rows or len(rows[0]) < 4:
        return Tm, np.zeros(0), np.zeros((0, 0))
    spec, f = [], None
    for r in rows:
        f, s = spectrum.spec2d(r, F, True)
        spec.append(smooth.smooth_lowess(s, smooth_factor))
    return Tm, f, np.flipud(np.array(spec).T)


@pytest.mark.parametrize('F,n,smoothing,sub', [(2.0, 24000, 5, 3), (8.0, 40000, 9, 5), (1.0, 6000, 2, 1),
                                               (4.0, 20000, 1, 3), (0.245, 2000, 5, 3), (2.0, 700, 2000, 1)])
def test_the_spectrogram_is_the_same_with_its_windows_transformed_together(F, n, smoothing, sub):
    # each window was tapered, transformed and smoothed on its own (1640 of them an axis on a 4 min flight, most of
    # the Spectrogram tab's time): all at once, and to the bit what each gave
    rng = np.random.default_rng(int(F * 10) + n)
    y = rng.standard_normal(n).cumsum() + 30 * np.sin(np.arange(n) * 0.2)
    y[n // 3:n // 3 + int(F * 1000)] = 5.0  # sticks centred on a digital link: windows without power, -inf dB
    y[:10] = 0
    got, want = spectrum.time_freq(y, F, smoothing, sub), time_freq_as_written(y, F, smoothing, sub)
    assert len(got) == 3 and want[2].size
    for g, w in zip(got, want):
        assert np.array_equal(g, w, equal_nan=True) and g.shape == w.shape and g.dtype == w.dtype


def test_the_motors_spectrum_is_computed_once_for_the_three_axes(monkeypatch):
    # 'motorAvg' is the same signal on every axis: its mean, transform and smoothing ran three times
    from types import SimpleNamespace

    n = 4000
    rng = np.random.default_rng(3)
    T = {f'motor_{m}_': 40 + rng.standard_normal(n) for m in range(4)}
    L = SimpleNamespace(T=T, tta=np.arange(n) * 500.0, lograte=2.0)
    calls = []
    spec2d = spectrum.spec2d
    monkeypatch.setattr(spectrum, 'spec2d', lambda *a: calls.append(1) or spec2d(*a))
    out = spectrum.spec_signal(L, (0.1, 1.9), 'motorAvg')
    assert len(calls) == 1 and len(out) == 3
    sel = (L.tta > 0.1e6) & (L.tta < 1.9e6)
    f, amp = spec2d(np.mean([T[f'motor_{m}_'][sel] for m in range(4)], axis=0), 2.0, True)
    for o in out:
        assert np.array_equal(o['f'], f)
        assert np.array_equal(o['amp'], smooth.smooth_lowess(amp, np.log10(len(amp)) * 27))
    assert out[0] is not out[1]  # each axis a result of its own to keep or change


def test_the_throttle_of_a_flight_is_cut_into_segments_once(monkeypatch):
    # PSthrSpec's segments and their mean throttle depend on the throttle alone: they were made again for each axis
    # of each of the tab's four columns, twelve times a flight (15 of each call's 33 ms on a 4 min flight)
    from types import SimpleNamespace

    n = 12000
    rng = np.random.default_rng(8)
    T = {'setpoint_3_': np.clip(500 + np.cumsum(rng.standard_normal(n)) * 8, 0, 1000)}
    for a in range(3):
        T[f'gyroADC_{a}_'] = rng.standard_normal(n).cumsum()
        T[f'axisP_{a}_'] = rng.standard_normal(n)
    L = SimpleNamespace(T=T, tta=np.arange(n) * 500.0, lograte=2.0)
    trim = (-1.0, 100.0)
    want = [spectrum.throttle_map(L, trim, s, 3, psd) for s in ('gyroADC', 'axisP') for psd in (False, True)]
    calls = []
    cut = spectrum.throttle_segments
    monkeypatch.setattr(spectrum, 'throttle_segments', lambda *a: calls.append(1) or cut(*a))
    segs = {}
    got = [spectrum.throttle_map(L, trim, s, 3, psd, segments=segs) for s in ('gyroADC', 'axisP')
           for psd in (False, True)]
    assert len(calls) == 1
    for w, g in zip(want, got):
        for a in range(3):
            assert all(np.array_equal(w[a][k], g[a][k]) for k in ('f', 'map', 'raw', 'flown'))
    # and thr_spec given them is thr_spec without
    thr = T['setpoint_3_'] / 10
    for psd in (False, True):
        a, b = spectrum.thr_spec(thr, T['gyroADC_0_'], 2.0, psd), spectrum.thr_spec(thr, T['gyroADC_0_'], 2.0, psd,
                                                                                    cut(thr, 2.0))
        assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])


def _steady(freq_hz, fs=2000.0, secs=20, throttle=40.0, offset=0.0):
    """A tone at freq_hz (on a bin of the 300 ms segment: a multiple of 10/3 Hz) flown at one throttle."""
    n = int(fs * secs)
    t = np.arange(n) / fs
    return np.full(n, throttle), np.sin(2 * np.pi * freq_hz * t) + offset


@pytest.mark.parametrize('psd', [False, True])
def test_the_throttle_spectrum_names_each_bin_by_its_own_frequency(psd):
    # PSthrSpec's amplitudes start at the DC bin (psdx(1 : N / 2)) and its axis at the bin after it
    # (Fs = (F * 1000) * (1 : (N / 2)) / N), so everything on the map read one bin (3.33 Hz) high: a 100 Hz tone at
    # 103.3 Hz, and the motors' lines, true Hz from eRPM, a bin under the noise they cause. Not copied: the axis
    # starts at 0 Hz
    thr, y = _steady(100.0)
    freq, amp = spectrum.thr_spec(thr, y, 2.0, psd)
    row = np.argmax(freq.any(axis=1))
    f = freq[row]
    assert f[0] == 0 and f[1] == pytest.approx(10 / 3) and len(f) == 300
    assert f[-1] == pytest.approx(1000 - 10 / 3)  # the bin under Nyquist: the transform's first half
    assert f[np.argmax(amp[row])] == pytest.approx(100.0)
    thr, y = _steady(100.0, offset=50.0)  # an offset is the DC bin's
    freq, amp = spectrum.thr_spec(thr, y, 2.0, psd)
    assert freq[row, np.argmax(amp[row])] == 0
    # as Octave labels them, for the comparison with its results: one bin up
    assert np.allclose(f + f[1], 2000 * np.arange(1, 301) / 600)


def test_what_reads_the_map_reads_true_frequencies():
    # the estimated motor line and the <100 Hz numbers from the same map: the line at the tone, the band holding it
    from types import SimpleNamespace

    thr, y = _steady(200.0)  # with its second harmonic, so the estimate takes it for a fundamental
    y = y + 0.5 * np.sin(2 * np.pi * 400.0 * np.arange(len(y)) / 2000)
    n = len(y)
    L = SimpleNamespace(T={'setpoint_3_': thr * 10, 'gyroADC_0_': y}, tta=np.arange(n) * 500.0, lograte=2.0)
    ax = spectrum.throttle_map(L, (-1.0, 100.0), 'gyroADC', smoothing=1, psd=False)[0]
    assert ax['f'][0] == 0 and ax['flown'].sum() == 2  # the two rows a throttle of 40 % falls in
    fund, _ = spectrum.estimate_rpm(ax['f'], ax['raw'], 3)
    assert fund[ax['flown']] == pytest.approx(200.0)
    thr, y = _steady(50.0)
    freq, amp = spectrum.thr_spec(thr, y, 2.0, False)
    f = freq[np.argmax(freq.any(axis=1))]
    lo, hi = spectrum.band_stats(amp, 40, 60)[1], spectrum.band_stats(amp, 60, 80)[1]
    assert lo == pytest.approx(amp.max()) and hi < 0.01 * lo  # 50 Hz in 40..60, not in 60..80
    assert 40 <= f[int(round(40 / 3.33))] < 43.4 and f[np.argmax(amp.max(axis=0))] == pytest.approx(50.0)


def test_the_tpa_hint_reads_its_band_at_true_frequencies():
    # noise that grows with the throttle at 80 Hz, the top of the 30..80 Hz band the hint looks at; on the axis one
    # bin high that bin read 83.3 Hz and was left out, the one under 30 Hz taken in
    f = 2000 * np.arange(300) / 600
    amp = np.full((100, 300), 0.01)
    amp[49:90, np.argmin(abs(f - 80))] = 5.0
    assert spectrum.tpa_detect(amp, f, False)[0]
    amp = np.full((100, 300), 0.01)
    amp[49:90, np.argmin(abs(f - 80)) + 1] = 5.0  # 83.3 Hz: outside
    assert not spectrum.tpa_detect(amp, f, False)[0]


def test_a_map_of_one_column_still_knows_the_throttle_flown():
    # a log so slow that a segment is three samples has the DC bin alone, 0 Hz: the rows flown were told by a row
    # of frequencies that is not all zeros
    from types import SimpleNamespace

    n = 600
    thr = np.full(n, 30.0)
    L = SimpleNamespace(T={'setpoint_3_': thr * 10, 'gyroADC_0_': np.ones(n)}, tta=np.arange(n) * 1e5, lograte=0.01)
    ax = spectrum.throttle_map(L, (-1.0, 100.0), 'gyroADC', smoothing=1, psd=False)[0]
    assert ax is not None and list(ax['f']) == [0.0] and list(np.nonzero(ax['flown'])[0]) == [28, 29]
