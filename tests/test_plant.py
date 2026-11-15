"""pidscope-ml's plant model and filter advisor fed from a pidscope-py Flight, through pidscope-engine: the flight
written as the model reads it (flight_<k>.mat, flight_<k>_vbat.mat, unfilt_<k>.mat, summary.json)."""
import json
import os

import numpy as np
import pytest
from scipy.io import loadmat

from pidscope import plant
from pidscope.io.flight import ready

SI = [('Firmware revision', 'Betaflight 2026.6.2 (8b4e2b2) STM32F7X2'), ('rollPID', '23,29,24'),
      ('pitchPID', '23,27,25'), ('yawPID', '45,80,0'), ('d_max', '30,32,0'), ('feedforward_weight', '120,130,100'),
      ('debug_mode', '6'), ('looptime', '125')]


def flight(n=12000):
    t = np.arange(n) * 500.0 + 1e6
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': t, 'vbatLatest_V_': np.full(n, 16.4),
         'amperageLatest_A_': np.full(n, 3.0), 'rssi': np.zeros(n)}
    for a in range(3):
        for c in ('gyroADC', 'setpoint', 'axisP', 'axisI', 'axisD', 'axisF', 'rcCommand'):
            T[f'{c}_{a}_'] = np.sin(np.arange(n) / (5 + a)) * 100
    T['setpoint_3_'] = np.full(n, 400.0)
    T['rcCommand_3_'] = np.full(n, 1400.0)
    for m in range(4):
        T[f'motor_{m}_'] = np.full(n, 800.0)
        T[f'eRPM_{m}_'] = np.full(n, 30000.0)
    return ready(T, SI, name='btfl_001.01.csv')


def test_written_as_the_model_reads_it(tmp_path):
    L = flight()
    path = plant.write_analysis(L, tmp_path, 1)
    assert os.path.basename(path) == 'flight_1.mat'
    d = loadmat(path)
    keys = {k for k in d if not k.startswith('__')}
    # the kept columns (setpoint, gyro, PID terms, motors, rcCommand, debug, eRPM) and the time
    assert 'tta_us' in keys and 'gyroADC_0_' in keys and 'eRPM_3_' in keys and 'debug_0_' in keys
    # single precision columns, as Octave's single(); the time stays double
    assert d['gyroADC_0_'].dtype == np.float32 and d['gyroADC_0_'].shape == (12000, 1)
    assert d['tta_us'].dtype == np.float64 and d['tta_us'][1, 0] == 500
    assert np.array_equal(d['motor_0_'].ravel(), np.float32(L.T['motor_0_']))
    # the model was trained, and the advisor's thresholds set, on Octave's motor percent (x / 2000): that is what
    # they are given, whatever the window shows from motorOutput
    T = {k: v.copy() for k, v in L.T.items()}
    T['motor_0_'] = np.full(len(L.tta), 1102.5)
    Lm = ready(T | {'time_us_': L.tta + 1e6}, SI + [('motorOutput', '158,2047')], name='btfl_001.01.csv')
    assert np.allclose(Lm.T['motor_0_'], 50)
    d = loadmat(plant.write_analysis(Lm, tmp_path / 'm', 1))
    assert np.allclose(d['motor_0_'], 1102.5 / 20)
    v = loadmat(str(tmp_path / 'flight_1_vbat.mat'))
    assert v['vbatLatest_V_'].dtype == np.float32 and v['amperageLatest_A_'][0, 0] == 3
    s = json.load(open(tmp_path / 'summary.json'))
    fl = s['flights'][0]
    assert fl['lograte'] == 2.0 and fl['fwType'] == 'Betaflight' and fl['rollPIDF'] == '23,29,24,30,120'
    # jsonencode writes the N x 2 header cell column by column: every name, then every value
    st = fl['setup']
    assert dict(zip(st[:len(st) // 2], st[len(st) // 2:]))['rollPID'] == '23,29,24'
    # and on Octave's log rate, rounded to 0.1 kHz: the window reads the rate as written (a 4-inch's 2.02 kHz),
    # which put the advisor's filter chain, run at the header's nominal loop, 1 % off the logged gyro's peaks: its
    # prediction untrusted, the RPM Q 1000 it holds back proposed again
    L.lograte = 2.0202
    plant.write_analysis(L, tmp_path / 'r', 1)
    assert json.load(open(tmp_path / 'r' / 'summary.json'))['flights'][0]['lograte'] == 2.0


def test_a_later_flight_carries_its_firmware_in_the_first_entry(tmp_path):
    # pidscope-ml's fw_code reads the firmware off the FIRST flight of summary.json: flight 3 alone must not leave
    # empty entries ahead of it
    plant.write_analysis(flight(), tmp_path, 3)
    fl = json.load(open(tmp_path / 'summary.json'))['flights']
    assert len(fl) == 3 and all(f['fwType'] == 'Betaflight' and f['fwMajor'] == 2026 for f in fl)


def test_files_for_the_model_alone_are_written_uncompressed(tmp_path, monkeypatch):
    # the advisor's and the model's files live as long as one call: zlib on a whole flight took 1.2 s of the
    # Filters tab's 3.5; the same numbers either way
    L = flight()
    a = loadmat(plant.write_analysis(L, tmp_path / 'z', 1))
    b = loadmat(plant.write_analysis(L, tmp_path / 'raw', 1, compress=False))
    assert all(np.array_equal(a[k], b[k]) for k in a if not k.startswith('__'))
    assert os.path.getsize(tmp_path / 'raw' / 'flight_1.mat') > os.path.getsize(tmp_path / 'z' / 'flight_1.mat')
    seen = []
    real = plant.write_analysis
    monkeypatch.setattr(plant, 'write_analysis', lambda *a, **k: seen.append(k.get('compress', True)) or real(*a, **k))
    monkeypatch.setenv('PIDSCOPE_ENGINE', str(fake_engine(tmp_path)))
    plant.advise(L)
    assert seen == [False]


def test_exclude_marker(tmp_path):
    plant.write_analysis(flight(), tmp_path, 1, exclude='gyro turned 45 deg')
    assert json.load(open(tmp_path / 'exclude.json')) == {'reason': 'gyro turned 45 deg'}


def test_without_the_engine_the_model_and_the_advisor_say_why(monkeypatch):
    # nothing of pidscope-ml runs from its source here: without pidscope-engine both say so, and a call raises it
    monkeypatch.delenv('PIDSCOPE_ENGINE', raising=False)
    monkeypatch.setattr(plant.sys, 'frozen', False, raising=False)
    for ok, why in (plant.available(), plant.advice_available()):
        assert not ok and 'pidscope-engine not found' in why
    with pytest.raises(RuntimeError, match='pidscope-engine not found'):
        plant.advise(flight())
    plant.preload()  # the window's preload passes over it


def test_a_packaged_build_finds_the_engine_beside_it(tmp_path, monkeypatch):
    # a release carries pidscope-ml as pidscope-engine/ beside the program, not its source in the bundle;
    # PIDSCOPE_ENGINE names another (a source checkout's)
    monkeypatch.delenv('PIDSCOPE_ENGINE', raising=False)
    exe = tmp_path / 'pidscope-engine' / ('pidscope-engine' + ('.exe' if os.name == 'nt' else ''))
    exe.parent.mkdir()
    exe.write_text('')
    monkeypatch.setattr(plant.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(plant.sys, 'executable', str(tmp_path / 'pidscope'))
    assert plant.engine_exe() == str(exe)
    monkeypatch.setattr(plant.sys, 'executable', str(tmp_path / 'elsewhere' / 'pidscope'))
    assert plant.engine_exe() is None
    monkeypatch.setattr(plant.sys, 'frozen', False)
    monkeypatch.setenv('PIDSCOPE_ENGINE', str(exe))
    assert plant.engine_exe() == str(exe)
    monkeypatch.delenv('PIDSCOPE_ENGINE')
    assert plant.engine_exe() is None


def integrator_plant(freq, k=300.0, tau=0.002, Tm=0.015):
    """A plant dict as the model returns it, on the given grid (no DC): integrator, delay, motor lag."""
    s = 2j * np.pi * freq
    G = k * np.exp(-s * tau) / (s * (1 + s * Tm))
    return {'k_from': 'measured', 'lag_from': 'erpm', 'lag_note': '', 'tune_wcp_max_ratio': 1.5,
            'tune_pm_margin_deg': 5, 'freq': freq.tolist(), 'mag': np.abs(G).tolist(), 'phase': np.angle(G).tolist()}


def test_an_estimated_plant_becomes_a_search_input():
    L = flight()
    grid = plant.GRID[plant.GRID > 0]
    p = integrator_plant(grid)
    id_ = plant.plant_id(L, 0, p)
    assert id_.ok and id_.freq[0] == 0
    assert np.allclose(id_.G_plant[1:], np.array(p['mag']) * np.exp(1j * np.array(p['phase'])))
    assert id_.gains['P'] == 23 and id_.FsPid == 8000 and id_.fp['gyro_rate_hz'] == 8000


def test_a_tune_from_an_estimated_plant_keeps_its_rule():
    L = flight()
    grid = plant.GRID[plant.GRID > 0]
    r = plant.tune_axis(L, 0, integrator_plant(grid), 'EXPERT')
    assert r['ok'] and r['pm'] >= 47 - 1e-6  # the expert 42 plus the plant's 5
    assert r['wcp'] <= 1.5 * r['wcp0'] + 1e-9
    assert r['k_from'] == 'measured' and r['lag_from'] == 'erpm'
    refused = plant.tune_axis(L, 2, {'k_from': None, 'lag_from': 'erpm', 'refused': 'yaw not measurable'}, 'EXPERT')
    assert not refused['ok'] and refused['reason'] == 'yaw not measurable'
    # flown with ADRC (pid_type 1): the model's plant is right, the flown PID gains it would scale are not gains
    L.setup_info = L.setup_info + [('pid_type', '1')]
    adrc = plant.tune_axis(L, 0, integrator_plant(grid), 'EXPERT')
    assert not adrc['ok'] and 'ADRC' in adrc['reason'] and adrc['gains'] is None


REF = os.environ.get('PIDSCOPE_PLANT_REF')


def plant_rows():
    if not (REF and plant.engine_exe()):
        return []
    return [line.rstrip('\n').split('\t') for line in open(os.path.join(REF, 'plant_sample.tsv'))]


@pytest.mark.parity
@pytest.mark.parametrize('row', plant_rows(), ids=lambda r: r[0])
def test_prediction_matches_the_octave_analysis(row):
    """The model's answer from the Python flight against its answer from the Octave analysis files of the same log.
    PIDSCOPE_PLANT_REF holds plant_sample.tsv: id, log, analysis dir; PIDSCOPE_ENGINE the engine."""
    from pidscope.io import load_log

    rid, log, adir = row
    flights = load_log(log)
    for k, L in enumerate(flights, 1):
        ref_path = os.path.join(adir, f'flight_{k}.mat')
        if not os.path.exists(ref_path):
            continue
        want = plant.predict_file(ref_path)
        # not every analysed log has its voltage file; the input has the voltage exactly when the reference does
        # and the flights known bad (exclude.json) carry the same marker
        ex = os.path.join(adir, 'exclude.json')
        got = plant.predict(L, k=k, vbat=os.path.exists(os.path.join(adir, f'flight_{k}_vbat.mat')),
                            exclude=json.load(open(ex)).get('reason', 'excluded') if os.path.exists(ex) else None)
        for a, b in zip(got['axes'], want['axes']):
            assert a['axis'] == b['axis'] and a['use'] == b['use'], (a['axis'], a['use'], b['use'])
            for part in ('learned', 'measured'):
                assert (a[part] is None) == (b[part] is None), part
                if a[part]:
                    for key in ('k', 'tau_ms', 'Tm_ms'):
                        assert a[part][key] == pytest.approx(b[part][key], rel=1e-3, abs=0.02), (a['axis'], part, key)
            pa, pb = a.get('plant') or {}, b.get('plant') or {}
            assert pa.get('k_from') == pb.get('k_from') and pa.get('lag_from') == pb.get('lag_from')
            if 'mag' in pa and 'mag' in pb:
                assert np.allclose(pa['mag'], pb['mag'], rtol=1e-3)


def test_the_advice_runs_on_the_written_flight(tmp_path, monkeypatch):
    # the advisor reads the same files as the model; the stand-in engine says what it was given
    monkeypatch.setenv('PIDSCOPE_ENGINE', str(fake_engine(tmp_path)))
    ok, why = plant.advice_available()
    assert ok, why
    out = plant.advise(flight(), k=2, prop_in=5.0)
    assert out['name'] == 'flight_2.mat' and out['fw'] == 'Betaflight' and 'file' not in out
    assert out['prop_in'] == 5.0
    assert {'tta_us', 'gyroADC_0_', 'eRPM_3_', 'setpoint_0_'} <= set(out['has'])


def _with_unfilt():
    L = flight()
    for a in range(3):
        L.T[f'gyroUnfilt_{a}_'] = L.T[f'gyroADC_{a}_'] * 2 + a
    return L


def test_the_advisor_is_given_the_unfiltered_gyro(tmp_path, monkeypatch):
    # the advisor predicts from the unfiltered gyro what a filter change would let through and holds back one that
    # would (a 4-inch: RPM Q 1000 let the motor line through); it reads it from unfilt_<k>.mat beside the flight, so
    # flight_<k>.mat stays as the model reads it
    L = _with_unfilt()
    path = plant.write_analysis(L, tmp_path / 'a', 2, unfilt=True)
    d = loadmat(os.path.join(os.path.dirname(path), 'unfilt_2.mat'))
    for a in range(3):
        u = d[f'gyroUnfilt_{a}_']
        assert u.dtype == np.float32 and u.shape == (len(L.tta), 1)
        assert np.allclose(u.ravel(), L.T[f'gyroUnfilt_{a}_'])
    assert 'gyroUnfilt_0_' not in loadmat(path)
    # the advisor's own run writes it; a log without it gets no side file and the advice of before
    monkeypatch.setenv('PIDSCOPE_ENGINE', str(fake_engine(tmp_path)))
    assert 'unfilt_1.mat' in plant.advise(L)['beside']
    assert 'unfilt_1.mat' not in plant.advise(flight())['beside']


@pytest.mark.parity
@pytest.mark.parametrize('row', plant_rows(), ids=lambda r: r[0])
def test_the_advice_matches_the_octave_analysis(row):
    """The advisor's answer from the Python flight against its answer from the Octave analysis files of the same
    log."""
    from pidscope.io import load_log

    rid, log, adir = row
    for k, L in enumerate(load_log(log), 1):
        ref_path = os.path.join(adir, f'flight_{k}.mat')
        if not os.path.exists(ref_path):
            continue
        want = plant._engine().call('advise', path=ref_path)
        got = plant.advise(L, k=k)
        want.pop('file', None)
        gf, wf = got.get('findings', []), want.get('findings', [])  # none at all for a log not from Betaflight
        assert [f['check'] for f in gf] == [f['check'] for f in wf]
        assert [f.get('propose') for f in gf] == [f.get('propose') for f in wf]
        assert got.get('skip') == want.get('skip') and got.get('clean') == want.get('clean')
        for key in ('hover_s', 'hover_thr'):
            assert got.get(key) == pytest.approx(want.get(key), abs=0.011), key
        for key, v in (want.get('delay') or {}).items():
            assert got['delay'][key] == pytest.approx(v, abs=0.002), key


def test_the_model_plant_carries_the_throttle_flown():
    # a dynamic D-term lowpass on the model's path: at the median throttle in the air
    L = flight()
    L.T['setpoint_3_'][:2000] = 0.0  # on the ground first
    g = plant.GRID[plant.GRID > 0]
    id_ = plant.plant_id(L, 0, dict(freq=g, mag=np.ones(len(g)), phase=np.zeros(len(g))))
    assert id_.fp['throttle'] == pytest.approx(0.4)


def fake_engine(tmp_path):
    """pidscope-engine's serve protocol: a JSON request a line on stdin, a reply a line on stdout."""
    import sys

    p = tmp_path / 'pidscope-engine'
    p.write_text(f'#!{sys.executable}\n' + '''import json, os, sys
from scipy.io import loadmat
print('a line some module printed', flush=True)
for line in sys.stdin:
    q = json.loads(line)
    if q['op'] == 'die':
        sys.exit(3)
    if q['op'] == 'version':
        r = {'id': q['id'], 'ok': True, 'result': {'protocol': 1}}
    elif q['op'] in ('advise', 'predict'):
        d = os.path.dirname(q['path'])
        sm = json.load(open(os.path.join(d, 'summary.json')))
        r = {'id': q['id'], 'ok': True, 'result': {'op': q['op'], 'path': q.get('path'), 'freq': q.get('freq'),
             'nan': float('nan'), 'pid': os.getpid(), 'beside': sorted(os.listdir(d)), 'file': q['path'],
             'name': os.path.basename(q['path']), 'fw': sm['flights'][0]['fwType'], 'prop_in': q.get('prop_in'),
             'has': sorted(k for k in loadmat(q['path']) if not k.startswith('__'))}}
    elif q['op'] == 'boom':
        r = {'id': q['id'], 'ok': False, 'error': 'IndexError: index 9 is out of bounds'}
    else:
        r = {'id': q['id'], 'ok': False, 'error': 'ValueError: unknown op ' + repr(q['op'])}
    print(json.dumps(r), flush=True)
''')
    p.chmod(0o755)
    return p


def test_the_model_and_the_advisor_through_the_engine(tmp_path, monkeypatch):
    # a release carries pidscope-ml's model and advisor as a program of their own (pidscope-engine, compiled,
    # beside the application), so they need not go out as source with a GPL program: one process for the session,
    # a JSON request a line, the flight written as for the modules; the modules are not imported then
    import math

    monkeypatch.setenv('PIDSCOPE_ENGINE', str(fake_engine(tmp_path)))
    assert plant.available() == (True, '') and plant.advice_available() == (True, '')
    a = plant.advise(_with_unfilt(), k=2)
    assert a['op'] == 'advise' and a['path'].endswith('flight_2.mat') and math.isnan(a['nan'])
    assert {'flight_2.mat', 'unfilt_2.mat', 'summary.json'} <= set(a['beside'])
    p = plant.predict(flight(), freq=np.array([0.4, 0.8]))
    assert p['op'] == 'predict' and p['freq'] == [0.4, 0.8] and p['pid'] == a['pid']  # the same process
    # what the modules raise as ValueError (the log cannot give it: the window says why) is a ValueError from the
    # engine too; the packaged app's Filters tab counted the advisor's as a fault, a source checkout's not
    with pytest.raises(ValueError, match='^unknown op'):
        plant._engine().call('nonsense')
    with pytest.raises(RuntimeError, match='IndexError: index 9'):
        plant._engine().call('boom')
    assert plant.advise(flight())['pid'] == a['pid']  # a refused request leaves the process running
    with pytest.raises(RuntimeError, match='stopped'):
        plant._engine().call('die')
    assert plant.advise(flight())['pid'] != a['pid']  # a process that died is started again
    plant.close_engine()
