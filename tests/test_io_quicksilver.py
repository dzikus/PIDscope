"""QuickSilver JSON ("QUIC download" of the BossHobby Configurator) turned into the decoder's CSV and a header, as
PSquicJson2csv does, then read like any Betaflight section."""
import json
import math

import numpy as np
import pytest

from pidscope.io import load_log, quicksilver


def qs_log(tmp_path, n=50):
    fields = ['loop', 'time', 'pid_p_term', 'pid_i_term', 'pid_d_term', 'rx', 'setpoint', 'gyro_filter', 'gyro_raw',
              'accel_raw', 'motor', 'cpu_load', 'debug']
    entries = []
    for k in range(n):
        entries.append([k, 1000 * k + 7, [1000, -2000, 3000], [10, 20, 30], [-5, 0, 5], [100, 200, 300, 400],
                        [1000, 2000, 3000, 500], [1000 * math.radians(10), 0, 1000 * math.radians(30)],
                        [1, 2, 3], [0, 0, 1000], [100, 200, 300, 1000], 55, [1, 2, 3, 4]])
    p = tmp_path / 'QUIC_001.json'
    p.write_text(json.dumps(dict(looptime=250, blackbox_rate=4, fields=fields, entries=entries)))
    return p


def test_to_csv(tmp_path):
    hdr, csv = quicksilver.to_csv(qs_log(tmp_path), tmp_path)
    lines = open(csv).read().splitlines()
    assert len(lines) == 51
    row = lines[2].split(',')
    assert row[:3] == ['1', '1007', '1']  # %.6g, PID terms / 1000
    h = open(hdr).read().splitlines()
    assert 'H looptime:250' in h and h[-1] == 'H debug_mode:0'


def test_the_time_written_whole_late_in_a_flight(tmp_path):
    # %.6g kept 6 digits of the time: 150 s after boot every 250 us step read 0, the flight "no data", and from 10 s
    # on the steps read 200 or 300 us (a 4 kHz log at 3.3 or 5 kHz)
    p = qs_log(tmp_path, n=200)
    d = json.loads(p.read_text())
    for k, e in enumerate(d['entries']):
        e[0], e[1] = 6_000_000 + k, 150_000_000 + 250 * k
    p.write_text(json.dumps(d))
    (L,) = load_log(p)
    assert L.lograte == 4.0 and (np.diff(L.tta) == 250).all()
    assert L.T['loopIteration'][1] == 6_000_001


def test_load_log_reads_a_json(tmp_path):
    (L,) = load_log(qs_log(tmp_path))
    assert L.fw_type == 'QuickSilver' and L.lograte == 1.0  # 1000 us apart
    assert L.T['gyroADC_0_'][0] == pytest.approx(10, abs=1e-4)
    assert L.T['gyroADC_2_'][0] == pytest.approx(-30, abs=1e-4)  # yaw negated
    assert L.T['setpoint_0_'][0] == pytest.approx(math.degrees(1), rel=1e-5)
    assert L.T['setpoint_3_'][0] == pytest.approx(500)  # 0..1 -> 0..1000
    assert np.allclose(L.T['motor_0_'], 10) and np.allclose(L.T['motor_3_'], 100)  # 0..1 -> percent
    assert np.allclose(L.T['axisP_1_'], -2)


def test_the_configurators_own_export(tmp_path):
    # the Configurator's "quic" download (src/store/blackbox.ts since 2022-11) lists its fields as objects
    # {name, title, scale, axis, unit} and names the PID terms pid_pterm/_iterm/_dterm; plain names and pid_p_term
    # were a hand-made sample's: every field of a real export went unread (all zeros)
    plain = json.loads(qs_log(tmp_path).read_text())
    names = dict(pid_p_term='pid_pterm', pid_i_term='pid_iterm', pid_d_term='pid_dterm')
    scale = dict(loop=1, time=1, cpu_load=1, debug=1)
    fields = [dict(name=names.get(f, f), title=f.title(), scale=scale.get(f, 1000), unit='none')
              for f in plain['fields']]
    p = tmp_path / 'QUIC_Tinyhawk_20260101_file_1.json'
    p.write_text(json.dumps(dict(field_flags=8191, looptime=250, blackbox_rate=4, start=0, size=123, fields=fields,
                                 entries=plain['entries'])))
    (L,) = load_log(p)
    assert L.T['gyroADC_0_'][0] == pytest.approx(10, abs=1e-4)
    assert L.T['setpoint_0_'][0] == pytest.approx(math.degrees(1), rel=1e-5)
    assert np.allclose(L.T['axisP_1_'], -2) and np.allclose(L.T['axisI_2_'], 0.03)
    assert np.allclose(L.T['motor_3_'], 100)
