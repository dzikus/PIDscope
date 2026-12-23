"""Chirp identification (PSidentifyChirp and its parts), ported from PIDscope's tests/test_PSidentifyChirp.m,
test_PStrustBand.m, test_PSchirpWindows.m and test_PSestimateFreqResponse.m: a Betaflight loop run sample by sample
against a known plant, driven by a sweep, so the identified plant is checked against algebra."""
import numpy as np
import pytest

from pidscope.chirp import identify, trust, windows
from pidscope.core import freqresp
from pidscope.io import params

FS = 2000
KP, KI, KD = 45 * 0.032029, 60 * 0.244381, 20 * 0.000529


def pt1k(fc, fs=FS):
    return (1 / fs) / (1 / (2 * np.pi * fc) + 1 / fs)


K_PLANT = pt1k(60 * 1.553773974)  # pt2 at 60 Hz, as PSbfFilters builds it
K_DTERM = pt1k(80)
G_PLANT = 0.5


def loop(sp, noise=None):
    """The BF rate loop against two PT1 sections, gyro read before the plant integrates this iteration."""
    n = len(sp)
    Ts = 1 / FS
    y, uP, uI, uD = (np.zeros(n) for _ in range(4))
    sd = sd_prev = Iacc = s1 = s2 = y_next = 0.0
    for k in range(n):
        y[k] = y_next + (noise[k] if noise is not None else 0.0)
        e = sp[k] - y[k]
        Iacc += KI * Ts * e
        sd += K_DTERM * (y[k] - sd)
        uP[k] = KP * e
        uI[k] = Iacc
        uD[k] = -KD * (sd - sd_prev) / Ts
        sd_prev = sd
        s1 += K_PLANT * (G_PLANT * (uP[k] + uI[k] + uD[k]) - s1)
        s2 += K_PLANT * (s1 - s2)
        y_next = s2
    return y, uP, uI, uD


SI = [('rollPID', '45,60,20'), ('ff_weight', '0,0,0'), ('d_max', '0,0,0'), ('looptime', '500'),
      ('pid_process_denom', '1'), ('dterm_lpf1_type', '0'), ('dterm_lpf1_static_hz', '80'),
      ('dterm_lpf2_type', '0'), ('dterm_lpf2_static_hz', '0'), ('dterm_notch_hz', '0'),
      ('dterm_notch_cutoff', '0'), ('chirp_time_seconds', '20'), ('pidsum_limit', '800'),
      ('pidsum_limit_yaw', '600')]


def table(sinarg, sp, y, uP, uI, uD):
    n = len(sp)
    return {'debug_0_': np.round(sinarg * 5000), 'gyroADC_0_': y, 'setpoint_0_': sp,
            'setpoint_3_': np.full(n, 1500.0), 'axisP_0_': uP, 'axisI_0_': uI, 'axisD_0_': uD,
            'axisF_0_': np.zeros(n)}


@pytest.fixture(scope='module')
def linear():
    """A real 0.5 -> 400 Hz linear sweep of 20 s with 1 s of hover each side."""
    Tc, pad = 20, 2000
    Nc = Tc * FS
    f0, f1 = 0.5, 400
    tt = np.arange(Nc) / FS
    ph = 2 * np.pi * (f0 * tt + (f1 - f0) / (2 * Tc) * tt ** 2)
    sinarg = np.zeros(Nc + 2 * pad)
    sinarg[pad:pad + Nc] = np.mod(ph, 2 * np.pi)
    sp = np.zeros(Nc + 2 * pad)
    sp[pad:pad + Nc] = 200 * np.sin(ph)
    return table(sinarg, sp, *loop(sp))


def bfsweeps(runs, f0, f1, Tc, seed=7):
    """Betaflight's sweep f0*(f1/f0)^(t/Tc), held runs[k] seconds each, 2 s of hover around every run, with
    0.5 deg/s of gyro noise so that unexcited bins lose their coherence."""
    pad = 2 * FS
    beta = (f1 / f0) ** (1 / Tc)
    sinarg, sp = [np.zeros(pad)], [np.zeros(pad)]
    for r in runs:
        tt = np.arange(round(r * FS)) / FS
        ph = 2 * np.pi * f0 * (beta ** tt - 1) / np.log(beta)
        sinarg += [np.mod(ph, 2 * np.pi), np.zeros(pad)]
        sp += [200 * np.cos(ph), np.zeros(pad)]
    sinarg, sp = np.concatenate(sinarg), np.concatenate(sp)
    noise = 0.5 * np.random.default_rng(seed).standard_normal(len(sp))
    return table(sinarg, sp, *loop(sp, noise))


def all_true(T):
    return np.ones(len(T['debug_0_']), dtype=bool)


def test_plant_matches_the_simulation(linear):
    id_ = identify.identify_chirp(linear, SI, FS, all_true(linear), 0)
    assert id_.ok
    zinv = np.exp(-2j * np.pi * id_.freq / FS)
    H = K_PLANT / (1 - (1 - K_PLANT) * zinv)
    exact = G_PLANT * H ** 2 * zinv
    band = (id_.freq > 10) & (id_.freq < 200)
    err = np.abs(id_.G_plant[band] - exact[band]) / np.abs(exact[band])
    assert err.max() < 0.02, f'plant off by {100 * err.max():.1f}% at worst'


def test_no_debug_column():
    id_ = identify.identify_chirp({'gyroADC_0_': np.zeros(100)}, SI, FS, np.ones(100, bool), 0)
    assert not id_.ok and 'debug' in id_.msg.lower() and id_.freq is None


def test_no_chirp_flown(linear):
    T = dict(linear, debug_0_=np.zeros_like(linear['debug_0_']))
    id_ = identify.identify_chirp(T, SI, FS, all_true(T), 0)
    assert not id_.ok and 'chirp' in id_.msg.lower()


@pytest.mark.parametrize('name', ['a gyro axis', 'motor Hz x10', 'an angle that wraps', 'counts of 0..10000'])
def test_another_debug_mode_is_not_a_chirp(linear, name):
    # any debug mode but CHIRP: 61 of 147 ordinary flights had an axis measured from it, plots and margins with it
    n = len(linear['debug_0_'])
    rng = np.random.default_rng(5)
    walk = np.cumsum(rng.standard_normal(n))
    other = {'a gyro axis': 900 * np.sin(2 * np.pi * 4 * np.arange(n) / FS) + 20 * rng.standard_normal(n),
             'motor Hz x10': 2300 + 2 * walk,
             'an angle that wraps': np.mod(40 * walk + 32768, 65536) - 32768,
             'counts of 0..10000': np.where(np.arange(n) % 700 < 350, 5168, 10000)}[name]
    T = dict(linear, debug_0_=np.round(other))
    id_ = identify.identify_chirp(T, SI, FS, all_true(T), 0)
    assert not id_.ok and 'no chirp' in id_.msg.lower() and id_.freq is None, id_.msg


def test_a_chirp_logged_slowly_or_with_a_broken_frame_is_one():
    # a 400 Hz sweep logged at 1 kHz moves over a third of a turn a frame at its top; a corrupt frame can hold anything
    T = bfsweeps([20], 0.5, 400, 20)
    raw = T['debug_0_'][::2].copy()
    raw[len(raw) // 2] = -28971
    assert windows.is_phase(raw)
    assert not windows.is_phase(np.zeros(5000)) and not windows.is_phase(raw[:0])


def test_tracking_without_pid_terms(linear):
    T = {k: v for k, v in linear.items() if not k.startswith('axis')}
    id_ = identify.identify_chirp(T, SI, FS, all_true(T), 0)
    assert id_.ok and id_.G_track is not None
    assert id_.G_plant is None and id_.axisD is None


def test_band_never_wider_than_either_estimate(linear):
    id_ = identify.identify_chirp(linear, SI, FS, all_true(linear), 0)
    assert id_.fTrust <= trust.trust_band(id_.freq, id_.C_track)
    assert id_.fTrust <= trust.trust_band(id_.freq, id_.C_uw)
    assert id_.fTrust > 50


def test_window_and_header_land_in_the_result(linear):
    id_ = identify.identify_chirp(linear, SI, FS, all_true(linear), 0)
    assert 19 < id_.durSec < 20.2
    assert id_.nSeg > 8 and id_.fTrust > 50
    assert id_.pidsumLimit == 800 and id_.gains['P'] == 45 and id_.FsPid == 2000
    assert id_.chirpTime == 20 and id_.satFrac == 0 and id_.thrStd == 0


SI2 = SI + [('chirp_frequency_start_deci_hz', '15'), ('chirp_frequency_end_deci_hz', '6000')]


def test_complete_run_beats_a_louder_stopped_one():
    T = bfsweeps([8, 20], 1.5, 600, 20)
    w = windows.chirp_windows(T['debug_0_'], T['gyroADC_0_'], None, None, FS, SI2, 0)
    assert len(w) == 2 and w[0]['gyroVar'] > w[1]['gyroVar'], 'the stopped run must be the louder one'
    id_ = identify.identify_chirp(T, SI2, FS, all_true(T), 0)
    assert id_.i0 == w[1]['i0']
    assert id_.fTrust > 100


def test_stopped_sweep_band_ends_at_its_reach():
    T = bfsweeps([8], 1.5, 600, 20)
    id_ = identify.identify_chirp(T, SI2, FS, all_true(T), 0)
    assert abs(id_.fReached - 1.5 * 400 ** 0.4) < 0.2
    assert id_.fTrust <= id_.fReached
    assert abs(id_.fStart - 1.5) < 1e-12


def test_below_the_start_the_plant_is_an_integrator(linear):
    si = SI + [('chirp_frequency_start_deci_hz', '50'), ('chirp_frequency_end_deci_hz', '6000')]
    T = bfsweeps([20], 5, 600, 20)
    id_ = identify.identify_chirp(T, si, FS, all_true(T), 0)
    assert abs(id_.fTrustLo - 6.25) < 1e-12
    assert id_.fTrust > 100
    f = id_.freq
    j1 = np.argmax(f >= id_.fTrustLo)
    lo = (f > 0) & (f < id_.fTrustLo)
    r = np.abs(id_.G_plant[lo]) * f[lo] / (np.abs(id_.G_plant[j1]) * f[j1])
    assert np.max(np.abs(r - 1)) < 1e-9
    ph = -np.pi / 2 + (np.angle(id_.G_plant[j1]) + np.pi / 2) * f[lo] / f[j1]
    assert np.max(np.abs(np.angle(id_.G_plant[lo]) - ph)) < 1e-9
    # a 0.2 Hz start leaves every bin above 0 Hz as measured
    id0 = identify.identify_chirp(linear, SI, FS, all_true(linear), 0)
    si3 = SI + [('chirp_frequency_start_deci_hz', '2'), ('chirp_frequency_end_deci_hz', '4000')]
    id3 = identify.identify_chirp(linear, si3, FS, all_true(linear), 0)
    assert np.array_equal(id3.G_plant[1:], id0.G_plant[1:])


# PStrustBand

def test_trust_band_runs():
    f = np.arange(0, 101, 1.0)
    C = np.ones_like(f)
    assert trust.trust_band(f, C) == 100
    C[50:53] = 0.5  # 3 bins lost: not a run of 5
    assert trust.trust_band(f, C) == 100
    C[60:65] = 0.5  # 5 in a row from 60 Hz: the band ends one bin before
    assert trust.trust_band(f, C) == 59
    C = np.ones_like(f)
    C[:2] = 0.1  # under 2 Hz is never judged
    assert trust.trust_band(f, C) == 100
    C = np.full_like(f, 0.1)
    assert trust.trust_band(f, C) == 2  # the band never ends before the second bin... at 2 Hz judged lost
    assert trust.trust_band(f, C, f_lo=10) == 10


# PSestimateFreqResponse

def test_freq_response_of_a_gain_and_delay():
    rng = np.random.default_rng(3)
    u = rng.standard_normal(20 * FS)
    y = 2.0 * np.r_[np.zeros(4), u[:-4]]
    G, C, f, n = freqresp.estimate(u, y, FS)
    band = (f > 5) & (f < 500)
    assert np.allclose(np.abs(G[band]), 2, rtol=0.02)
    assert np.allclose(np.angle(G[band] * np.exp(2j * np.pi * f[band] * 4 / FS)), 0, atol=0.05)
    assert np.all(C[band] > 0.95)
    assert n == int((len(u) - round(2.5 * FS)) // (round(2.5 * FS) - round(0.9 * round(2.5 * FS)))) + 1


def test_freq_response_pools_windows():
    rng = np.random.default_rng(4)
    u1, u2 = rng.standard_normal(6 * FS), 3 * rng.standard_normal(6 * FS)
    G, C, f, n = freqresp.estimate([u1, u2], [u1 * 1.5, u2 * 1.5], FS)
    assert np.allclose(np.abs(G[1:-1]), 1.5, rtol=1e-6)
    G0, C0, f0, n0 = freqresp.estimate(np.zeros(100), np.zeros(100), FS)
    assert n0 == 0 and not G0.any() and len(f0) == round(2.5 * FS) // 2 + 1


# header parameters

def test_filter_params_and_gains():
    fp = params.filter_params(SI)
    assert fp['pid_rate_hz'] == 2000 and fp['gyro_rate_hz'] == 2000 and fp['dterm_lpf1_hz'] == 80
    si = [('gyro_lowpass_hz', '100'), ('gyro_notch_hz', '200,0'), ('looptime', '125'), ('pid_process_denom', '2')]
    fp = params.filter_params(si)
    assert fp['gyro_lpf1_hz'] == 100 and fp['gyro_notch1_hz'] == 200 and fp['pid_rate_hz'] == 4000
    g = params.pid_gains([('pitchPID', '46,90,38'), ('feedforward_weight', '120,130,0'), ('d_max', '30,40,0')], 1)
    assert (g['P'], g['I'], g['D'], g['F'], g['dMax']) == (46, 90, 38, 130, 40)
    g = params.pid_gains([('ff_weight', '1,2')], 2)
    assert (g['P'], g['F'], g['dMax']) == (0, 0, 0)
    # strsplit collapses repeated commas, as for the header's colons
    assert params.filter_params([('gyro_notch_hz', '200,,150')])['gyro_notch2_hz'] == 150
    assert params.pid_gains([('rollPID', '45,,80,30')], 0)['D'] == 30


def test_a_chirp_flown_with_adrc_gets_no_pid_tune(linear):
    # Betaflight PR #15400's ADRC (pid_type 1) logs its own parameters in rollPID/pitchPID/yawPID: the plant still
    # measures right (the PID sum is the mixer's input), the PID loop built from those fields is nonsense
    from pidscope.autotune import gates

    id_ = identify.identify_chirp(linear, SI + [('pid_type', '1')], FS, all_true(linear), 0)
    ok, msgs, _ = gates.autotune_gates(id_)
    assert not ok and 'ADRC' in msgs[0]
    assert gates.autotune_gates(identify.identify_chirp(linear, SI + [('pid_type', '0')], FS, all_true(linear), 0))[0]


@pytest.mark.parametrize('n,fs', [(160000, 8000), (40001, 2000), (12345, 4000), (7, 1000)])
def test_the_rotating_filter_in_one_pass_is_the_same_to_the_bit(n, fs):
    # PSrotFiltFilt filters the signal turned by the chirp's phase and by its mirror: with real coefficients the
    # second is the first's conjugate, and half their sum the real part of the first turned back
    from pidscope.chirp import rotfilt

    rng = np.random.default_rng(n)
    s = rng.standard_normal(n).cumsum()
    arg = np.cumsum(2 * np.pi * np.linspace(0.5, 400, n) / fs)
    b, a = rotfilt.butter2_tustin(2 * np.pi * 10, np.sqrt(3) / 2, 1 / fs)
    p = np.exp(1j * arg)
    yR = rotfilt.octave_filtfilt(b, a, s * p)
    yQ = rotfilt.octave_filtfilt(b, a, s * np.conj(p))
    assert np.array_equal(yQ, np.conj(yR))
    two = np.real((yR * np.conj(p) + yQ * p) * 0.5)  # as the Octave function writes it
    assert np.array_equal(rotfilt.rot_filt_filt(s, arg, fs), two)


def test_the_rotating_filter_runs_the_filter_once(monkeypatch):
    from pidscope.chirp import rotfilt

    calls = []
    filt = rotfilt.octave_filtfilt
    monkeypatch.setattr(rotfilt, 'octave_filtfilt', lambda *a: calls.append(1) or filt(*a))
    rotfilt.rot_filt_filt(np.sin(np.arange(4000) / 30), np.arange(4000) / 10, 2000)
    assert len(calls) == 1
