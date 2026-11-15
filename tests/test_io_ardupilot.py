"""ArduPilot DataFlash .bin read as PSarduRead/PSarduConvert read it. The log is built here: FMT messages that
describe the rest, then RATE, PIDR, RCIN, RCOU and PARM messages."""
import struct

import numpy as np
import pytest

from pidscope.io import ardupilot

HDR = b'\xa3\x95'


def fmt_msg(tid, name, fmt, labels):
    size = 3 + struct.calcsize('<' + ''.join(PACK[c] for c in fmt))
    return HDR + bytes([128, tid, size]) + name.encode().ljust(4, b'\0') + fmt.encode().ljust(16, b'\0') + \
        labels.encode().ljust(64, b'\0')


PACK = {'Q': 'Q', 'f': 'f', 'H': 'H', 'h': 'h', 'B': 'B', 'n': '4s', 'N': '16s', 'Z': '64s', 'c': 'h', 'e': 'i',
        'I': 'I'}


def msg(tid, fmt, *vals):
    return HDR + bytes([tid]) + struct.pack('<' + ''.join(PACK[c] for c in fmt), *vals)


def build(n=200, dt=400):
    b = bytearray()
    b += fmt_msg(128, 'FMT', 'BBnNZ', 'Type,Length,Name,Format,Columns')
    b += fmt_msg(20, 'RATE', 'Qffffffff', 'TimeUS,RDes,R,ROut,PDes,P,POut,YDes,Y')
    b += fmt_msg(21, 'PIDR', 'Qffff', 'TimeUS,Tar,P,I,D')
    b += fmt_msg(22, 'RCIN', 'QHHHH', 'TimeUS,C1,C2,C3,C4')
    b += fmt_msg(23, 'RCOU', 'QHHHH', 'TimeUS,C1,C2,C3,C4')
    b += fmt_msg(24, 'PARM', 'QNf', 'TimeUS,Name,Value')
    for name, v in (('ATC_RAT_RLL_P', 0.135), ('ATC_RAT_RLL_I', 0.135), ('ATC_RAT_RLL_D', 0.0036),
                    ('MOT_PWM_MIN', 1000.0), ('MOT_PWM_MAX', 2000.0), ('SERVO1_FUNCTION', 33.0),
                    ('SERVO2_FUNCTION', 34.0), ('SERVO3_FUNCTION', 35.0), ('SERVO4_FUNCTION', 36.0),
                    ('INS_GYRO_FILTER', 80.0)):
        b += msg(24, 'QNf', 0, name.encode().ljust(16, b'\0'), v)
    b += b'\x00\x13garbage'  # bytes between messages are skipped
    for k in range(n):
        t = 1_000_000 + k * dt
        b += msg(20, 'Qffffffff', t, 10.0 * k, 9.0 * k, 0.1, -5.0, -4.5, 0.2, 1.0, 0.5)
        if k % 2 == 0:
            b += msg(21, 'Qffff', t, 10.0 * k, 0.01 * k, 0.02, -0.001 * k)
            b += msg(22, 'QHHHH', t, 1500, 1500, 1400 + k, 1500)
            b += msg(23, 'QHHHH', t, 1100 + k, 1200, 1300, 1400)
    return bytes(b)


@pytest.fixture
def binlog(tmp_path):
    p = tmp_path / '00000001.BIN'
    p.write_bytes(build())
    return p


def test_read(binlog):
    data, parms = ardupilot.read(binlog)
    assert set(data) == {'RATE', 'PIDR', 'RCIN', 'RCOU'}
    assert len(data['RATE']['TimeUS']) == 200 and data['RATE']['R'][3] == pytest.approx(27.0)
    assert data['PIDR']['P'][1] == pytest.approx(0.02)  # PIDR every other RATE: its second message is k = 2
    assert parms['ATC_RAT_RLL_P'] == pytest.approx(0.135, rel=1e-6) and parms['SERVO4_FUNCTION'] == 36


def test_convert(binlog):
    T, si, lograte = ardupilot.convert(*ardupilot.read(binlog))
    assert lograte == 2.5  # 400 us
    assert np.array_equal(T['loopIteration'], np.arange(1, 201)) and T['time_us_'][1] == 1_000_400
    assert T['gyroADC_0_'][3] == pytest.approx(27.0) and T['setpoint_1_'][0] == -5
    # PID terms at the RATE times, linear with extrapolation (logged every other sample)
    assert T['axisP_0_'][3] == pytest.approx(0.03, rel=1e-6) and T['axisP_0_'][199] == pytest.approx(1.99, rel=1e-5)
    # throttle from RCIN C3, motors from RCOU through SERVOn_FUNCTION and MOT_PWM_MIN/MAX
    # throttle on Betaflight's 0..1000, as every tool reads it (it divides by 10 for percent): 0..100 here put a
    # whole flight into the bottom tenth of the throttle axis
    assert T['setpoint_3_'][2] == pytest.approx(1402 - 1000)
    assert T['motor_0_'][4] == pytest.approx((1104 - 1000) / 10) and T['motor_3_'][0] == pytest.approx(40)
    for k in range(4):
        assert not T[f'debug_{k}_'].any()
    d = dict(si)
    assert d['rollPID'] == '0.1350,0.1350,0.0036'
    assert d['yawPID'] == '0.0000,0.0000,0.0000' and d['looptime'] == '400'
    assert d['INS_GYRO_FILTER'] == '80'


def test_motors_where_mot_pwm_min_and_max_are_zero(binlog):
    # MOT_PWM_MIN = MOT_PWM_MAX = 0 is ArduCopter's "the throttle channel's RC3_MIN/RC3_MAX" (a public 4.x log): the
    # range divided by 0 and every motor read inf or NaN
    data, parms = ardupilot.read(binlog)
    parms.update(MOT_PWM_MIN=0.0, MOT_PWM_MAX=0.0, RC3_MIN=1066.0, RC3_MAX=1933.0)  # the public log's
    T = ardupilot.convert(data, parms)[0]
    assert T['motor_0_'][4] == pytest.approx((1104 - 1066) / 867 * 100) and np.isfinite(T['motor_3_']).all()
    del parms['RC3_MIN'], parms['RC3_MAX']  # neither: ArduCopter's RC defaults, 1100..1900
    assert ardupilot.convert(data, parms)[0]['motor_0_'][4] == pytest.approx((1104 - 1100) / 800 * 100)


def test_the_throttle_channel_and_motor_range_as_arducopter_takes_them(binlog):
    # ArduCopter up to 4.1 takes MOT_PWM_MIN/MAX only when both are over 0 and MAX over MIN, else the range of the
    # throttle channel RCMAP_THROTTLE names (from 4.2 they are 1000/2000 by default and it will not arm on others);
    # 0/2000 scaled the motors over 0..2000 (a 1500 us hover read 75 %), and the throttle came from RC3 whatever
    # the map said
    data, parms = ardupilot.read(binlog)
    parms.update(MOT_PWM_MIN=0.0, MOT_PWM_MAX=2000.0, RC3_MIN=1066.0, RC3_MAX=1933.0)
    assert ardupilot.convert(data, parms)[0]['motor_0_'][4] == pytest.approx((1104 - 1066) / 867 * 100)
    parms.update(MOT_PWM_MAX=0.0, RCMAP_THROTTLE=1.0, RC1_MIN=1000.0, RC1_MAX=2000.0)
    T = ardupilot.convert(data, parms)[0]
    assert T['motor_0_'][4] == pytest.approx((1104 - 1000) / 1000 * 100)
    assert T['setpoint_3_'][2] == pytest.approx(1500 - 1000)  # RCIN C1, not C3's 1401


def test_no_rate_messages(tmp_path):
    p = tmp_path / 'x.bin'
    p.write_bytes(fmt_msg(128, 'FMT', 'BBnNZ', 'Type,Length,Name,Format,Columns'))
    with pytest.raises(ValueError, match='RATE'):
        ardupilot.convert(*ardupilot.read(p))


def test_load_log_reads_a_bin(binlog):
    from pidscope.io import load_log

    (L,) = load_log(binlog)
    assert L.is_ardupilot and L.lograte == 2.5 and L.fw_type == 'ArduPilot' and L.name == '00000001.BIN'
    # no BF scaling of the motors
    assert L.T['motor_0_'][4] == pytest.approx(10.4)
    assert np.allclose(L.T['piderr_0_'], L.T['gyroADC_0_'] - L.T['setpoint_0_'])


def rate_and_imu_log(path, scale):
    """RATE at scale x deg/s, the IMU's gyro in rad/s."""
    b = bytearray()
    b += fmt_msg(128, 'FMT', 'BBnNZ', 'Type,Length,Name,Format,Columns')
    b += fmt_msg(20, 'RATE', 'Qffffffff', 'TimeUS,RDes,R,ROut,PDes,P,POut,YDes,Y')
    b += fmt_msg(25, 'IMU', 'Qfff', 'TimeUS,GyrX,GyrY,GyrZ')
    for k in range(200):
        t = 1_000_000 + k * 2500
        dps = 90 * np.sin(k / 10)
        b += msg(20, 'Qffffffff', t, scale * dps, scale * dps, 0.1, scale * dps / 2, scale * dps / 2, 0.2, 10.0, 10.0)
        b += msg(25, 'Qfff', t, np.radians(dps), np.radians(dps / 2), 0.0)
    path.write_bytes(bytes(b))
    return path


def test_rates_in_centidegrees_read_in_degrees(tmp_path):
    # Copter 3.3 logged RATE in centi-degrees a second (log171.bin: roll p99 9126 against its IMU's 96 deg/s); read as
    # deg/s every rate was 100x. Told from the IMU's gyro (rad/s), whatever the version string
    T, _, _ = ardupilot.convert(*ardupilot.read(rate_and_imu_log(tmp_path / 'log171.bin', 100)))
    assert np.abs(T['gyroADC_0_']).max() == pytest.approx(90, rel=0.02)
    assert np.abs(T['setpoint_1_']).max() == pytest.approx(45, rel=0.02) and T['gyroADC_2_'][0] == pytest.approx(0.1)
    # a log in deg/s (4.x) as it was
    T, _, _ = ardupilot.convert(*ardupilot.read(rate_and_imu_log(tmp_path / 'tarot.bin', 1)))
    assert np.abs(T['gyroADC_0_']).max() == pytest.approx(90, rel=0.02)


def test_rate_logged_at_10_hz_is_10_hz(tmp_path):
    # RATE's default, without ATTITUDE_FAST (both local logs): rounded to 0.1 kHz it read 0 kHz
    p = tmp_path / 'slow.bin'
    p.write_bytes(build(n=50, dt=100_000))
    assert ardupilot.convert(*ardupilot.read(p))[2] == pytest.approx(0.01)
