"""The delays the 2D spectrum window prints (PSplotSpec2D): gyro filter, setpoint smoothing, setpoint to gyro, D-term
filter, the phase they cost, and the debug columns behind the notch and RPM overlays."""
import numpy as np
import pytest

from pidscope.core import delays


def xcorr_ref(a, b, maxlag):
    n = len(a)
    return np.array([np.sum(a[max(0, m):n + min(0, m)] * b[max(0, -m):n - max(0, m)]) for m in
                     range(-maxlag, maxlag + 1)])


def test_xcorr_matches_the_definition():
    rng = np.random.default_rng(1)
    a, b = rng.standard_normal(300), rng.standard_normal(300)
    lags, c = delays.xcorr(a, b, 20)
    assert list(lags) == list(range(-20, 21))
    assert np.allclose(c, xcorr_ref(a, b, 20))


def shifted(n, k, seed):
    """Zero-mean band-limited noise and a copy trailing it by k samples (like gyro and setpoint, whose means are
    near zero; the window's xcorr does not remove them)."""
    w = np.random.default_rng(seed).standard_normal(n + 100)
    x = np.convolve(w, np.hanning(15), 'same')
    return x[50:n + 50], x[50 - k:n + 50 - k]


def flight_table(n=6000, lag_filter=4, lag_sp=10, lag_d=3):
    T = {}
    raw, gyro = shifted(n, lag_filter, 1)
    T['gyroPrefilt_0_'] = raw
    T['gyroADC_0_'] = gyro
    sp, g = shifted(n, lag_sp, 2)
    T['setpoint_0_'], T['gyroADC_0_'] = sp, g
    for a in (1, 2):
        s, gg = shifted(n, lag_sp + a, 3 + a)
        T[f'setpoint_{a}_'], T[f'gyroADC_{a}_'] = s, gg
    dpf, d = shifted(n, lag_d, 7)
    T['axisDpf_0_'], T['axisD_0_'] = dpf, d
    for k in range(4):
        T[f'debug_{k}_'] = np.full(n, 100.0 * (k + 1))
    return T


def test_filter_delays():
    T = flight_table()
    sel = np.ones(6000, bool)
    d = delays.filter_delays(T, sel, lograte=2.0, debug_mode=3, debug_idx=dict(FFT_FREQ=16, RPM_FILTER=46),
                             fw_major=2026)
    # 10 samples at 2 kHz = 5 ms setpoint -> gyro on roll, 5.5 and 6 on pitch and yaw
    assert d['sp_gyro_ms'] == [5.0, 5.5, 6.0]
    assert d['dterm_filter_ms'] == 1.5
    assert d['notch'] is None and d['rpm'] is None


def test_a_log_without_a_setpoint_keeps_its_other_delays():
    # KISS logs no rates, so its setpoint is NaN: the setpoint delays are left out, the filters' measured
    T = flight_table()
    gyro_ms = delays.filter_delays(T, np.ones(6000, bool), 2.0, 3, dict(FFT_FREQ=16, RPM_FILTER=46),
                                   2026)['dterm_filter_ms']
    for a in range(3):
        T[f'setpoint_{a}_'] = np.full(6000, np.nan)
    d = delays.filter_delays(T, np.ones(6000, bool), 2.0, 3, dict(FFT_FREQ=16, RPM_FILTER=46), 2026)
    assert d['sp_smoothing_ms'] is None and d['sp_gyro_ms'] == [0.0, 0.0, 0.0]
    assert d['dterm_filter_ms'] == gyro_ms == 1.5


def test_no_prefiltered_gyro_no_gyro_filter_delay():
    # without gyroUnfilt, and with the debug channels in another mode than GYRO_SCALED (where the flight takes the
    # prefiltered gyro from them), there is nothing to measure the gyro filter against: debug[0], whatever the debug
    # mode put in it, gave a delay of its own
    T = flight_table()
    T.pop('gyroPrefilt_0_')
    T['debug_0_'] = np.roll(T['gyroADC_0_'], -6)  # a channel 3 ms ahead of the gyro, as a filter's input would be
    d = delays.filter_delays(T, np.ones(6000, bool), 2.0, 3, dict(FFT_FREQ=16, RPM_FILTER=46), 2026)
    assert d['gyro_filter_ms'] is None and d['sp_smoothing_ms'] is None and d['gyro_phase_deg'] == 0
    assert d['sp_gyro_ms'] == [5.0, 5.5, 6.0] and d['dterm_filter_ms'] == 1.5


def test_overlay_columns_follow_the_debug_mode():
    T = flight_table()
    sel = np.ones(6000, bool)
    d = delays.filter_delays(T, sel, 2.0, 16, dict(FFT_FREQ=16, RPM_FILTER=46), 2026)
    assert d['notch'][0].shape == (6000, 3) and d['notch'][0][0, 0] == 200  # 2025.12+: debug[1..3]
    d = delays.filter_delays(T, sel, 2.0, 17, dict(FFT_FREQ=17, RPM_FILTER=46), 4)
    assert d['notch'][0][0, 0] == 100  # before: debug[0..2]
    d = delays.filter_delays(T, sel, 2.0, 46, dict(FFT_FREQ=17, RPM_FILTER=46), 4)
    assert d['rpm'].shape == (6000, 4)
    # the same columns without the cross-correlations, for the time spectrogram
    o = delays.debug_overlays(T, sel, 16, dict(FFT_FREQ=16, RPM_FILTER=46), 2026)
    assert o['notch'][0][0, 0] == 200 and o['rpm'] is None
    assert delays.debug_overlays(T, sel, 3, dict(FFT_FREQ=16, RPM_FILTER=46), 2026) == dict(notch=None, rpm=None)


def test_notch_centres_where_each_firmware_logs_them():
    # Rotorflight's DYN_NOTCH_FREQ (17) in tenths of a Hz from debug 0; Betaflight master's 4.6.0 from 1fb73b36f
    # from debug 1 (by the commit, not the 2025 version number); a mode the firmware has not (-1) is never the log's
    from pidscope.io import header

    T = {f'debug_{k}_': np.full(10, 100.0 * (k + 1)) for k in range(8)}
    sel = np.ones(10, bool)
    rf = header.debug_mode_indices('Rotorflight', 4, 5)
    assert np.allclose(delays.debug_overlays(T, sel, 17, rf, 4)['notch'][0][0], [10, 20, 30])
    bf46 = header.debug_mode_indices('Betaflight', 4, 6, 'Betaflight 4.6.0 (954cc1da3) STM32F405')
    assert np.allclose(delays.debug_overlays(T, sel, 16, bf46, 4)['notch'][0][0], [200, 300, 400])
    inav7 = header.debug_mode_indices('INAV', 7, 0)
    assert delays.debug_overlays(T, sel, -1, inav7, 7) == dict(notch=None, rpm=None)


def test_fft_freq_all_zero_is_no_notch_said_so():
    # FFT_FREQ logged with every column 0: the dynamic notch did not run (Betaflight 2026.6.0-6.2 on a 2 kHz PID
    # loop); the overlays drew notches at 0 Hz, nothing to see, the box on and no word why
    from pidscope.io import header

    T = {f'debug_{k}_': np.zeros(10) for k in range(8)}
    sel = np.ones(10, bool)
    bf = header.debug_mode_indices('Betaflight', 2026, 6, 'Betaflight 2026.6.2 (e0b7bb01b) STM32F411')
    assert delays.debug_overlays(T, sel, bf['FFT_FREQ'], bf, 2026) == dict(notch=None, rpm=None, notch_off=True)
    T['debug_2_'][5] = 180.0  # a centre somewhere: drawn
    assert delays.debug_overlays(T, sel, bf['FFT_FREQ'], bf, 2026)['notch'] is not None


def test_each_axis_gets_its_own_notch_centres():
    # Betaflight's FFT_FREQ holds one axis's centres, drawn on every axis (as Octave); INAV 2.5-4.0's
    # DYNAMIC_FILTER_FREQUENCY axis k's one centre in debug k; INAV 6+ logs each axis's three in gyroPeak* fields
    # (0 until a peak is found: a log of only zeros has no notch to draw)
    from pidscope.io import header

    T = {f'debug_{k}_': np.full(10, 100.0 * (k + 1)) for k in range(8)}
    sel = np.ones(10, bool)
    bf = delays.debug_overlays(T, sel, 17, header.debug_mode_indices('Betaflight', 4, 5), 4)['notch']
    assert len(bf) == 3 and all(np.allclose(n[0], [100, 200, 300]) for n in bf)
    i3 = delays.debug_overlays(T, sel, 19, header.debug_mode_indices('INAV', 3, 0), 3)['notch']
    assert [n.shape for n in i3] == [(10, 1)] * 3 and [n[0, 0] for n in i3] == [100, 200, 300]
    i41 = delays.debug_overlays(T, sel, 19, header.debug_mode_indices('INAV', 4, 1), 4)['notch']
    assert all(np.allclose(n[0], [100, 200, 300]) for n in i41)
    for a, name in enumerate(('Roll', 'Pitch', 'Yaw')):
        for k in range(3):
            T[f'gyroPeak{name}_{k}_'] = np.full(10, 1000.0 * a + 10 * k)
    i9 = delays.debug_overlays(T, sel, 0, header.debug_mode_indices('INAV', 9, 0), 9)['notch']
    assert [list(n[0]) for n in i9] == [[0, 10, 20], [1000, 1010, 1020], [2000, 2010, 2020]]
    for name in ('Roll', 'Pitch', 'Yaw'):
        for k in range(3):
            T[f'gyroPeak{name}_{k}_'][:] = 0
    assert delays.debug_overlays(T, sel, 0, header.debug_mode_indices('INAV', 9, 0), 9)['notch'] is None


def test_phase_shift_at_the_sp_gyro_frequency():
    # a 1 ms filter delay against a 5 ms setpoint-to-gyro delay (200 Hz) is 72 degrees
    assert delays.phase_at(1.0, 5.0) == 72
    assert delays.phase_at(None, 5.0) == 0 and delays.phase_at(1.0, 0) == 0


def test_a_zero_log_rate_reads_nan_like_octave():
    # 1000 / 0 = Inf us per sample: maxlag 0, lag 0 x Inf = NaN, which is not under 0.1; Octave prints NaN
    T = flight_table(200)
    d = delays.filter_delays(T, np.ones(200, bool), 0.0, 3, dict(FFT_FREQ=16, RPM_FILTER=46), 4)
    assert np.isnan(d['gyro_filter_ms']) and all(np.isnan(x) for x in d['sp_gyro_ms'])
    assert d['gyro_phase_deg'] == 0


def test_an_empty_window_keeps_the_zeros():
    # xcorr on empty vectors fails in Octave: the window keeps its initial zeros and blanks
    # (at a 0 kHz log rate the lag would otherwise read 0 x Inf = NaN)
    T = flight_table(200)
    d = delays.filter_delays(T, np.zeros(200, bool), 0.0, 3, dict(FFT_FREQ=16, RPM_FILTER=46), 4)
    assert d['sp_gyro_ms'] == [0.0, 0.0, 0.0] and d['gyro_filter_ms'] is None


def test_short_delays_read_blank():
    assert delays.blank_under(0.05) is None and delays.blank_under(0.5) == 0.5
    assert delays.zero_under(0.05) == 0 and delays.zero_under(2.0) == 2.0


def lag_ref(a, b, maxlag, period_us, first=True):
    """The lag as it was taken: the whole cross-correlation, then where it is largest."""
    lags, c = delays.xcorr(a, b, maxlag)
    hit = np.nonzero(c == c.max())[0]
    return lags[hit[0]] * (period_us / 1000) if first or len(hit) == 1 else lags[hit] * (period_us / 1000)


def _pairs():
    rng = np.random.default_rng(5)
    a, b = shifted(40000, 7, 3)
    yield 'noise', a, b, 60
    yield 'noise the other way', b, a, 60
    yield 'offset', a + 1500, b + 1500, 60  # a mean far over the signal: every lag within a hair of the largest
    yield 'flat', np.ones(30000), 2 * np.ones(30000), 60
    yield 'zeros', np.zeros(30000), a[:30000], 60  # every lag the largest
    t = np.arange(30000)
    yield 'periodic', np.sin(2 * np.pi * t / 50), np.sin(2 * np.pi * t / 50), 120  # a peak every 50 lags
    tie = np.zeros(30000)
    tie[[0, 3]] = 1
    one = np.zeros(30000)
    one[0] = 1
    yield 'two lags the same', tie, one, 10
    yield 'short', rng.standard_normal(10), rng.standard_normal(10), 60
    yield '8 kHz', *shifted(200000, 31, 9), 240


@pytest.mark.parametrize('name,a,b,maxlag', list(_pairs()), ids=[p[0] for p in _pairs()])
def test_the_lag_without_the_whole_cross_correlation(name, a, b, maxlag):
    # every lag was a dot product over the whole window (481 of them at 8 kHz, 1.4 s a flight for the Spectra tab's
    # delays): now only the lags a transform puts near the top, the same dot products deciding among them
    for first in (True, False):
        want, got = lag_ref(a, b, maxlag, 500.0, first), delays._lag_ms(a, b, maxlag, 500.0, first)
        assert np.array_equal(want, got) and np.ndim(want) == np.ndim(got), (name, first, want, got)


def test_only_the_lags_near_the_top_are_computed(monkeypatch):
    a, b = shifted(40000, 7, 3)
    seen = []
    exact = delays._exact
    monkeypatch.setattr(delays, '_exact', lambda a, b, m: seen.append(m) or exact(a, b, m))
    assert delays._lag_ms(a, b, 60, 500.0) == -3.5 and len(seen) < 10  # of 121 lags


def test_a_sample_that_is_not_a_number_does_not_stop_the_delays():
    # one NaN in the gyro: the moving average carries it to the end of the window, every lag's sum is NaN, and the
    # largest of none was asked for its index (IndexError; the Spectra tab drew nothing). Octave's max of all NaN
    # is the first lag, which prints blank
    T = flight_table()
    T['gyroADC_0_'] = T['gyroADC_0_'].copy()
    T['gyroADC_0_'][100] = np.nan
    d = delays.filter_delays(T, np.ones(6000, bool), lograte=2.0, debug_mode=3, debug_idx={}, fw_major=2026)
    assert d['gyro_filter_ms'] is None and d['sp_gyro_ms'] == [0.0, 5.5, 6.0]
    assert d['dterm_filter_ms'] == 1.5  # the D-term has its own columns
    # NaN at some lags only (the last sample, which the lags before 0 leave out): the largest of the others, as
    # Octave's max passes NaN over
    a, b = shifted(2000, 3, 4)
    b = -b.copy()  # so that the lags left are not all under the one lost
    a = a.copy()
    a[-1] = np.nan
    lags, c = delays.xcorr(a, b, 5)
    assert np.isnan(c[5:]).all() and np.isfinite(c[:5]).all()
    assert delays._lag_ms(a, b, 5, 500.0) == lags[np.nanargmax(c)] * 0.5


def test_the_moving_average_is_the_same_without_an_index_for_every_sample():
    # src/compat/smooth.m's 'moving' from the cumulative sum: the windows' ends were looked up through two index
    # arrays as long as the signal (10 ms for a 4 min flight, nine times for the delays alone); the middle is two
    # slices of the same sums
    from pidscope.core import smooth

    def as_written(y, span):
        n = len(y)
        half = span // 2
        cs = np.r_[0.0, np.cumsum(y)]
        i = np.arange(n)
        lo = np.maximum(0, i - half)
        hi = np.minimum(n - 1, i + half)
        with np.errstate(invalid='ignore'):
            return (cs[hi + 1] - cs[lo]) / (hi - lo + 1)

    rng = np.random.default_rng(6)
    for n in (0, 1, 2, 3, 7, 50, 51, 100, 101, 5000):
        y = rng.standard_normal(n).cumsum() * 1e3
        for span in (1, 2, 3, 5, 50, 51, 100, 9999):
            sp = smooth._span(span, n) if n else 1
            assert np.array_equal(smooth._moving(y, sp), as_written(y, sp)), (n, span)
            assert np.array_equal(smooth.smooth_moving(y, span), as_written(y, sp)), (n, span)
    y = rng.standard_normal(300)
    y[40], y[200] = -np.inf, np.nan  # a bin without power, a sample that is not a number: carried as before
    assert np.array_equal(smooth._moving(y, 21), as_written(y, 21), equal_nan=True)


@pytest.mark.parametrize('n,maxlag', [(40000, 60), (200000, 240), (5000, 30), (4001, 7), (70000, 500)])
def test_every_lag_from_the_blocks_is_the_cross_correlation(n, maxlag):
    # what picks the lags worth a dot product: far closer to the whole cross-correlation than the 1e-9 of |a| |b|
    # the pick allows for
    a, b = shifted(n, 5, n)
    a = a + 3.0  # a mean, as a setpoint held has
    _, c = delays.xcorr(a, b, maxlag)
    scale = np.sqrt(np.dot(a, a) * np.dot(b, b))
    assert np.abs(delays._every_lag(a, b, maxlag) - c).max() < 1e-12 * scale


def test_a_signal_of_zeros_needs_no_dot_product(monkeypatch):
    # an axis whose stick was never moved: every lag's sum is 0, all of them the largest, and all were computed
    # (a dot product takes 2.5 ms when the other threads are busy: 0.3 s an axis at 2 kHz)
    a, _ = shifted(40000, 7, 3)
    zeros = np.zeros(40000)
    want = [lag_ref(x, y, 60, 500.0, first) for x, y in ((zeros, a), (a, zeros)) for first in (True, False)]
    monkeypatch.setattr(delays, '_exact', lambda *args: 1 / 0)
    got = [delays._lag_ms(x, y, 60, 500.0, first) for x, y in ((zeros, a), (a, zeros)) for first in (True, False)]
    assert all(np.array_equal(w, g) for w, g in zip(want, got))
