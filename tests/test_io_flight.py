"""One decoded flight readied for every tool, as PSreadFlight (branch headless-core) and PSload's import loop do it."""
import numpy as np
import pytest

from pidscope.io import flight


def test_smooth_moving_like_the_octave_shim():
    # src/compat/smooth.m: an even span grows by one, the window shrinks at the edges on the clipped side only
    y = np.array([1.0, 2.0, 4.0, 8.0, 16.0, 32.0])
    got = flight.smooth_moving(y, 2)
    want = [np.mean(y[0:2]), np.mean(y[0:3]), np.mean(y[1:4]), np.mean(y[2:5]), np.mean(y[3:6]), np.mean(y[4:6])]
    assert np.allclose(got, want)
    # a span over n is clipped to n (6), then made odd (7): half-width 3
    got = flight.smooth_moving(y, 100)
    assert np.allclose(got[[0, 2, 5]], [np.mean(y[0:4]), np.mean(y[0:6]), np.mean(y[2:6])])
    assert np.allclose(flight.smooth_moving(y, 1), y)


def bf_table(n=400, rate_us=500):
    t = np.arange(n) * rate_us + 1e6
    g = np.sin(np.arange(n) / 7.0) * 100
    T = {'loopIteration': np.arange(n, dtype=float), 'time_us_': t}
    for a in range(3):
        T[f'gyroADC_{a}_'] = g * (a + 1)
        T[f'setpoint_{a}_'] = g * (a + 1) * 0.9
        T[f'axisP_{a}_'] = np.full(n, 1.0 + a)
        T[f'axisI_{a}_'] = np.full(n, 2.0)
        T[f'axisF_{a}_'] = np.full(n, 0.5)
    for a in range(2):
        T[f'axisD_{a}_'] = -np.r_[0, np.diff(g * (a + 1))] * 3.0
    T['setpoint_3_'] = np.full(n, 400.0)
    for m in range(4):
        T[f'motor_{m}_'] = np.full(n, 1000.0)
    return T


SI = [('Firmware revision', 'Betaflight 2026.6.2 (8b4e2b2) STM32F7X2'), ('rollPID', '23,29,24'),
      ('pitchPID', '23,27,25'), ('yawPID', '45,80,0'), ('d_max', '30,32,0'), ('feedforward_weight', '120,130,100'),
      ('debug_mode', '96'), ('gyro_debug_axis', '1')]


@pytest.mark.parametrize('rate_us', [4083, 32283, 375])
def test_the_log_rate_as_the_log_was_written(rate_us):
    # INAV logs written at 245 Hz and 31 Hz, Betaflight's 1/3 of 8 kHz: Octave rounded to 0.1 kHz, which put every
    # frequency of the 245 Hz log 18 % low and left the 31 Hz one at 0 kHz, nothing to compute with
    assert flight.ready(bf_table(rate_us=rate_us), SI).lograte == pytest.approx(1000 / rate_us)


@pytest.mark.parametrize('out, idle, full', [('158,2047', 158, 2047), ('1070,2000', 1070, 2000)])
def test_motor_percent_over_the_range_the_header_gives(out, idle, full):
    # motorOutput: DShot's idle..2047, PWM's minthrottle..maxthrottle. Octave's x / 2000 put DShot's idle at 7.9 %
    # and its top at 102 %, PWM's idle at 53 %
    T = bf_table(n=3)
    T['motor_0_'] = np.array([idle, full, (idle + full) / 2])
    L = flight.ready(T, SI + [('motorOutput', out)])
    assert np.allclose(L.T['motor_0_'], [0, 100, 50]) and L.motor_range == (idle, full)
    assert flight.ready(bf_table(n=3), SI).motor_range is None  # no motorOutput: x / 2000, as before


def test_ready_betaflight():
    L = flight.ready(bf_table(), SI, name='btfl_001.01.csv')
    T = L.T
    assert L.lograte == 2.0  # kHz, from the median sample time
    assert (L.fw_type, L.fw_major, L.fw_minor) == ('Betaflight', 2026, 6)
    assert L.debug_mode == 96 and L.gyro_debug_axis == 1
    assert L.roll_pidf == '23,29,24,30,120' and L.pitch_pidf == '23,27,25,32,130' and L.yaw_pidf == '45,80,0,0,100'
    assert np.allclose(L.tta[:3], [0, 500, 1000])
    assert np.allclose(T['motor_0_'], 50.0)  # percent of 2000
    assert np.allclose(T['piderr_0_'], T['gyroADC_0_'] - T['setpoint_0_'])
    assert np.allclose(T['pidsum_1_'], 2.0 + 2.0 + T['axisD_1_'] + 0.5)
    # yaw has no D: pidsum leaves it out
    assert np.allclose(T['pidsum_2_'], 3.0 + 2.0 + 0.5)
    # the prefiltered D is -diff(gyro) scaled to the logged D: here exactly 3x
    assert np.allclose(T['axisDpf_0_'], T['axisD_0_'])
    for k in range(4):
        assert np.array_equal(T[f'debug_{k}_'], np.zeros(400))


def test_missing_header_fields():
    L = flight.ready(bf_table(), [('Firmware revision', 'Betaflight 4.5.0 (c155f5830) STM32F405')])
    # str2double('') is NaN, a single value, so Octave's fallbacks (6 / GYRO_FILTERED, axis 0) never run for an
    # absent line; NaN matches no debug mode, which is the safe reading
    assert np.isnan(L.debug_mode) and np.isnan(L.gyro_debug_axis)
    # no PID lines: Octave joins the empty gains with the ' , , ' placeholders of d_max and feedforward
    assert (L.roll_pidf, L.pitch_pidf, L.yaw_pidf) == (', , ', ', , ', ', , ')
    # a d_max with fewer than three values fails the split: all zeros
    L = flight.ready(bf_table(), SI[:4] + [('d_max', '30,32')])
    assert L.roll_pidf == '0,0,0,0,0'


def test_duplicate_debug_mode_is_unusable():
    # a header that lists a field twice: the fallback, GYRO_FILTERED after 2025.12 (no GYRO_SCALED), else 6
    si = SI + [('debug_mode', '5'), ('gyro_debug_axis', '2')]
    L = flight.ready(bf_table(), si)
    assert L.debug_mode == 3 and L.gyro_debug_axis == 0
    si[0] = ('Firmware revision', 'Betaflight 4.5.0 (c155f5830) STM32F405')
    assert flight.ready(bf_table(), si).debug_mode == 6


def test_gyro_fallbacks():
    T = bf_table()
    for a in range(3):
        T[f'gyroUnfilt_{a}_'] = T.pop(f'gyroADC_{a}_')
    L = flight.ready(T, SI)
    assert np.array_equal(L.T['gyroADC_0_'], L.T['gyroUnfilt_0_'])
    assert np.array_equal(L.T['gyroPrefilt_2_'], L.T['gyroUnfilt_2_'])


def test_inav_gyro_raw_is_the_prefiltered_gyro():
    # INAV 6.0 on logs its unfiltered gyro as gyroRaw (deg/s before the first lowpass, gyro.c), with no debug mode for
    # it any more: it went unread, no gyro prefilt spectrum or gyro filter delay on INAV
    T = bf_table()
    for a in range(3):
        T[f'gyroRaw_{a}_'] = T[f'gyroADC_{a}_'] * 1.5
        T[f'axisRate_{a}_'] = T.pop(f'setpoint_{a}_')
    L = flight.ready(T, [('Firmware revision', 'INAV 7.0.0 (895a4f31) MATEKH743'), ('debug_mode', '0')])
    assert all(np.array_equal(L.T[f'gyroPrefilt_{a}_'], T[f'gyroRaw_{a}_']) for a in range(3))
    assert np.array_equal(L.T['gyroADC_0_'], T['gyroADC_0_'])


def test_inav_setpoint_and_motors():
    T = bf_table()
    for a in range(3):
        T[f'axisRate_{a}_'] = T.pop(f'setpoint_{a}_')
    T.pop('setpoint_3_')
    T['rcData_3_'] = np.full(400, 1500.0)
    L = flight.ready(T, [('Firmware revision', 'INAV 7.1.2 (40d6db6e) MATEKF405')])
    assert np.array_equal(L.T['setpoint_0_'], L.T['axisRate_0_'])
    assert np.allclose(L.T['setpoint_3_'], 500.0)
    assert np.allclose(L.T['motor_0_'], 0.0)  # (1000 - 1000) / 10


KISS_SI = [('Firmware version', '1.3-RC34c'), ('Firmware revision', '0 '), ('rcRate', '100'),
           ('minthrottle', '1000'), ('maxthrottle', '2000'), ('gyro.scale', '0x30800200')]


def test_kiss_in_the_units_of_the_others():
    # KISS logs gyro in counts with a scale in radians per microsecond (the decoder's Baseflight rule), motors from
    # minthrottle to maxthrottle, and no rates: its sticks cannot be turned into deg/s, so there is no setpoint
    # (taken as stick units it gave a PID error of deg/s minus stick and no step response)
    T = bf_table()
    for a in range(4):
        T.pop(f'setpoint_{a}_')
        T[f'rcCommand_{a}_'] = np.full(400, 1200.0 if a == 3 else 50.0 * a)
    for m in range(4):
        T[f'motor_{m}_'] = np.full(400, 1070.0)
    L = flight.ready(T, KISS_SI)
    per_count = 9.313826e-10 * 1e6 * 180 / np.pi  # 0x30800200 as a float, rad/us to deg/s: 0.0534
    assert np.allclose(L.T['gyroADC_0_'], bf_table()['gyroADC_0_'] * per_count, rtol=1e-5)
    assert np.allclose(L.T['motor_0_'], 7.0)  # (1070 - 1000) / (2000 - 1000), idle not 53 %
    assert np.allclose(L.T['setpoint_3_'], 200.0)  # throttle on Betaflight's 0..1000, as every tool reads it
    assert all(np.isnan(L.T[f'setpoint_{a}_']).all() for a in range(3)) and L.setpoint_missing
    assert np.isnan(L.T['piderr_0_']).all()


def test_old_cleanflight_gyro_data_in_deg_s():
    # Cleanflight of 2015 (propwash's LOG00570.TXT) logs the gyro as gyroData in counts, gyro.scale in deg/s a count
    # (blackbox-tools turns it into Baseflight's rad/us): the gyro read all zeros
    T = bf_table()
    raw = {a: T.pop(f'gyroADC_{a}_') for a in range(3)}
    for a in range(3):
        T[f'gyroData_{a}_'] = raw[a]
    si = [('Firmware type', 'Cleanflight'), ('Firmware revision', 'd72983e'), ('gyro.scale', '0x3d79c190')]
    L = flight.ready(T, si)
    per_count = float(np.array([0x3d79c190], dtype=np.uint32).view(np.float32)[0])  # 0.061: 2000 deg/s full scale
    assert per_count == pytest.approx(2000 / 32800, rel=1e-3)
    assert np.allclose(L.T['gyroADC_1_'], raw[1] * per_count, rtol=1e-6) and L.T['gyroADC_1_'].any()


def test_old_betaflight_setpoint_from_its_rates():
    # Betaflight 3.5 and older log no setpoint: their sticks through the rates in the header (calculateSetpointRate),
    # not stick units as setpoint; throttle on 0..1000
    T = bf_table()
    for a in range(4):
        T.pop(f'setpoint_{a}_')
    T['rcCommand_0_'] = np.full(400, 250.0)
    T['rcCommand_1_'] = np.full(400, 500.0)
    T['rcCommand_2_'] = np.full(400, -500.0)
    T['rcCommand_3_'] = np.full(400, 1600.0)
    si = [('Firmware revision', 'Betaflight 3.4.0 (85f6849) OMNIBUSF4'), ('rc_rates', '100,100,250'),
          ('rc_expo', '0,0,0'), ('rates', '0,70,0')]
    L = flight.ready(T, si)
    assert np.allclose(L.T['setpoint_0_'], 100.0)  # 200 x rate 1.0 x 0.5
    assert np.allclose(L.T['setpoint_1_'], 200 / (1 - 0.7))  # super rate
    assert np.allclose(L.T['setpoint_2_'], -200 * (2.5 + 14.54 * 0.5))  # a rate over 2 grows faster
    assert np.allclose(L.T['setpoint_3_'], 600.0) and not L.setpoint_missing


def test_no_setpoint_at_all():
    T = bf_table()
    for a in range(4):
        T.pop(f'setpoint_{a}_')
    L = flight.ready(T, SI)
    for a in range(4):
        assert np.array_equal(L.T[f'setpoint_{a}_'], np.zeros(400))


def test_rotorflight_servos_fill_motor_slots():
    T = bf_table()
    for m in range(1, 4):
        T.pop(f'motor_{m}_')
    T['servo_0_'] = np.full(400, 1500.0)
    T['servo_1_'] = np.full(400, 1600.0)
    T['rcCommand_4_'] = np.full(400, 77.0)
    L = flight.ready(T, [('Firmware revision', 'Rotorflight 2.1.0 (x) F7')])
    assert L.rf_motor_count == 1
    assert np.allclose(L.T['motor_1_'], 50.0) and np.allclose(L.T['motor_2_'], 60.0)
    assert np.allclose(L.T['setpoint_3_'], 77.0)
    # the main motor is logged 0..1000 (motorOutput x 1000): 1000 is 100 %, not 50
    assert np.allclose(L.T['motor_0_'], 100.0)


def test_an_axis_without_setpoint_gets_a_zero_error():
    # Octave builds piderr inside try/catch: an axis whose setpoint is missing gets zeros, the flight still loads
    T = bf_table()
    T.pop('setpoint_1_')
    L = flight.ready(T, SI)
    assert np.array_equal(L.T['piderr_1_'], np.zeros(400))
    assert np.allclose(L.T['piderr_0_'], T['gyroADC_0_'] - T['setpoint_0_'])


@pytest.mark.parametrize('n', [1, 2])
def test_tiny_flight_does_not_crash(n):
    T = {k: v[:n] for k, v in bf_table().items()}
    flight.ready(T, SI)


def test_a_flight_leaves_out_the_columns_no_tool_reads(tmp_path):
    # acceleration, altitude, navigation and the flags are read by no tool: a fifth of a Betaflight flight's memory,
    # half of an INAV one's (309 MB of a 46 MB log). Left out of the flight; every_column brings them back. A column
    # the list does not name stays (newField, and INAV's gyroPeak fields, which the Spectrogram's notches read)
    log = tmp_path / 'btfl_001.bbl'
    log.write_text('H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
                   'H Firmware revision:Betaflight 4.5.1 (77d01ba3b) STM32F405\nH looptime:125\n')
    names = ['loopIteration', 'time (us)', 'gyroADC[0]', 'gyroADC[1]', 'gyroADC[2]', 'gyroUnfilt[0]', 'setpoint[0]',
             'setpoint[3]', 'axisP[0]', 'axisD[0]', 'motor[0]', 'eRPM[0]', 'debug[0]', 'rcCommand[0]', 'vbatLatest (V)',
             'amperageLatest (A)', 'gyroPeakRoll[0]', 'newField', 'accSmooth[0]', 'baroAlt', 'rssi', 'navPos[0]',
             'energyCumulative (mAh)', 'flightModeFlags (flags)', 'stateFlags (flags)']
    rows = [', '.join([str(k), str(1000 + 500 * k)] + ['1'] * (len(names) - 4) + ['ANGLE_MODE', '0']) for k in range(8)]
    csv = tmp_path / 'btfl_001.01.csv'
    csv.write_text(', '.join(names) + '\n' + '\n'.join(rows) + '\n')
    L = flight.read_flight(csv, log)
    unread = {'accSmooth_0_', 'baroAlt', 'rssi', 'navPos_0_', 'energyCumulative_mAh_', 'flightModeFlags_flags_',
              'stateFlags_flags_'}
    assert not unread & set(L.T)
    # what a tool reads is there as before, and what is made from it
    every = flight.read_flight(csv, log, every_column=True)
    assert set(every.T) - set(L.T) == unread
    assert all(np.array_equal(L.T[k], every.T[k], equal_nan=True) for k in L.T)
    assert {'gyroADC_2_', 'gyroUnfilt_0_', 'gyroPrefilt_0_', 'eRPM_0_', 'vbatLatest_V_', 'amperageLatest_A_',
            'rcCommand_0_', 'piderr_0_', 'pidsum_0_', 'debug_0_', 'gyroPeakRoll_0_', 'newField'} <= set(L.T)


@pytest.mark.parametrize('firmware', ['Betaflight 4.1.0 (77d01ba3b) STM32F405', 'INAV 7.1.2 (4e1e59eb) MATEKF405'])
def test_an_empty_csv_is_a_flight_without_data(tmp_path, firmware):
    # a header the decoder reads and no frame it can (betaflight issue 9098's LOG00008.BFL): it writes an empty CSV,
    # and the window said "LOG00008.BFL: 'time_us_'"
    log, csv = tmp_path / 'LOG00008.BFL', tmp_path / 'LOG00008.01.csv'
    log.write_bytes(f'H Product:Blackbox flight data recorder by Nicholas Sherlock\nH Firmware revision:{firmware}\n'
                    .encode())
    csv.write_bytes(b'')
    L = flight.read_flight(csv, log)
    assert not flight.has_data(L) and L.name == 'LOG00008.01.csv' and len(L.tta) == 0
    assert L.fw_type == firmware.split()[0]
