"""What the Autotune view shows, without Qt: per axis the measurement, gates, verdict, proposal and the two step
curves (as flown, as proposed), plus the headline and the CLI text."""
import numpy as np

from pidscope.autotune import report

from test_cli import chirp_flight


def test_report():
    L = chirp_flight()
    sel = (L.tta > 2e6) & (L.tta < L.tta[-1] - 1e6)
    r = report.build(L, sel, 'EXPERT')
    roll = r['axes'][0]
    assert roll['gateOk'] and roll['result'].ok and roll['result'].pm >= 42 - 1e-6
    assert roll['step_proposed'] is not None
    assert roll['fTrust'] > 60 and roll['plant'] is not None
    assert not r['axes'][1]['gateOk']
    assert 'set p_roll' in r['cli']
    # another preset reuses the measurement: no second identification
    r2 = report.retune(r, 'NORMAL')
    assert r2['axes'][0]['id'] is roll['id'] and r2['axes'][0]['result'].pm >= 60 - 1e-6


def test_every_preset_side_by_side():
    L = chirp_flight()
    sel = (L.tta > 2e6) & (L.tta < L.tta[-1] - 1e6)
    r = report.build(L, sel, 'EXPERT')
    every = report.all_presets(r)
    assert every['EXPERT'] is r
    assert every['CALM']['axes'][0]['result'].pm >= 72.5 - 1e-6 and every['NORMAL']['preset'] == 'NORMAL'


def test_cli_of_gains_typed_by_hand():
    L = chirp_flight()
    sel = (L.tta > 2e6) & (L.tta < L.tta[-1] - 1e6)
    r = report.build(L, sel, 'EXPERT')
    text = report.custom_cli(r['axes'], [dict(P=50, I=70, D=25, F=90), None, None])
    assert 'typed by hand' in text and 'set p_roll = 50' in text and 'set f_roll = 90' in text
    assert '# Pitch refused' in text and text.endswith('save')


def test_report_from_ordinary_flying():
    from pidscope import plant

    from test_plant import flight, integrator_plant

    L = flight()
    g = plant.GRID[plant.GRID > 0]
    seen = {}

    def fake_predict(fl, ml_root=None, model=None, k=1, freq=None):
        seen['k'] = k
        axes = [dict(axis=a, use='measured', learned={'k': 300, 'tau_ms': 2, 'Tm_ms': 15}, measured=None,
                     plant=dict(integrator_plant(g), on_chirp_logs='24/25 safe')) for a in ('roll', 'pitch')]
        axes.append(dict(axis='yaw', use='learned', learned={'k': 90, 'tau_ms': 2, 'Tm_ms': 15}, measured=None,
                         plant={'k_from': None, 'lag_from': 'erpm', 'refused': 'yaw not measurable in this flight'}))
        return dict(axes=axes)

    L.index = 3
    r = report.build_plant(L, 'EXPERT', predict=fake_predict)
    assert seen['k'] == 3 and r['source'] == 'model'
    roll = r['axes'][0]
    assert roll['gateOk'] and roll['result'].ok and roll['result'].pm >= 47 - 1e-6  # the preset + the plant's 5
    assert roll['result'].wcp <= 1.5 * roll['result'].wcp0 + 1e-9
    assert roll['plantInfo']['k_from'] == 'measured' and roll['plantInfo']['on_chirp_logs'] == '24/25 safe'
    assert roll['step_flown'] is not None and roll['step_proposed'] is not None
    assert not r['axes'][2]['gateOk'] and 'yaw not measurable' in r['axes'][2]['msg']
    assert 'phase margin target 47' in r['cli'] and 'ORDINARY FLYING' in r['headline']
    r2 = report.retune(r, 'NORMAL')
    assert r2['source'] == 'model' and r2['axes'][0]['result'].pm >= 65 - 1e-6


def test_a_model_with_no_axes_for_the_firmware_refuses_each():
    # the model answers an INAV log with no axes at all: the report had none, and the Autotune tab, drawing three
    # cards, failed on the first
    from test_plant import flight

    r = report.build_plant(flight(), 'EXPERT', predict=lambda fl, **kw: dict(axes=[]))
    assert len(r['axes']) == 3 and all(not a['gateOk'] and 'no plant' in a['msg'] for a in r['axes'])
    every = report.all_presets(r)
    assert all(len(rep['axes']) == 3 for rep in every.values())


def test_the_model_proposes_no_pid_tune_for_a_log_flown_with_adrc():
    # pid_type 1 (Betaflight PR #15400): the header's PID fields hold ADRC parameters; the model's plants stand, the
    # tune, the clamps and the modelled step built on those fields would not
    from pidscope import plant

    from test_plant import flight, integrator_plant

    L = flight()
    L.setup_info = L.setup_info + [('pid_type', '1')]
    g = plant.GRID[plant.GRID > 0]
    r = report.build_plant(L, 'EXPERT', predict=lambda fl, **kw: dict(
        axes=[dict(axis=a, use='measured', plant=integrator_plant(g)) for a in ('roll', 'pitch', 'yaw')]))
    assert all(not a['gateOk'] and 'ADRC' in a['msg'] and a['step_flown'] is None for a in r['axes'])
    # the headline says why, not "no axis could be estimated": the plant could
    assert 'ADRC' in r['headline'] and not any('could not be' in s for s in r['lines'])


def test_the_chirp_carries_the_throttle_it_was_flown_at():
    # a dynamic D-term lowpass is taken at the throttle the chirp flew (Betaflight's mixer throttle, setpoint[3] / 1000)
    import pytest

    from pidscope.chirp.identify import identify_chirp

    L = chirp_flight()
    L.T['setpoint_3_'] = np.full(len(L.tta), 280.0)
    sel = (L.tta > 2e6) & (L.tta < L.tta[-1] - 1e6)
    id_ = identify_chirp(L.T, L.setup_info, 1000 * L.lograte, sel, 0)
    assert id_.ok and id_.fp['throttle'] == pytest.approx(0.28)
