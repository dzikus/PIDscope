"""QuickSilver JSON ("QUIC download" of the BossHobby Configurator) to the decoder's CSV and a synthetic header
(PSquicJson2csv). Units: gyro and setpoint rad/s x1000 -> deg/s with yaw negated, PID terms /1000, motors 0..1 x1000 ->
0..2000 (the import then takes them to percent), throttle 0..1 x1000 -> 0..1000."""
import json
import math
import os

import numpy as np

HEADER = ('loopIteration,time (us),axisP[0],axisP[1],axisP[2],axisI[0],axisI[1],axisI[2],axisD[0],axisD[1],axisD[2],'
          'gyroADC[0],gyroADC[1],gyroADC[2],rcCommand[0],rcCommand[1],rcCommand[2],rcCommand[3],setpoint[0],'
          'setpoint[1],setpoint[2],setpoint[3],motor[0],motor[1],motor[2],motor[3],debug[0],debug[1],debug[2],debug[3]')


def _vec(v):
    return np.atleast_1d(np.asarray(v, dtype=float))


def to_csv(json_file, outdir=None):
    """(header file, csv file) written into outdir (default beside the JSON)."""
    r2d = 180 / math.pi
    with open(json_file) as fh:
        data = json.load(fh)
    looptime = data.get('looptime', 125)
    fields = list(data['fields']) if not isinstance(data['fields'], str) else [data['fields']]
    # the Configurator's export (src/store/blackbox.ts since 2022-11) gives each field as {name, title, scale, axis,
    # unit} and the PID terms as pid_pterm/_iterm/_dterm; PSquicJson2csv read plain names and pid_p_term only, so a
    # real export came out all zeros
    fields = [f.get('name', '') if isinstance(f, dict) else f for f in fields]
    fields = [{'pid_pterm': 'pid_p_term', 'pid_iterm': 'pid_i_term', 'pid_dterm': 'pid_d_term'}.get(f, f)
              for f in fields]
    entries = data['entries']
    n = len(entries)
    loop, t = np.zeros(n), np.zeros(n)
    gyro, raw = np.zeros((n, 3)), np.zeros((n, 3))
    sp, P, I, D = np.zeros((n, 4)), np.zeros((n, 3)), np.zeros((n, 3)), np.zeros((n, 3))
    mot, rx, dbg = np.zeros((n, 4)), np.zeros((n, 4)), np.zeros((n, 4))
    for i, e in enumerate(entries):
        e = e if isinstance(e, list) else [e]
        for f, val in zip(fields, e):
            v = _vec(val)
            if f == 'loop':
                loop[i] = v[0]
            elif f == 'time':
                t[i] = v[0]
            elif f in ('pid_p_term', 'pid_i_term', 'pid_d_term'):
                m = min(3, len(v))
                {'pid_p_term': P, 'pid_i_term': I, 'pid_d_term': D}[f][i, :m] = v[:m] / 1000
            elif f == 'rx':
                m = min(4, len(v))
                rx[i, :m] = v[:m] / 1000
            elif f == 'setpoint':
                m = min(4, len(v))
                s = v[:m] / 1000
                for a in range(min(m, 3)):
                    s[a] = s[a] * r2d * (-1 if a == 2 else 1)
                if m >= 4:
                    s[3] = s[3] * 1000
                sp[i, :m] = s
            elif f in ('gyro_filter', 'gyro_raw'):
                m = min(3, len(v))
                g = v[:m] / 1000 * r2d
                if m >= 3:
                    g[2] = -g[2]
                (gyro if f == 'gyro_filter' else raw)[i, :m] = g
            elif f == 'motor':
                m = min(4, len(v))
                mot[i, :m] = v[:m] / 1000 * 2000
            elif f == 'debug':
                m = min(4, len(v))
                dbg[i, :m] = v[:m]
    if not gyro.any() and raw.any():
        gyro = raw
    outdir = outdir or os.path.dirname(os.fspath(json_file))
    base = os.path.splitext(os.path.basename(os.fspath(json_file)))[0]
    csv = os.path.join(os.fspath(outdir), base + '.01.csv')
    M = np.column_stack([loop, t, P, I, D, gyro, rx, sp, mot, dbg])
    with open(csv, 'w') as fh:
        fh.write(HEADER + '\n')
        # the loop count and the time whole: 6 digits of the time (us) read every 250 us step 150 s after boot as 0,
        # the flight "no data", and from 10 s on as 200 or 300 us
        for row in M:
            fh.write(','.join(['%.17g' % x for x in row[:2]] + ['%.6g' % x for x in row[2:]]) + '\n')
    hdr = os.path.join(os.fspath(outdir), base + '.quic_header.txt')
    with open(hdr, 'w') as fh:
        fh.write('H Firmware version:QuickSilver\nH Firmware revision:QUICKSILVER\n')
        fh.write('H looptime:%d\n' % int(math.floor(looptime + 0.5)))
        for k in ('rollPID', 'pitchPID', 'yawPID', 'd_min', 'feedforward_weight'):
            fh.write(f'H {k}:0, 0, 0\n')
        fh.write('H debug_mode:0\n')
    return hdr, csv
