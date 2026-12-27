"""One decoded flight readied for every tool, as the Octave PIDscope does it (PSreadFlight of branch headless-core,
the same steps as PSload's import loop on main).

Flight.T is what the dashboards read: setpoint, motors in percent, prefiltered gyro and D, piderr and pidsum, filled
in whatever the firmware logged. Field names are Octave's ('gyroADC_0_'), so ported code reads the same.
"""
import os
import re
from dataclasses import dataclass, field

import numpy as np

from ..core.smooth import smooth_moving
from ..octave import nanmedian, str2double, strsplit
from . import csvread, header


@dataclass
class Flight:
    name: str = ''
    T: dict = field(default_factory=dict)
    setup_info: list = field(default_factory=list)
    lograte: float = float('nan')  # kHz
    tta: np.ndarray = None  # us from the first sample
    fw_type: str = 'Unknown'
    fw_major: int = 0
    fw_minor: int = 0
    debug_idx: dict = None
    debug_mode: float = float('nan')
    gyro_debug_axis: float = float('nan')
    roll_pidf: str = ''
    pitch_pidf: str = ''
    yaw_pidf: str = ''
    rf_motor_count: int = None
    is_ardupilot: bool = False
    index: int = 1  # place among the flights read from its log (the plant model's flight_<k>)
    setpoint_missing: bool = False  # no setpoint logged and no rates to make one from the sticks (KISS)
    # motorOutput's (low, high) the motor percent is taken over (Betaflight); None: x / 2000 as Octave's
    motor_range: tuple = None


NO_DATA = 'no data: the header only, or frames whose time does not advance'


def has_data(L):
    """Something to look at: two samples at least, and a log rate. A header-only session has none; one frame
    (blackbox-library's normal.bfl) gives no log rate, frames whose time does not advance (a re-encoded upload, 95
    in 50 us) an infinite one, and every tool failed on it."""
    return len(L.tta) > 1 and 0 < L.lograte < float('inf')


def _motor_range(si):
    """The header's motorOutput "low,high": DShot's idle..2047, PWM's minthrottle..maxthrottle; None without it."""
    v = header.values(si, 'motorOutput')
    if len(v) != 1:
        return None
    p = [str2double(x) for x in strsplit(v[0].strip(), ',')]
    return (p[0], p[1]) if len(p) == 2 and all(np.isfinite(p)) and p[1] > p[0] else None


def _one_number(si, name, fallback):
    v = header.values(si, name)
    if len(v) > 1:
        return fallback  # listed twice: as unusable as absent was meant to be
    return str2double(v[0] if v else '')


def _hex_float(si, name):
    """A header float written as its bits in hex ('gyro.scale:0x30800200'); None when absent or unreadable."""
    v = header.values(si, name)
    try:
        return float(np.array([int(v[0].strip(), 16)], dtype=np.uint32).view(np.float32)[0]) if v else None
    except ValueError:
        return None


def _rates(si):
    """(rc rate, expo, super rate) per axis from Betaflight's rc_rates / rc_expo / rates lines, [] when the header
    has not all three for three axes."""
    try:
        cols = [[float(x) for x in header.values(si, k)[0].split(',')] for k in ('rc_rates', 'rc_expo', 'rates')]
    except (IndexError, ValueError):
        return []
    return list(zip(*cols)) if all(len(c) == 3 for c in cols) else []


def _bf_setpoint(rc, rc_rate, expo, super_rate):
    """Betaflight's calculateSetpointRate (3.x, the firmware that logged no setpoint): stick -500..500 to deg/s."""
    x = np.asarray(rc, float) / 500
    xa = np.abs(x)
    if expo:
        x = x * xa ** 3 * (expo / 100) + x * (1 - expo / 100)
    r = rc_rate / 100
    if r > 2:
        r += 14.54 * (r - 2)
    rate = 200 * r * x
    if super_rate:
        rate = rate / np.clip(1 - xa * super_rate / 100, 0.01, 1)
    return np.clip(rate, -1998, 1998)


def _pidf(si):
    zeros = ('0,0,0,0,0',) * 3
    r, p, y = (header.values(si, k) for k in ('rollPID', 'pitchPID', 'yawPID'))
    if len(r) > 1 or len(p) > 1 or len(y) > 1:
        return zeros
    dm = header.values(si, 'd_max') or header.values(si, 'd_min')
    dm = dm if dm else [' , , ']
    ff = [v for k, v in si if k in ('feedforward_weight', 'ff_weight')] or [' , , ']
    if len(dm) > 1 or len(ff) > 1:
        return zeros
    dm, ff = dm[0], ff[0]
    a = [i for i, c in enumerate(dm) if c == ',']
    b = [i for i, c in enumerate(ff) if c == ',']
    if len(a) < 2 or len(b) < 2:
        return zeros
    r, p, y = (v[0] if v else '' for v in (r, p, y))
    return (f'{r},{dm[:a[0]]},{ff[:b[0]]}', f'{p},{dm[a[0] + 1:a[1]]},{ff[b[0] + 1:b[1]]}',
            f'{y},{dm[a[1] + 1:]},{ff[b[1] + 1:]}')


def ready(T, si, name='', lograte=None, is_ardupilot=False):
    """Flight from a table read off the decoder CSV (after the high-resolution scale) and its header pairs; an
    ArduPilot table comes with its own log rate and keeps its motors and columns as converted."""
    T = dict(T)
    L = Flight(name=name, setup_info=list(si), is_ardupilot=is_ardupilot)
    t = T.get('time_us_', np.zeros(0))
    with np.errstate(divide='ignore', invalid='ignore'):
        d = np.diff(t - t[0]) if len(t) else np.zeros(0)
        # kHz as written, not rounded to 0.1 kHz as Octave does: that put a 245 Hz INAV log's frequencies 18 % low
        # and read one under 50 Hz as 0 kHz, nothing to compute with
        L.lograte = float(1000 / np.median(d)) if d.size else float('nan')
    if lograte is not None:
        L.lograte = lograte
    L.tta = t - t[0] if len(t) else t.copy()
    L.fw_type, L.fw_major, L.fw_minor = header.firmware_version(si)
    rev = header.values(si, 'Firmware revision')
    built = header.values(si, 'Firmware date')
    idx = L.debug_idx = header.debug_mode_indices(L.fw_type, L.fw_major, L.fw_minor, rev[0] if rev else '',
                                                  built[0] if built else '')
    # no debug_mode line: Octave's guess, the unfiltered gyro's mode, else the filtered one's, else none (0)
    guess = next((idx[k] for k in ('GYRO_SCALED', 'GYRO_FILTERED') if idx[k] >= 0), 0)
    L.debug_mode = _one_number(si, 'debug_mode', guess)
    L.gyro_debug_axis = _one_number(si, 'gyro_debug_axis', 0)

    # BF 4.5+: gyroUnfilt is the prefiltered gyro, INAV 6+'s gyroRaw (deg/s before its first lowpass); else the debug
    # channels when they carry the unfiltered gyro (GYRO_SCALED, or its firmware's own: Betaflight 3.1's GYRO, 3.2's
    # NOTCH, INAV 5's GYRO)
    for a in range(3):
        uf, pf, df, raw = f'gyroUnfilt_{a}_', f'gyroPrefilt_{a}_', f'debug_{a}_', f'gyroRaw_{a}_'
        if uf in T:
            T[pf] = T[uf]
        elif raw in T:
            T[pf] = T[raw]
        elif header.in_mode(idx, L.debug_mode, 'GYRO_SCALED') and df in T:
            T[pf] = T[df]

    L.roll_pidf, L.pitch_pidf, L.yaw_pidf = _pidf(si)
    if 'time_us_' not in T:  # an empty CSV: a header the decoder read and not one frame after it
        return L

    n = len(T['loopIteration'])
    rf = L.fw_type.lower() == 'rotorflight'
    inav = L.fw_type.lower() == 'inav'
    if inav:
        for a in range(3):
            T[f'setpoint_{a}_'] = T[f'axisRate_{a}_']
        T['setpoint_3_'] = T['rcData_3_'] - 1000 if 'rcData_3_' in T else np.zeros(n)
    if rf and 'rcCommand_4_' in T:
        T['setpoint_3_'] = T['rcCommand_4_']  # setpoint[3] is collective
    # gyro counts with a scale in radians per microsecond (KISS: the decoder's Baseflight rule; Betaflight's scale
    # is 1, its gyro already in deg/s)
    per_us = _hex_float(si, 'gyro.scale')
    kiss = per_us is not None and 0 < per_us < 1e-6
    if 'setpoint_0_' not in T and 'rcCommand_0_' in T:
        # no setpoint logged (KISS, FETTEC, Betaflight 3.5 and older): the sticks through the header's rates, where
        # it has them; stick units taken as deg/s gave a PID error of deg/s minus stick and no step response
        rates = _rates(si)
        for a in range(3):
            T[f'setpoint_{a}_'] = (_bf_setpoint(T[f'rcCommand_{a}_'], *rates[a]) if rates
                                   else np.full(n, np.nan))
        L.setpoint_missing = not rates
        T['setpoint_3_'] = T['rcCommand_3_'] - 1000  # Betaflight's 0..1000, which every tool reads
    elif 'setpoint_0_' not in T:
        for a in range(4):
            T[f'setpoint_{a}_'] = np.zeros(n)
    if kiss:
        for a in range(3):
            if f'gyroADC_{a}_' in T:
                T[f'gyroADC_{a}_'] = T[f'gyroADC_{a}_'] * (per_us * 1e6 * 180 / np.pi)

    for a in range(3):
        adc, uf, gd = f'gyroADC_{a}_', f'gyroUnfilt_{a}_', f'gyroData_{a}_'
        if adc in T:
            continue
        if uf in T:
            T[adc] = T[uf]
        elif gd in T and per_us:
            # Cleanflight of 2015 logs gyroData in counts, gyro.scale in deg/s a count (blackbox-tools turns it into
            # Baseflight's rad/us): read as nothing, its gyro was all zeros
            T[adc] = T[gd] * per_us
        else:
            T[adc] = np.zeros(n)

    # Betaflight and its kin: percent over motorOutput, idle 0 and full 100 (Octave's x / 2000 read DShot's idle as
    # 7.9 % and its top as 102 %, PWM's idle as 53 %); a stopped motor reads under 0
    if not (inav or rf or kiss or L.is_ardupilot):
        L.motor_range = _motor_range(si)
    for k in range(4):
        if not L.is_ardupilot:
            for f in (f'debug_{k}_', f'axisF_{k}_'):
                if f not in T:
                    T[f] = np.zeros(n)
            for m in (f'motor_{k}_', f'motor_{k + 4}_'):
                if m in T:
                    if inav:
                        T[m] = (T[m] - 1000) / 10
                    elif rf:
                        T[m] = T[m] / 10  # Rotorflight logs motorOutput x 1000: at /2000 it showed half
                    elif kiss:
                        lo, hi = _one_number(si, 'minthrottle', 1000), _one_number(si, 'maxthrottle', 2000)
                        lo, hi = (lo, hi) if np.isfinite(lo) and np.isfinite(hi) and hi > lo else (1000, 2000)
                        T[m] = (T[m] - lo) / (hi - lo) * 100  # its motors run minthrottle..maxthrottle
                    elif L.motor_range:
                        lo, hi = L.motor_range
                        T[m] = (T[m] - lo) / (hi - lo) * 100
                    else:
                        T[m] = T[m] / 2000 * 100
        if rf and k == 3:
            # Rotorflight: the empty motor slots take the servos
            real = 0
            for m in range(4):
                if f'motor_{m}_' in T:
                    real = m + 1
            for s, m in enumerate(range(real, 4)):
                if f'servo_{s}_' in T:
                    T[f'motor_{m}_'] = (T[f'servo_{s}_'] - 1000) / 10
            L.rf_motor_count = real
        if k < 3:
            if k < 2:
                # the prefiltered D: -diff(gyro), scaled to the logged D
                dpf = -np.r_[0.0, np.diff(T[f'gyroADC_{k}_'])] if n else np.zeros(0)
                T[f'axisDpf_{k}_'] = dpf
                if f'axisD_{k}_' in T:
                    with np.errstate(divide='ignore', invalid='ignore'):
                        d3 = smooth_moving(T[f'axisD_{k}_'], 100) / smooth_moving(dpf, 100)
                    T[f'axisDpf_{k}_'] = dpf * nanmedian(d3[~np.isinf(d3) & (d3 > 0)])
            sp = T.get(f'setpoint_{k}_')
            T[f'piderr_{k}_'] = T[f'gyroADC_{k}_'] - sp if sp is not None else np.zeros(n)
            P, I, D, F = (f'axis{c}_{k}_' for c in 'PIDF')
            if all(c in T for c in (P, I, D, F)):
                T[f'pidsum_{k}_'] = T[P] + T[I] + T[D] + T[F]
            elif all(c in T for c in (P, I, F)):
                T[f'pidsum_{k}_'] = T[P] + T[I] + T[F]
            else:
                T[f'pidsum_{k}_'] = np.zeros(n)
    L.T = T
    return L


# The decoder's columns no tool reads: navigation and position (INAV's nav, mc and fw fields), the accelerometer,
# magnetometer and attitude, altitude, temperatures, the receiver's and the battery's housekeeping, the flags (text).
# A fifth of a Betaflight flight's memory and half of an INAV one's: not read from the CSV. A column not named here
# is read, so one a tool comes to read is there
UNREAD = re.compile(r'^((nav|mc|fw)[A-Z]\w*|acc(ADC|Smooth|Vib)(_\d+_)?|(magADC|attitude|imuQuaternion|wind)_\d+_|'
                    r'sens\d+Temp|(baro|IMU|esc)Temperature|baroAlt|BaroAlt_cm_|surfaceRaw|terrainA(GL|MSL)|vario|'
                    r'AirSpeed|energyCumulative_mAh_|powerSupplyImpedance|sagCompensatedVBat|hwHealthStatus|'
                    r'rx[A-Z]\w*|rssi|\w+_flags_)$')


def read_flight(csv_path, log_path, every_column=False):
    """A section CSV from the decoder and the log it came from (its "H" lines are the header). every_column: the
    columns no tool reads too (UNREAD), as the decoder wrote them."""
    si = header.setup_info(log_path, header.section_of(csv_path))
    T = header.apply_high_res(csvread.read_csv(csv_path, None if every_column else lambda n: not UNREAD.match(n)), si)
    return ready(T, si, name=os.path.basename(os.fspath(csv_path)))
