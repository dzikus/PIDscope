"""The filter simulator's building blocks (PSfilterSim helpers): responses and filtering of the BF filters as the
window's controls name them, freqz on N points, the log chirp."""
import numpy as np
import pytest
from scipy.signal import lfilter

from pidscope.autotune.controller import bf_filters, freqz, notch_q
from pidscope.core import filtersim
from pidscope.core.smooth import smooth_moving


def test_freqz_on_n_points():
    b, a = bf_filters('pt1', 100, 4000)
    H, f = filtersim.freqz_n(b, a, 512, 4000)
    assert len(f) == 512 and f[1] == pytest.approx(4000 / 1024) and f[-1] < 2000
    assert np.allclose(H, freqz(b, a, f, 4000))


def test_lpf_response_and_filter():
    H = filtersim.lpf_response(3, 120, 4000, 256)  # the window's 3 is PT2
    b, a = bf_filters('pt2', 120, 4000)
    assert np.allclose(H, filtersim.freqz_n(b, a, 256, 4000)[0])
    assert np.array_equal(filtersim.lpf_response(0, 120, 4000, 256), np.ones(256))  # off
    x = np.random.default_rng(1).standard_normal(500)
    assert np.allclose(filtersim.apply_lpf(x, 3, 120, 4000), lfilter(b, a, x))
    assert np.array_equal(filtersim.apply_lpf(x, 0, 120, 4000), x)


def test_notch_from_cutoff_and_from_q():
    H = filtersim.notch_response(200, 0, 4000, 256)  # no cutoff: 0.7 of the centre
    b, a = bf_filters('notch', 200, 4000, notch_q(200, 140))
    assert np.allclose(H, filtersim.freqz_n(b, a, 256, 4000)[0])
    Hq = filtersim.notch_response_q(200, 350, 4000, 256)  # Q 350 = 3.5, as dyn_notch_q
    b, a = bf_filters('notch', 200, 4000, 3.5)
    assert np.allclose(Hq, filtersim.freqz_n(b, a, 256, 4000)[0])


def test_chain_from_the_header():
    si = [('gyro_lpf1_type', '0'), ('gyro_lpf1_static_hz', '250'), ('gyro_lpf2_type', '0'),
          ('gyro_lpf2_static_hz', '500'), ('dterm_lpf1_type', '2'), ('dterm_lpf1_static_hz', '100'),
          ('dterm_lpf2_type', '0'), ('dterm_lpf2_static_hz', '150'), ('looptime', '125'), ('rpm_filter_q', '500'),
          ('rpm_filter_harmonics', '3')]
    s = filtersim.settings_from_header(si)
    assert s['fs'] == 8000 and s['gyro_lpf1'] == (1, 250) and s['dterm_lpf1'] == (3, 100)  # menu = enum + 1
    c = filtersim.chain(s, nfft=512)
    f = c['f']
    b1, a1 = bf_filters('pt1', 250, 8000)
    b2, a2 = bf_filters('pt1', 500, 8000)
    want = filtersim.freqz_n(b1, a1, 512, 8000)[0] * filtersim.freqz_n(b2, a2, 512, 8000)[0]
    assert np.allclose(c['gyro_lpf'], want)
    # the RPM notches: each harmonic once per motor, 200 / 400 / 600 Hz
    k = np.argmin(np.abs(f - 400))
    assert abs(c['gyro_notch'][k]) < 0.05
    # the delay: how late a sine comes out, -phase / (2 pi f) in ms, read at the second bin as the window prints it;
    # that low the group delay (-d phase / d omega, the row before) is the same, the window's numbers kept
    ph = np.unwrap(np.angle(c['gyro_lpf']))
    assert c['gyro_lpf_delay_ms'] == pytest.approx(-ph[1] / (2 * np.pi * f[1]) * 1000)
    c8 = filtersim.chain(s)  # the window's grid: its second bin at 1 Hz
    ph8 = np.unwrap(np.angle(c8['gyro_lpf']))
    gd = -np.gradient(ph8) / np.gradient(2 * np.pi * c8['f']) * 1000
    assert c8['gyro_lpf_delay_ms'] == pytest.approx(smooth_moving(gd, 21)[1], abs=0.005)
    # across the band: by a notch a sine comes out at most a quarter period late per notch, where the group delay
    # drew a spike of some 20 ms at each RPM notch (and a faded one dipped to -10 ms)
    m = c8['f'] < 1000
    gdn = -np.gradient(np.radians(c8['gyro_notch_ph'])) / np.gradient(2 * np.pi * c8['f']) * 1000
    assert np.nanmax(c8['gyro_notch_pd'][m]) < 6 < np.nanmax(gdn[m])


def test_notch_phase_is_the_sum_of_the_notches():
    # a notch's phase lies in (-90, 90) and returns to 0 away from it; unwrapping the cascade instead falls by 180
    # at every notch and motor (-2160 deg for 3 harmonics on 4 motors), so the chain sums the notches' phases
    off = (0, 0)
    s = dict(fs=8000, gyro_lpf1=(1, 250), gyro_lpf2=off, dterm_lpf1=off, dterm_lpf2=off, gyro_notch1=(300, 200),
             gyro_notch2=off, dterm_notch=(260, 160), rpm_base=200.0, rpm_harmonics=3, rpm_q=500, motors=4)
    c = filtersim.chain(s, nfft=4096)
    deg = lambda H: np.angle(H) * 180 / np.pi  # noqa: E731
    want = deg(filtersim.notch_response(300, 200, 8000, 4096)) + 4 * sum(
        deg(filtersim.notch_response_q(200 * k, 500, 8000, 4096)) for k in (1, 2, 3))
    assert np.allclose(c['gyro_notch_ph'], want)
    assert np.allclose(c['dterm_notch_ph'], deg(filtersim.notch_response(260, 160, 8000, 4096)))
    assert c['gyro_notch_ph'].min() > -90 * 13


def test_log_chirp():
    t = np.arange(0, 2, 1 / 4000)
    y = filtersim.log_chirp(t, 10, 2, 500)
    beta = (500 / 10) ** (1 / 2)
    assert np.allclose(y, np.sin(2 * np.pi * 10 * (beta ** t - 1) / np.log(beta)))


def test_the_test_signal_chain():
    # PSTestSignalConfig's applyChain: gyro LPF1, LPF2, notch 1, notch 2; then, for a D-term source only, the
    # D-term lowpasses and notch; no RPM notches (the motor line moves through a log)
    s = dict(fs=8000, gyro_lpf1=(1, 250), gyro_lpf2=(2, 500), dterm_lpf1=(3, 75), dterm_lpf2=(0, 150),
             gyro_notch1=(300, 200), gyro_notch2=(0, 0), dterm_notch=(260, 160), rpm_base=200.0, rpm_harmonics=3,
             rpm_q=500, motors=4)
    fs = 2000.0
    x = np.random.default_rng(6).standard_normal(4000)
    g = filtersim.apply_notch(filtersim.apply_lpf(filtersim.apply_lpf(x, 1, 250, fs), 2, 500, fs), 300, 200, fs)
    assert np.allclose(filtersim.test_chain(x, s, 'gyroADC', fs), g)
    d = filtersim.apply_notch(filtersim.apply_lpf(g, 3, 75, fs), 260, 160, fs)
    assert np.allclose(filtersim.test_chain(x, s, 'axisD', fs), d)
    assert np.allclose(filtersim.test_chain(x, s, 'axisDpf', fs), d)
    assert np.allclose(filtersim.test_chain(x, s, 'piderr', fs), g)


def test_the_fourth_row_step_impulse_and_chirp():
    # PSfilterSim's row 4: a step or an impulse of 4 ms through the lowpasses, of 100 ms through the notches (the
    # RPM notch once per motor and harmonic), or the test chirp through both
    s = dict(fs=8000, gyro_lpf1=(1, 250), gyro_lpf2=(1, 500), dterm_lpf1=(3, 75), dterm_lpf2=(0, 150),
             gyro_notch1=(0, 0), gyro_notch2=(0, 0), dterm_notch=(260, 160), rpm_base=200.0, rpm_harmonics=2,
             rpm_q=500, motors=4)
    r = filtersim.time_rows(s, 'step')
    assert len(r['lpf']['t']) == 32 and r['lpf']['t'][1] == pytest.approx(1000 / 8000)  # ms
    want = filtersim.apply_lpf(filtersim.apply_lpf(np.ones(32), 1, 500, 8000), 1, 250, 8000)
    assert np.allclose(r['lpf']['gyro'], want)
    assert np.allclose(r['lpf']['dterm'], filtersim.apply_lpf(np.ones(32), 3, 75, 8000))
    n = filtersim.time_rows(s, 'impulse')['notch']
    assert len(n['t']) == 800 and n['input'][0] == 1 and not n['input'][1:].any()
    x = n['input']
    for k in (1, 2):
        for _ in range(4):
            x = filtersim.apply_notch_q(x, 200 * k, 500, 8000)
    assert np.allclose(n['gyro'], x)
    assert np.allclose(n['dterm'], filtersim.apply_notch(n['input'], 260, 160, 8000))
    c = filtersim.time_rows(s, 'chirp', chirp=(10, 500, 1.0))
    assert len(c['lpf']['t']) == 8000 and c['lpf']['t'][-1] == pytest.approx(7999 / 8000)  # seconds
    assert np.allclose(c['lpf']['input'], filtersim.log_chirp(c['lpf']['t'], 10, 1.0, 500))
    noisy = filtersim.time_rows(s, 'step', noise=True, seed=1)
    assert not np.allclose(noisy['lpf']['noisy_gyro'], r['lpf']['gyro'])


def test_the_simulated_filters_as_betaflight_cli():
    # PSfilterSim's Copy CLI: an "off" lowpass is written as PT1 at 0 Hz; the notches as their centre and cutoff;
    # a static LPF 1 turns Betaflight's dynamic one off (dyn min 0), else the quad keeps it and ignores the static Hz
    s = dict(fs=8000, gyro_lpf1=(0, 250), gyro_lpf2=(1, 500), dterm_lpf1=(3, 75.4), dterm_lpf2=(2, 150),
             gyro_notch1=(0, 0), gyro_notch2=(300, 200), dterm_notch=(260, 160), rpm_base=200.0, rpm_harmonics=3,
             rpm_q=500, motors=4)
    assert filtersim.cli(s).split('\n') == [
        '# PIDscope Filter Sim -> BF CLI', '# Gyro Lowpass',
        'set gyro_lpf1_type = PT1', 'set gyro_lpf1_static_hz = 0', 'set gyro_lpf1_dyn_min_hz = 0',
        'set gyro_lpf2_type = PT1', 'set gyro_lpf2_static_hz = 500',
        '# Gyro Notch', 'set gyro_notch1_hz = 0', 'set gyro_notch1_cutoff = 0',
        'set gyro_notch2_hz = 300', 'set gyro_notch2_cutoff = 200',
        '# D-term Lowpass', 'set dterm_lpf1_type = PT2', 'set dterm_lpf1_static_hz = 75',
        'set dterm_lpf1_dyn_min_hz = 0',
        'set dterm_lpf2_type = BIQUAD', 'set dterm_lpf2_static_hz = 150',
        '# D-term Notch', 'set dterm_notch_hz = 260', 'set dterm_notch_cutoff = 160', 'save']
    s.update(dterm_lpf1=(1, 75), dterm_lpf1_max=150)
    lines = filtersim.cli(s).split('\n')
    assert lines[lines.index('set dterm_lpf1_type = PT1'):][:4] == [
        'set dterm_lpf1_type = PT1', 'set dterm_lpf1_static_hz = 75', 'set dterm_lpf1_dyn_min_hz = 75',
        'set dterm_lpf1_dyn_max_hz = 150']


LOG_S = dict(fs=8000, gyro_lpf1=(1, 250), gyro_lpf1_max=500, gyro_lpf2=(1, 500), dterm_lpf1=(1, 75),
             dterm_lpf1_max=150, dterm_lpf2=(1, 150), gyro_notch1=(0, 0), gyro_notch2=(0, 0), dterm_notch=(0, 0),
             rpm_base=200.0, rpm_harmonics=3, rpm_q=500, motors=4)


def test_an_advice_applied_to_the_simulator():
    # the filter advisor's 'set' (CLI names, 4.3+): what the simulator holds changes its settings, the rest is kept
    # for the CLI text (a 4-inch's advice: gyro lowpass 1 off, RPM Q 1000, RPM minimum 145 Hz)
    s, rest = filtersim.apply_set(LOG_S, {'gyro_lpf1_static_hz': 0, 'gyro_lpf1_dyn_min_hz': 0})
    assert s['gyro_lpf1'] == (0, 0) and s['gyro_lpf1_max'] == 0 and rest == {}
    assert LOG_S['gyro_lpf1'] == (1, 250)  # a copy
    s, rest = filtersim.apply_set(LOG_S, {'rpm_filter_q': 1000})
    assert s['rpm_q'] == 1000 and rest == {}
    s, rest = filtersim.apply_set(LOG_S, {'rpm_filter_min_hz': 145, 'motor_poles': 12})
    assert s == dict(LOG_S, rpm_min=145, motor_poles=12) and rest == {}  # the poles a field too (not simulated)
    s, rest = filtersim.apply_set(LOG_S, {'some_setting': 3})
    assert rest == {'some_setting': 3}  # a name with no field: kept for the CLI as it is
    s, _ = filtersim.apply_set(dict(LOG_S, dterm_lpf1_max=0), {'dterm_lpf1_static_hz': 90})
    assert s['dterm_lpf1'] == (1, 90)  # a static lowpass moved


def test_the_rpm_notch_faded_below_its_minimum():
    # Betaflight (4.3+) holds each RPM notch at rpm_filter_min_hz and fades its weight from 0 there to whole at the
    # minimum + rpm_filter_fade_range_hz: a motor line under the minimum has no notch. The simulator put one on every
    # harmonic whatever the minimum, and an advice raising it changed nothing on screen
    s = dict(LOG_S, rpm_base=143.0, rpm_min=100, rpm_fade=50, rpm_weights=(100, 100, 100), rpm_harmonics=3)
    assert filtersim.rpm_stages(s) == [(143.0, pytest.approx(0.86)), (286.0, 1.0), (429.0, 1.0)]
    raised = dict(s, rpm_min=165)
    assert [f for f, _ in filtersim.rpm_stages(raised)] == [286.0, 429.0]
    c, r = filtersim.chain(s), filtersim.chain(raised)
    k = np.argmin(abs(c['f'] - 143))
    assert abs(c['gyro_notch'][k]) < 0.3 and abs(r['gyro_notch'][k]) > 0.8  # the first harmonic's notch gone
    assert r['gyro_notch_delay_ms'] < c['gyro_notch_delay_ms'] - 0.3
    # the weights per harmonic: one at 0 % has no notch
    assert [f for f, _ in filtersim.rpm_stages(dict(s, rpm_weights=(100, 0, 100)))] == [143.0, 429.0]
    # from the header, Betaflight's defaults where it has none
    h = filtersim.settings_from_header([('looptime', '125'), ('rpm_filter_min_hz', '120'),
                                        ('rpm_filter_fade_range_hz', '30'), ('rpm_filter_weights', '100,80,50')])
    assert (h['rpm_min'], h['rpm_fade'], h['rpm_weights']) == (120, 30, (100, 80, 50))
    d = filtersim.settings_from_header([('looptime', '125')])
    assert (d['rpm_min'], d['rpm_fade'], d['rpm_weights']) == (100, 50, (100, 100, 100))
    # the advice's minimum into the simulator, and from it to the CLI
    a, rest = filtersim.apply_set(s, {'rpm_filter_min_hz': 165})
    assert a['rpm_min'] == 165 and rest == {}
    assert 'set rpm_filter_min_hz = 165' in filtersim.cli(a, base=s).split('\n')
    # the advisor's fade with its minimum (full strength from minimum + fade): into the simulator and the CLI, out
    # of a 4.2 log's (no fade before 4.3)
    a, rest = filtersim.apply_set(s, {'rpm_filter_min_hz': 90, 'rpm_filter_fade_range_hz': 30})
    assert (a['rpm_min'], a['rpm_fade'], rest) == (90, 30, {})
    assert filtersim.rpm_stages(a)[0] == (143.0, 1.0)  # 143 over 90 + 30: whole, at 100 + 50 it was 0.86
    assert 'set rpm_filter_fade_range_hz = 30' in filtersim.cli(a, base=s).split('\n')
    assert 'set rpm_filter_fade_range_hz = 30' not in filtersim.cli(a, base=s, release='4.2.0').split('\n')


def test_the_dterm_filters_at_the_pid_loop_rate():
    # Betaflight runs the D-term filters in the PID loop, the gyro rate / pid_process_denom (2 kHz on an F411 at
    # 8 kHz / 4); the simulator ran them at the gyro rate: over the PID loop's Nyquist they drew a filter there is not,
    # and the step went smooth where the D-term moves once a PID loop. The delay barely moves (the filters are
    # discretised at a quarter of the rate, a few hundredths of a ms)
    s = dict(LOG_S, dterm_lpf1=(1, 100), dterm_lpf1_max=0, dterm_lpf2=(2, 150), pid_denom=4)
    c, c8 = filtersim.chain(s), filtersim.chain(dict(s, pid_denom=1))
    f = c['f']
    k = np.argmin(abs(f - 300))
    at2k = lambda kind, hz: freqz(*bf_filters(kind, hz, 2000), [f[k]], 2000)[0]  # noqa: E731
    assert c['dterm_lpf'][k] == pytest.approx(at2k('pt1', 100) * at2k('biquad', 150))
    assert np.isnan(c['dterm_lpf'][f >= 1000]).all() and np.isfinite(c['dterm_lpf'][f < 1000]).all()
    assert c['dterm_lpf_delay_ms'] == pytest.approx(c8['dterm_lpf_delay_ms'], abs=0.05)
    assert np.allclose(c['gyro_lpf'], c8['gyro_lpf'])  # the gyro side at the gyro rate
    d = filtersim.time_rows(s, 'step')['lpf']['dterm']
    assert (d[:4] == d[0]).all() and d[4] != d[3]  # once a PID loop, held between
    h = filtersim.settings_from_header([('looptime', '125'), ('pid_process_denom', '4')])
    assert (h['fs'], h['pid_denom']) == (8000, 4)
    # an advice's denominator: the simulator, then the CLI
    a, rest = filtersim.apply_set(s, {'pid_process_denom': 2})
    assert a['pid_denom'] == 2 and rest == {}
    assert 'set pid_process_denom = 2' in filtersim.cli(a, base=s).split('\n')


def test_the_dynamic_notch_on_the_motor_line():
    # the dynamic notch, which the simulator left out: dyn_notch_count notches of Q dyn_notch_q / 100, where the
    # advisor's delays put them, on the motor line held in dyn_notch_min_hz..max_hz
    s = dict(LOG_S, rpm_harmonics=0, rpm_base=300.0, dyn_count=2, dyn_q=300, dyn_min=150, dyn_max=600)
    assert filtersim.dyn_notch_at(s) == 300.0
    assert filtersim.dyn_notch_at(dict(s, rpm_base=100.0)) == 150  # under the range: at its minimum
    assert filtersim.dyn_notch_at(dict(s, dyn_count=0)) is None
    c = filtersim.chain(s)
    assert np.allclose(c['gyro_notch'], filtersim.notch_response_q(300.0, 300, 8000, 4096) ** 2)
    one = filtersim.chain(dict(s, dyn_count=1))
    assert c['gyro_notch_delay_ms'] == pytest.approx(2 * one['gyro_notch_delay_ms'])
    # from the header: dyn_notch_count (4.3+); up to 4.2 two notches where dyn_notch_width_percent is over 0
    h = filtersim.settings_from_header([('looptime', '125'), ('dyn_notch_count', '3'), ('dyn_notch_q', '250'),
                                        ('dyn_notch_min_hz', '100'), ('dyn_notch_max_hz', '500')])
    assert (h['dyn_count'], h['dyn_q'], h['dyn_min'], h['dyn_max']) == (3, 250, 100, 500)
    old = [('looptime', '125'), ('dyn_notch_q', '120'), ('dyn_notch_min_hz', '150'), ('dyn_notch_max_hz', '600')]
    assert filtersim.settings_from_header(old + [('dyn_notch_width_percent', '8')])['dyn_count'] == 2
    assert filtersim.settings_from_header(old + [('dyn_notch_width_percent', '0')])['dyn_count'] == 1
    assert filtersim.settings_from_header([('looptime', '125')])['dyn_count'] == 0
    # the advice's values into the simulator, then the CLI
    a, rest = filtersim.apply_set(s, {'dyn_notch_min_hz': 120, 'dyn_notch_count': 3, 'dyn_notch_q': 250,
                                      'dyn_notch_max_hz': 700})
    assert (a['dyn_min'], a['dyn_count'], a['dyn_q'], a['dyn_max']) == (120, 3, 250, 700) and rest == {}
    lines = filtersim.cli(a, base=s).split('\n')
    assert 'set dyn_notch_min_hz = 120' in lines and 'set dyn_notch_count = 3' in lines


def test_the_dynamic_notch_off_on_a_2khz_loop_of_2026_6():
    # Betaflight 2026.6.0-6.2 never run the dynamic notch on an exact 2 kHz PID loop (1.0f / (500 * 1e-6f) under its
    # 2000 Hz minimum; fixed after 6.2): the simulator drew one that did not run (its log has FFT_FREQ all 0)
    rev = [('Firmware revision', 'Betaflight 2026.6.2 (e0b7bb01b) STM32F411')]
    si = [('looptime', '125'), ('dyn_notch_count', '1'), ('dyn_notch_min_hz', '100'), ('dyn_notch_max_hz', '600'),
          ('dyn_notch_q', '500')]
    s = filtersim.settings_from_header(rev + si + [('pid_process_denom', '4')])
    assert s['dyn_count'] == 1 and filtersim.dyn_notch_at(s) is None  # set, not running
    assert np.allclose(np.abs(filtersim.chain(s)['gyro_notch']), np.abs(filtersim.chain(dict(s, dyn_count=0))
                                                                        ['gyro_notch']))
    # the advice's pid_process_denom 2, a 4 kHz loop, runs it: Apply shows it back
    assert filtersim.dyn_notch_at(filtersim.apply_set(s, {'pid_process_denom': 2})[0]) is not None
    later = [('Firmware revision', 'Betaflight 2026.6.3 (x) STM32F411')]
    assert filtersim.dyn_notch_at(filtersim.settings_from_header(later + si + [('pid_process_denom', '4')]))


def test_the_notches_at_the_low_throttle_line_too():
    # an RPM minimum governs where the motors run slowest: on the hover line (246 Hz, an aosmini) a raise to
    # 165 Hz changed nothing to see; the low-throttle line (its 143 Hz) carries the gyro's notches a second time
    s = dict(LOG_S, rpm_base=246.0, rpm_low=143.0, rpm_min=100, rpm_fade=50, rpm_weights=(100, 100, 100))
    c, r = filtersim.chain(s), filtersim.chain(dict(s, rpm_min=165))
    assert r['gyro_notch_delay_ms'] == pytest.approx(c['gyro_notch_delay_ms'])  # the hover as it was
    assert r['gyro_notch_lo_delay_ms'] < c['gyro_notch_lo_delay_ms'] - 0.3
    assert np.allclose(c['gyro_notch_lo'], filtersim.chain(dict(s, rpm_base=143.0))['gyro_notch'])
    assert c['gyro_delay_lo_ms'] == pytest.approx(c['gyro_lpf_delay_ms'] + c['gyro_notch_lo_delay_ms'])
    assert filtersim.chain(dict(s, rpm_low=0))['gyro_notch_lo'] is None


def test_a_static_notch_advice_applied_to_the_simulator():
    # the advisor's static_notch_costly: a static notch with its own delay over 2 ms, off or made narrower. Its
    # names went to the CLI text only, the simulator's notch, its curve and its delay left as the log had them
    log = dict(LOG_S, gyro_notch1=(115, 6), gyro_notch2=(200, 100), dterm_notch=(260, 160))
    s, rest = filtersim.apply_set(log, {'gyro_notch1_hz': 0})
    assert s['gyro_notch1'] == (0, 6) and s['gyro_notch2'] == (200, 100) and rest == {}
    s, rest = filtersim.apply_set(log, {'gyro_notch1_cutoff': 100, 'dterm_notch_hz': 300, 'dterm_notch_cutoff': 200})
    assert s['gyro_notch1'] == (115, 100) and s['dterm_notch'] == (300, 200) and rest == {}
    assert log['gyro_notch1'] == (115, 6)  # a copy
    # the CLI text then writes them from the simulator, against the log
    lines = filtersim.cli(s, base=log).split('\n')
    assert 'set gyro_notch1_cutoff = 100' in lines and 'set dterm_notch_hz = 300' in lines


def test_the_cli_against_the_log_turns_the_slider_off_and_writes_the_rpm_filter():
    # a lowpass changed from the log's: Betaflight's filter slider off, or the configurator computes it again from
    # the slider; the RPM filter written once changed, and what the
    # simulator has no field for (an applied advice) after it
    s = dict(LOG_S, gyro_lpf1=(0, 0), gyro_lpf1_max=0, rpm_q=1000)
    lines = filtersim.cli(s, base=LOG_S, extra={'rpm_filter_min_hz': 145}).split('\n')
    assert lines.index('set simplified_gyro_filter = OFF') < lines.index('set gyro_lpf1_static_hz = 0')
    # only what differs from the log: nothing copied that the Filters tab's fields do not show
    assert 'set gyro_lpf1_type = PT1' not in lines and not [x for x in lines if 'gyro_lpf2' in x or 'notch' in x]
    assert filtersim.changes(s, LOG_S, {'rpm_filter_min_hz': 145}, {'simplified_gyro_filter': '1'})[:3] == [
        ('Gyro Lowpass', 'simplified_gyro_filter', 'ON', 'OFF'), ('Gyro Lowpass', 'gyro_lpf1_static_hz', 250, 0),
        ('Gyro Lowpass', 'gyro_lpf1_dyn_min_hz', 250, 0)]
    assert 'set simplified_dterm_filter = OFF' not in lines
    assert 'set rpm_filter_q = 1000' in lines and 'set rpm_filter_harmonics = 3' not in lines
    assert lines[-2:] == ['set rpm_filter_min_hz = 145', 'save']
    same = filtersim.cli(LOG_S, base=LOG_S).split('\n')
    assert not [x for x in same if 'simplified' in x or 'rpm_filter' in x]
    # the advisor's blackbox values are lookups, strings: no field here, written as they come, any release's name
    # the advisor's blackbox values are lookups, strings: fields of their own (not simulated), written as they come in
    # the log's own setting (4.3+ blackbox_sample_rate, before it blackbox_p_ratio)
    log = dict(LOG_S, **filtersim.cli_settings({'Firmware revision': 'Betaflight 2026.6.2 (x) STM32F411',
                                                'P interval': '1', 'blackbox_high_resolution': '1'}))
    assert (log['bb_rate'], log['bb_rate_name'], log['bb_hires'], log['motor_poles']) == (
        '1/1', 'blackbox_sample_rate', 'ON', 14)
    s, rest = filtersim.apply_set(log, {'blackbox_sample_rate': '1/2', 'blackbox_high_resolution': 'OFF'})
    assert (s['bb_rate'], s['bb_hires'], rest) == ('1/2', 'OFF', {})
    lines = filtersim.cli(s, base=log, release='4.3.0').split('\n')
    assert lines[-4:] == ['# Blackbox', 'set blackbox_sample_rate = 1/2', 'set blackbox_high_resolution = OFF', 'save']
    old = dict(LOG_S, **filtersim.cli_settings({'Firmware revision': 'Betaflight 4.2.9 (x) STM32F7X2',
                                                'blackbox_p_ratio': '16'}))
    s, _ = filtersim.apply_set(old, {'blackbox_p_ratio': 32})
    assert 'set blackbox_p_ratio = 32' in filtersim.cli(s, base=old, release='4.2.0').split('\n')
    assert 'set simplified_dterm_filter = OFF' in filtersim.cli(dict(LOG_S, dterm_lpf1_max=0), base=LOG_S)


def test_a_dynamic_lowpass_runs_from_its_minimum_to_its_maximum():
    # Betaflight 4.3+ (dterm_lpf1_dyn_hz min,max; min 0: the static filter) and 4.2 (dterm_lowpass_dyn_hz): the
    # cutoff follows the throttle from min at none to max at full, whatever the expo; the static Hz is not used then
    si = [('looptime', '125'), ('dterm_lpf1_type', '0'), ('dterm_lpf1_static_hz', '75'),
          ('dterm_lpf1_dyn_hz', '75,150'), ('dterm_lpf2_type', '0'), ('dterm_lpf2_static_hz', '150'),
          ('gyro_lpf1_type', '0'), ('gyro_lpf1_static_hz', '0'), ('gyro_lpf1_dyn_hz', '0,500'),
          ('gyro_lpf2_type', '0'), ('gyro_lpf2_static_hz', '500')]
    s = filtersim.settings_from_header(si)
    assert s['dterm_lpf1'] == (1, 75) and s['dterm_lpf1_max'] == 150
    assert s['gyro_lpf1'] == (0, 0) and s['gyro_lpf1_max'] == 0
    s42 = filtersim.settings_from_header([('looptime', '125'), ('dterm_lowpass_type', '0'),
                                          ('dterm_lowpass_hz', '340'), ('dterm_lowpass_dyn_hz', '140,340')])
    assert s42['dterm_lpf1'] == (1, 140) and s42['dterm_lpf1_max'] == 340
    c = filtersim.chain(s, nfft=4096)
    pt1 = lambda hz: filtersim.lpf_response(1, hz, 8000, 4096)  # noqa: E731
    assert np.allclose(c['dterm_lpf'], pt1(75) * pt1(150))
    assert np.allclose(c['dterm_lpf_hi'], pt1(150) * pt1(150))
    assert c['dterm_lpf_delay_ms'] > c['dterm_lpf_hi_delay_ms'] > 0
    assert c['gyro_lpf_hi'] is None
    # the fourth row: the step through it at no throttle, and at full where the lowpass is dynamic
    r = filtersim.time_rows(s, 'step')['lpf']
    s_hi = dict(s, dterm_lpf1=(1, 150))
    assert np.allclose(r['dterm_hi'], filtersim.time_rows(s_hi, 'step')['lpf']['dterm']) and r['gyro_hi'] is None


def test_the_header_names_every_firmware_gives_its_filters():
    # Betaflight 4.0-4.2 name the D-term types dterm_filter_type / dterm_filter2_type (read as PT1 whatever they
    # said); INAV its own (gyro_lpf_hz/type, dterm_lpf_hz/type, dterm_lpf2_*), with LULU (4), no linear filter
    bf42 = filtersim.settings_from_header([('looptime', '125'), ('dterm_filter_type', '1'), ('dterm_lowpass_hz', '100'),
                                           ('dterm_filter2_type', '0'), ('dterm_lowpass2_hz', '200')])
    assert bf42['dterm_lpf1'] == (2, 100) and bf42['dterm_lpf2'] == (1, 200)
    inav = filtersim.settings_from_header([('looptime', '1000'), ('gyro_lpf_hz', '60'), ('gyro_lpf_type', '1'),
                                           ('dterm_lpf_hz', '110'), ('dterm_lpf_type', '2'), ('dterm_lpf2_hz', '0'),
                                           ('dterm_lpf2_type', '0')])
    assert inav['fs'] == 1000 and inav['gyro_lpf1'] == (2, 60) and inav['dterm_lpf1'] == (3, 110)
    assert inav['dterm_lpf2'] == (0, 0)
    lulu = filtersim.settings_from_header([('looptime', '125'), ('dterm_lpf_hz', '80'), ('dterm_lpf_type', '4')])
    assert lulu['dterm_lpf1'] == (0, 0)
    # the 4.3+ curve's expo, for the cutoffs between the two ends
    assert filtersim.settings_from_header([('dterm_lpf1_dyn_hz', '75,150'), ('dterm_lpf1_dyn_expo', '7')])[
        'dterm_lpf1_expo'] == 7
    # INAV's RPM filter (rpm_gyro_*, the 7.0 log: on, 1 harmonic, Q 500): read as Betaflight's 3 harmonics; off it
    # has none
    rpm = [('rpm_gyro_filter_enabled', '1'), ('rpm_gyro_harmonics', '1'), ('rpm_gyro_min_hz', '100'),
           ('rpm_gyro_q', '500')]
    s = filtersim.settings_from_header(rpm)
    assert s['rpm_harmonics'] == 1 and s['rpm_q'] == 500
    off = filtersim.settings_from_header([('rpm_gyro_filter_enabled', '0')] + rpm[1:])
    assert off['rpm_harmonics'] == 0


@pytest.mark.parametrize('version, gyro, dterm', [('4.1.7', 0, 0), ('4.2.11', 0, 5), ('4.3.2', 5, 5), ('4.4.3', 5, 5),
                                                  ('4.5.1', 5, 5), ('2026.6.2', 5, 5)])
def test_a_dynamic_lowpass_whose_curve_the_log_leaves_out(version, gyro, dterm):
    # Betaflight up to 4.4 does not log the curve's expo: its default then (gyro.c, pid.c), 0 where the release has
    # none. Read as 0 on 4.2-4.4, the D-term lowpass stood at its minimum and the phase margin came out 2-5 deg low
    lpf1 = 'lowpass' if version < '4.3' else 'lpf1'
    si = [('Firmware revision', f'Betaflight {version} (abc) STM32F7X2'),
          (f'gyro_{lpf1}_dyn_hz', '250,500'), (f'dterm_{lpf1}_dyn_hz', '75,150')]
    s = filtersim.settings_from_header(si)
    assert (s['gyro_lpf1_expo'], s['dterm_lpf1_expo']) == (gyro, dterm)
    if dterm:
        assert filtersim.dyn_cutoff(0.32, 75, 150, s['dterm_lpf1_expo']) == pytest.approx(107.2, abs=0.1)
    logged = filtersim.settings_from_header(si + [('dterm_lpf1_dyn_expo', '0')])
    assert logged['dterm_lpf1_expo'] == 0, 'what the log says goes first'


@pytest.mark.parametrize('kind', [1, 2, 3, 4])
def test_a_dynamic_lowpass_on_a_logged_signal_follows_the_throttle(kind):
    # Betaflight moves the cutoff with the throttle it logs as setpoint[3] (0..1000): quantized to 1/100, at most
    # every 5 ms, the filter's state kept; without a throttle the simulator stays at the minimum
    fs, n = 2000.0, 4000
    x = np.random.default_rng(kind).standard_normal(n)
    s = dict(fs=8000, gyro_lpf1=(kind, 100), gyro_lpf1_max=400, gyro_lpf1_expo=5, gyro_lpf2=(0, 0),
             gyro_notch1=(0, 0), gyro_notch2=(0, 0), dterm_lpf1=(0, 0), dterm_lpf2=(0, 0), dterm_notch=(0, 0))
    lo, hi = filtersim.apply_lpf(x, kind, 100, fs), filtersim.apply_lpf(x, kind, 400, fs)
    run = lambda thr: filtersim.test_chain(x, s, 'gyroADC', fs, thr)  # noqa: E731
    assert np.allclose(filtersim.test_chain(x, s, 'gyroADC', fs), lo)
    assert np.allclose(run(np.zeros(n)), lo) and np.allclose(run(np.ones(n)), hi)
    step = np.r_[np.zeros(n // 2), np.ones(n - n // 2)]
    y = run(step)
    assert np.allclose(y[:n // 2], lo[:n // 2])
    assert np.allclose(y[n // 2 + 200:], hi[n // 2 + 200:], atol=1e-6)  # its state from the slower filter fades
    # a change within 5 ms of the last (the first cutoff is set at sample 0) waits for them: 10 samples at 2 kHz
    early = run(np.r_[np.zeros(3), np.ones(n - 3)])
    assert np.allclose(early[:10], lo[:10]) and not np.allclose(early[10:20], lo[10:20])


def test_the_configurators_filter_slider_switched_on_sets_the_lowpasses_as_it_does():
    # an advice could switch the slider and the user could not. ON sets the chain's lowpasses as the slider
    # does: the log's where its slider was on, else Betaflight's defaults x the multiplier (simplified_tuning.c: gyro
    # LPF 1 250-500 Hz, LPF 2 500; D-term 75-150, 150), one that is off left off
    log = dict(LOG_S, slider_gyro='OFF', slider_gyro_mult=120, slider_dterm='ON', slider_dterm_mult=100)
    s = dict(log, gyro_lpf1=(1, 180), gyro_lpf2=(0, 0))
    on = filtersim.slider_on(s, log, 'gyro')
    assert on['gyro_lpf1'] == (1, 300) and on['gyro_lpf1_max'] == 600 and on['gyro_lpf2'] == (0, 0)
    d = filtersim.slider_on(dict(log, dterm_lpf1=(1, 90)), log, 'dterm')
    assert filtersim.lowpasses(d, 'dterm') == filtersim.lowpasses(log, 'dterm')  # the log's: its slider was on
    lines = filtersim.cli(dict(on, slider_gyro='ON', slider_dterm='ON'), base=log).split('\n')
    assert lines.index('set simplified_gyro_filter = ON') < lines.index('set gyro_lpf1_dyn_min_hz = 300')
    assert 'simplified_dterm_filter' not in ' '.join(lines)  # as the log has it
    assert filtersim.cli_settings({'simplified_gyro_filter_multiplier': '80'})['slider_gyro_mult'] == 80


def test_a_lowpass_turned_on_by_an_advice_takes_the_logs_type():
    # "gyro_lpf2_static_hz 500" means "PT1 500 Hz" (its text): with no type given, the log's (PT1 where it was off);
    # over a PT2 typed in the simulator it read as applied
    log = dict(LOG_S, gyro_lpf2=(0, 0))
    s, rest = filtersim.apply_set(dict(log, gyro_lpf2=(3, 500)), {'gyro_lpf2_static_hz': 500}, log)
    assert s['gyro_lpf2'] == (1, 500) and rest == {}
    s, _ = filtersim.apply_set(log, {'gyro_lpf2_static_hz': 500, 'gyro_lpf2_type': 'PT2'}, log)
    assert s['gyro_lpf2'] == (3, 500)  # a type given: that one
    pt2 = dict(LOG_S, gyro_lpf2=(3, 400))
    assert filtersim.apply_set(pt2, {'gyro_lpf2_static_hz': 500}, pt2)[0]['gyro_lpf2'] == (3, 500)  # the log's PT2


def test_the_blackbox_fields_left_out_read_from_the_mask_of_each_release():
    # the header has one fields_disabled_mask; its bits name blackbox_disable_* by the release's FlightLogFieldSelect_e:
    # 2025.12 put attitude after gyro, so bit 8 is acc before it and attitude from it
    h44 = {'Firmware revision': 'Betaflight 4.4.2 (x) STM32F405', 'fields_disabled_mask': str(1 << 8 | 1 << 11)}
    h25 = {'Firmware revision': 'Betaflight 2025.12.1 (x) STM32F405', 'fields_disabled_mask': str(1 << 8 | 1 << 15)}
    assert filtersim.cli_settings(h44)['bb_off'] == ('acc', 'gps')
    assert filtersim.cli_settings(h25)['bb_off'] == ('attitude', 'servos')
    assert 'rpm' in filtersim.cli_settings(dict(h44, **{'Firmware revision': 'Betaflight 4.5.1 (x)'}))['bb_flags']
    old = filtersim.cli_settings({'Firmware revision': 'Betaflight 4.2.9 (x)', 'fields_disabled_mask': '0'})
    assert old['bb_flags'] is None and old['bb_off'] is None  # no blackbox_disable_* before 4.3
    assert filtersim.cli_settings({'Firmware revision': 'Betaflight 4.4.2 (x)'})['bb_off'] is None  # no mask


def test_the_advisors_settings_beside_the_filters_each_a_field_and_a_cli_line():
    # the engine's Apply sets the PID master (prop wash), bidirectional DShot, the RPM weights and the blackbox's
    # fields left out: each held by the simulator (nothing for Copy CLI alone), written against the log's
    h = {'Firmware revision': 'Betaflight 2025.12.1 (x) STM32F405', 'fields_disabled_mask': '0', 'dshot_bidir': '0',
         'simplified_master_multiplier': '100', 'simplified_pids_mode': '2', 'rpm_filter_weights': '100,100,80'}
    log = dict(LOG_S, **filtersim.cli_settings(h), rpm_weights=(100.0, 100.0, 80.0))
    assert (log['dshot_bidir'], log['master'], log['pids_mode'], log['has_weights']) == ('OFF', 100, 2, True)
    s, rest = filtersim.apply_set(log, {'simplified_master_multiplier': 120, 'dshot_bidir': 'ON',
                                        'rpm_filter_weights': '100,100,100', 'blackbox_disable_gps': 'ON',
                                        'blackbox_disable_acc': 'ON'})
    assert rest == {} and (s['master'], s['dshot_bidir'], s['rpm_weights']) == (120, 'ON', (100.0, 100.0, 100.0))
    assert s['bb_off'] == ('acc', 'gps')  # in the bits' order
    lines = filtersim.cli(s, base=log).split('\n')
    for line in ('set rpm_filter_weights = 100,100,100', 'set dshot_bidir = ON', 'set blackbox_disable_acc = ON',
                 'set blackbox_disable_gps = ON', 'set simplified_master_multiplier = 120'):
        assert line in lines, line
    # the PIDs follow the master only once the sliders are applied again
    assert lines[lines.index('set simplified_master_multiplier = 120') + 1] == 'simplified_tuning apply'
    assert 'simplified_tuning apply' not in filtersim.cli(dict(s, master=100), base=log)
    # without the motors' telemetry the RPM filter does nothing: no RPM notch in the chain
    assert filtersim.rpm_stages(log) == [] and len(filtersim.rpm_stages(s)) == 3


def test_a_filters_response_is_computed_once(monkeypatch):
    # the chain is made again at every step of a Filters field (twice: the fields' and the log's), and transformed
    # every lowpass and notch anew, 18 transforms a time, though one filter changed; a response is kept by what it
    # was made from, and read-only
    filtersim.chain(LOG_S)  # whatever this one needs is made
    calls = []
    freqz = filtersim.freqz_n
    monkeypatch.setattr(filtersim, 'freqz_n', lambda *a: calls.append(1) or freqz(*a))
    a = filtersim.chain(LOG_S)
    assert not calls
    b = filtersim.chain(dict(LOG_S, gyro_lpf2=(1, 510)))  # one field stepped: its response alone
    assert len(calls) == 1
    for k in ('f', 'gyro_notch', 'dterm_lpf', 'gyro_notch_ph', 'dterm_notch_ph'):
        assert np.array_equal(a[k], b[k], equal_nan=True)
    assert not np.array_equal(a['gyro_lpf'], b['gyro_lpf'])
    H = filtersim.lpf_response(1, 250, 8000, 4096)
    assert H is filtersim.lpf_response(1, 250, 8000, 4096) and not H.flags.writeable
    assert not filtersim.notch_response(0, 0, 8000, 4096).flags.writeable  # a filter that is off too


def test_the_chain_is_the_same_with_its_responses_kept():
    # as each response was made on its own (Octave's freqz from two transforms of length 2N)
    def response(ba, n, fs):
        return np.ones(n, dtype=complex) if ba is None else filtersim.freqz_n(*ba, n, fs)[0]

    assert np.array_equal(filtersim.lpf_response(2, 180.0, 8000, 4096),
                          response(filtersim._lpf(2, 180.0, 8000), 4096, 8000))
    assert np.array_equal(filtersim.notch_response(300, 200, 4000, 2048),
                          response(filtersim._notch(300, 200, 4000), 2048, 4000))
    assert np.array_equal(filtersim.notch_response_q(400, 500, 8000, 4096),
                          response(filtersim.bf_filters('notch', 400, 8000, 5.0), 4096, 8000))
    c = filtersim.chain(LOG_S)
    assert np.array_equal(c['f'], filtersim.freqz_n([1.0], [1.0], 4096, LOG_S['fs'])[1])
