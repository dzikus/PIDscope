"""pidscope analyze: PSanalyze's contract (flights, step, autotune) as JSON, from the command line."""
import json

import numpy as np

from pidscope import cli
from pidscope.io.flight import ready

from test_chirp import FS, SI2, bfsweeps


def chirp_flight():
    T = bfsweeps([20], 1.5, 600, 20)
    n = len(T['debug_0_'])
    T = dict(T, loopIteration=np.arange(n, dtype=float), time_us_=np.arange(n) * 1e6 / FS + 5e6)
    # pitch and yaw held still, as in a roll-only run
    rng = np.random.default_rng(2)
    for a in (1, 2):
        T[f'setpoint_{a}_'] = np.zeros(n)
        T[f'gyroADC_{a}_'] = 0.5 * rng.standard_normal(n)
        for t in 'PIDF':
            T[f'axis{t}_{a}_'] = np.zeros(n)
    si = [('Firmware revision', 'Betaflight 2026.6.2 (x) STM32F7X2'), ('debug_mode', '96')] + SI2
    return ready(T, si, name='btfl_001.01.csv')


def test_a_header_only_session(tmp_path, monkeypatch, capsys):
    # a log section with its header and no data (4inch/4.5.0_old/btfl_002.bbl): analyze answered "index -1 is out
    # of bounds for axis 0 with size 0"; the window says "no data: the header only, ..."
    from test_io_flight import SI, bf_table

    from pidscope.io import flight

    empty = flight.ready(bf_table(n=0), SI, name='btfl_002.01.csv')
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [empty])
    cli.main(['analyze', str(tmp_path / 'btfl_002.bbl'), '--analyses', 'flights,step'])
    out = json.loads(capsys.readouterr().out)
    assert 'no data: the header only' in out['error'] and 'btfl_002.01.csv' in out['error']
    # beside a flight with data: listed, its number kept, the other one analysed
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [empty, chirp_flight()])
    cli.main(['analyze', str(tmp_path / 'btfl_002.bbl'), '--analyses', 'flights,step', '--flight', '2'])
    out = json.loads(capsys.readouterr().out)
    assert out['error'] == '' and out['flights'][0]['durSec'] == 0 and len(out['step']) == 3
    cli.main(['analyze', str(tmp_path / 'btfl_002.bbl'), '--analyses', 'step', '--flight', '1'])
    assert 'no data: the header only' in json.loads(capsys.readouterr().out)['error']
    # one frame (blackbox-library's normal.bfl): no log rate to analyse with, no data either
    one = flight.ready(bf_table(n=1), SI, name='normal.01.csv')
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [one])
    cli.main(['analyze', str(tmp_path / 'normal.bfl'), '--analyses', 'flights,step'])
    assert 'no data' in json.loads(capsys.readouterr().out)['error']


def test_analyze_json(tmp_path, monkeypatch, capsys):
    L = chirp_flight()
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [L])
    rc = cli.main(['analyze', str(tmp_path / 'btfl_001.bbl'), '--analyses', 'flights,step,autotune'])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out['error'] == ''
    assert out['flights'][0]['name'] == 'btfl_001.01.csv' and out['flights'][0]['lograte'] == 2.0
    assert [s['axis'] for s in out['step']] == ['Roll', 'Pitch', 'Yaw']
    at = out['autotune']
    roll = at['axes'][0]
    assert roll['axis'] == 'Roll' and roll['gateOk'] and roll['fTrust'] > 60
    assert roll['tune']['ok'] and set(roll['tune']['gains']) == {'P', 'I', 'D', 'F'}
    assert roll['tune']['pm'] >= 42 - 1e-6
    # pitch and yaw were never swept: refused with the gate's reason
    assert not at['axes'][1]['gateOk'] and at['axes'][1]['msg']
    assert 'set p_roll = ' in at['cli']


def test_a_tune_from_ordinary_flying(tmp_path, monkeypatch, capsys):
    from test_plant import flight, integrator_plant

    from pidscope import plant

    L = flight()
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [L])
    g = plant.GRID[plant.GRID > 0]

    def fake_predict(fl, ml_root=None, model=None, k=1, freq=None):
        assert freq is not None and np.allclose(freq, g)
        axes = [dict(axis=a, use='measured', learned={'k': 300, 'tau_ms': 2, 'Tm_ms': 15}, measured=None,
                     plant=integrator_plant(g)) for a in ('roll', 'pitch')]
        axes.append(dict(axis='yaw', use='learned', learned={'k': 90, 'tau_ms': 2, 'Tm_ms': 15}, measured=None,
                         plant={'k_from': None, 'lag_from': 'erpm', 'refused': 'yaw not measurable in this flight'}))
        return dict(axes=axes)

    monkeypatch.setattr(plant, 'predict', fake_predict)
    rc = cli.main(['analyze', str(tmp_path / 'btfl_001.bbl'), '--analyses', 'plant'])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['error'] == ''
    pl = out['plant']
    assert [a['axis'] for a in pl['axes']] == ['Roll', 'Pitch', 'Yaw']
    roll = pl['axes'][0]
    assert roll['use'] == 'measured' and roll['tune']['ok'] and roll['tune']['pm'] >= 47 - 1e-6
    assert not pl['axes'][2]['tune']['ok'] and 'yaw not measurable' in pl['axes'][2]['tune']['reason']
    assert 'set p_roll = ' in pl['cli'] and '# Yaw refused: yaw not measurable' in pl['cli']


def test_the_advice_analysis(tmp_path, monkeypatch, capsys):
    from test_plant import flight

    from pidscope import plant

    L = flight()
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [L, L])
    seen = []

    def fake_advise(fl, ml_root=None, k=1):
        seen.append(k)
        return dict(fw='Betaflight', clean=True, findings=[dict(check='rpm_q_raise', propose='rpm_filter_q 1000')])

    monkeypatch.setattr(plant, 'advise', fake_advise)
    rc = cli.main(['analyze', str(tmp_path / 'btfl_001.bbl'), '--analyses', 'advice', '--flight', '2'])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out['error'] == '' and seen == [2]  # the flight's place in its log, as the model numbers it
    assert out['advice']['findings'][0]['check'] == 'rpm_q_raise'


def test_a_log_that_will_not_load(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, 'load_log', lambda path, **kw: [])
    rc = cli.main(['analyze', str(tmp_path / 'x.bbl')])
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and 'no flight' in out['error']


def test_the_packaged_program_opens_the_window_unless_given_a_command(monkeypatch):
    # double-clicked (no arguments) or handed logs by the file manager: the window; a subcommand: the CLI
    seen = []
    monkeypatch.setattr(cli, 'main', lambda argv=None: seen.append(argv) or 0)
    assert cli.app_main([]) == 0
    cli.app_main(['/logs/btfl_001.bbl', '/logs/btfl_002.bbl'])
    cli.app_main(['analyze', 'x.bbl', '--analyses', 'flights'])
    cli.app_main(['--help'])
    assert seen == [['gui'], ['gui', '/logs/btfl_001.bbl', '/logs/btfl_002.bbl'],
                    ['analyze', 'x.bbl', '--analyses', 'flights'], ['--help']]


def test_the_smoke_test_runs_from_the_cli(monkeypatch):
    # `pidscope smoke LOG [SHOTS]`: the window's smoke test inside a packaged build too
    from pidscope.gui import smoke

    seen = []
    monkeypatch.setattr(smoke, 'main', lambda log, shots=None: seen.append((log, shots)) or 3)
    assert cli.app_main(['smoke', 'x.bbl', '/tmp/shots']) == 3
    assert cli.main(['smoke', 'y.bbl']) == 3
    assert seen == [('x.bbl', '/tmp/shots'), ('y.bbl', None)]


def test_an_analysis_that_does_not_exist_says_so(tmp_path, monkeypatch, capsys):
    # a slip in --analyses (stpe for step) answered with every field empty, no error and exit code 0
    monkeypatch.setattr(cli, 'load_log', lambda log: [chirp_flight()])
    out = cli.analyze('x.bbl', analyses=('flights', 'stpe'))
    assert 'stpe' in out['error'] and 'step' in out['error'] and out['flights'] is None
    assert cli.main(['analyze', 'x.bbl', '--analyses', 'stpe']) == 1
    assert 'stpe' in json.loads(capsys.readouterr().out)['error']
    assert cli.analyze('x.bbl', analyses=('flights',))['error'] == ''


def test_an_error_names_what_went_wrong(monkeypatch):
    # a column missing from the log answered error "'axisRate_0_'": the key alone, not that it was a KeyError
    def no_column(log):
        raise KeyError('axisRate_0_')

    monkeypatch.setattr(cli, 'load_log', no_column)
    assert cli.analyze('x.bbl')['error'] == "KeyError: 'axisRate_0_'"
    monkeypatch.setattr(cli, 'load_log', lambda log: [])
    assert cli.analyze('x.bbl')['error'] == 'no flight could be read from x.bbl'  # what the program says itself
