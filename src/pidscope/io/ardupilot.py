"""ArduPilot DataFlash .bin logs (PSarduRead, PSarduConvert).

read     the FMT messages describe every other message; a sequential scan from the start collects the wanted ones
         (RATE, PIDR/P/Y, RCIN, RCOU, PARM, SIDD, SIDS, IMU, ATT), skipping a byte at a time where no known message
         starts; PARM becomes name -> value
convert  to PIDscope's columns: gyro and setpoint from RATE, PID terms, throttle (RCIN C3) and motors (RCOU through
         SERVOn_FUNCTION 33..40 and MOT_PWM_MIN/MAX) linearly interpolated onto RATE's times, a Betaflight-like header
"""
import numpy as np

from ..octave import sprintf, strsplit

WANTED = ('RATE', 'PIDR', 'PIDP', 'PIDY', 'RCIN', 'RCOU', 'PARM', 'SIDD', 'SIDS', 'IMU', 'ATT')
SIZES = dict(b=1, B=1, h=2, H=2, i=4, I=4, f=4, d=8, q=8, Q=8, c=2, C=2, e=4, E=4, L=4, M=1, n=4, N=16, Z=64, a=64, g=2)
NUMERIC = dict(Q='<u8', q='<i8', I='<u4', i='<i4', H='<u2', h='<i2', f='<f4', d='<f8', c='<i2', C='<u2', e='<i4',
               E='<u4', L='<i4')
SCALE = dict(c=100, C=100, e=100, E=100, L=1e7)


def _deblank(b):
    """Octave's deblank(char(bytes)): trailing whitespace and NULs off."""
    return bytes(b).decode('latin-1').rstrip(' \t\n\r\v\f\0')


def _layout(fmt):
    out, off = [], 0
    for c in fmt:
        if c not in SIZES:
            break
        out.append((off, SIZES[c], c))
        off += SIZES[c]
    return out


def _decode(pay, fmt, labels):
    n = pay.shape[0]
    s = {}
    for (off, sz, t), lbl in zip(_layout(fmt), labels):
        lbl = lbl.strip()
        if not lbl:
            continue
        cols = np.ascontiguousarray(pay[:, off:off + sz])
        if t in NUMERIC:
            v = cols.view(NUMERIC[t]).ravel().astype(float)
            s[lbl] = v / SCALE[t] if t in SCALE else v
        elif t in 'BM':
            s[lbl] = cols[:, 0].astype(float)
        elif t == 'b':
            s[lbl] = cols[:, 0].view(np.int8).astype(float)
        elif t in 'nNZ':
            s[lbl] = [_deblank(cols[m]) for m in range(n)]
        elif t == 'a':
            s[lbl] = cols.view('<i2').astype(float)
        elif t == 'g':
            # half floats; Octave computes the sign in uint16, where 1 - 2 saturates to 0, so its negatives read 0.
            # Not copied: no message read here uses this type
            bits = cols.view('<u2').ravel().astype(np.int64)
            sgn = 1 - 2 * (bits >> 15)
            ex = (bits & 0x7C00) / 1024
            frac = (bits & 0x03FF).astype(float)
            v = sgn * 2.0 ** (ex - 15) * (1 + frac / 1024)
            z = ex == 0
            v[z] = sgn[z] * 2.0 ** -14 * (frac[z] / 1024)
            s[lbl] = v
    return s


def read(path):
    """(data: message name -> {label: column}, parms: name -> value)."""
    with open(path, 'rb') as f:
        b = f.read()  # read once: the scan below walks the bytes, the columns are taken from an array over them
    raw = np.frombuffer(b, dtype=np.uint8)
    N = len(raw)
    fmt_len = [0] * 256
    fmt = {}
    heads = np.nonzero((raw[:-2] == 0xA3) & (raw[1:-1] == 0x95))[0] if N > 2 else np.zeros(0, int)
    # the FMT messages among them (type 128, whole in the file: Octave's pos + 88 > N with pos 1-based) picked
    # before the loop, which went over every header pair of the file to find its 170 (0.6 s of a 34 MB log)
    heads = heads[heads + 88 < N]
    for p in heads[raw[heads + 2] == 128].tolist():
        t = b[p + 3]
        fmt_len[t] = b[p + 4]
        fmt[t] = (_deblank(b[p + 5:p + 9]), _deblank(b[p + 9:p + 25]), _deblank(b[p + 25:p + 89]))
    ids = {}
    for w in WANTED:
        for t in range(256):
            if t in fmt and fmt[t][0] == w:
                ids[w] = t
                break
    wanted = {t for t in ids.values() if t > 0}  # Octave takes id 0 as "absent"
    offs = {t: [] for t in wanted}
    pos = 0
    while pos <= N - 3:
        if b[pos] != 0xA3 or b[pos + 1] != 0x95:
            nxt = b.find(b'\xa3\x95', pos + 1)
            if nxt < 0 or nxt > N - 3:
                break
            pos = nxt
            continue
        mid = b[pos + 2]
        ml = fmt_len[mid]
        if mid not in fmt or ml == 0:
            pos += 1
            continue
        if pos + ml > N:
            break
        if mid in wanted:
            offs[mid].append(pos)
        pos += ml
    data, parms = {}, {}
    for w in WANTED:
        t = ids.get(w, 0)
        if t == 0 or not offs.get(t):
            continue
        o = np.array(offs[t])
        _, f, lab = fmt[t]
        pay_len = fmt_len[t] - 3
        # each message's bytes as a row: windows on the file, not an index for every byte of every message
        pay = np.lib.stride_tricks.sliding_window_view(raw, pay_len)[o + 3]
        if w == 'PARM':
            lay = _layout(f)
            name_i = next((i for i, x in enumerate(lay) if x[2] in 'NZna'), None)
            val_i = next((i for i, x in enumerate(lay) if x[2] in 'fe'), None)
            if name_i is None or val_i is None:
                continue
            no, ns, _ = lay[name_i]
            vo = lay[val_i][0]
            for m in range(len(o)):
                nb = pay[m, no:no + ns]
                nm = _deblank(nb[(nb != 0) & (nb < 128)])
                nm = ''.join(c if (c.isascii() and (c.isalnum() or c == '_')) else '_' for c in nm)
                if not nm or not (nm[0].isalpha() or nm[0] == '_'):
                    continue
                parms[nm] = float(np.ascontiguousarray(pay[m, vo:vo + 4]).view('<f4')[0])
            continue
        data[w] = _decode(pay, f, strsplit(lab, ','))
    return data, parms


def _interp(t, tp, v):
    """interp1(tp, v, t, 'linear', 'extrap')."""
    tp, v, t = np.asarray(tp, float), np.asarray(v, float), np.asarray(t, float)
    y = np.interp(t, tp, v)
    if len(tp) > 1:
        lo, hi = t < tp[0], t > tp[-1]
        y[lo] = v[0] + (t[lo] - tp[0]) * (v[1] - v[0]) / (tp[1] - tp[0])
        y[hi] = v[-2] + (t[hi] - tp[-2]) * (v[-1] - v[-2]) / (tp[-1] - tp[-2])
    return y


def _rate_scale(data):
    """deg/s per RATE unit: 1, or 0.01 where RATE is in centi-degrees (Copter 3.3: log171's roll at p99 9126 against
    its IMU's 96 deg/s), told from the IMU's gyro in rad/s whatever the version."""
    imu, rate = data.get('IMU') or {}, data['RATE']
    if 'GyrX' not in imu or 'GyrY' not in imu:
        return 1.0
    g = np.degrees(np.abs(np.r_[np.asarray(imu['GyrX'], float), np.asarray(imu['GyrY'], float)]))
    r = np.abs(np.r_[np.asarray(rate['R'], float), np.asarray(rate['P'], float)])
    g99, r99 = np.percentile(g, 99), np.percentile(r, 99)
    return 0.01 if g99 > 1 and r99 / g99 > 30 else 1.0


def convert(data, parms):
    """(T, setup_info, lograte kHz)."""
    if 'RATE' not in data:
        raise ValueError('No RATE messages in the log: enable LOG_BITMASK bit 1 (ATTITUDE_FAST)')
    for m in data.values():
        if 'TimeUS' not in m and 'TimeMS' in m:
            m['TimeUS'] = np.asarray(m['TimeMS'], float) * 1000
    rate = data['RATE']
    tR = np.asarray(rate['TimeUS'], float)
    N = len(tR)
    T = {'loopIteration': np.arange(1, N + 1, dtype=float), 'time_us_': tR.copy()}
    k = _rate_scale(data)
    for a, c in enumerate('RPY'):
        T[f'gyroADC_{a}_'] = np.asarray(rate[c], float) * k
        T[f'setpoint_{a}_'] = np.asarray(rate[c + 'Des'], float) * k
    # throttle on Betaflight's 0..1000, which every tool divides by 10 for percent (PSarduConvert's 0..100 put a
    # whole flight into the bottom tenth of the throttle axis); from the channel RCMAP_THROTTLE names, 3 by default
    thr = int(parms.get('RCMAP_THROTTLE', 3))
    if 'RCIN' in data and f'C{thr}' in data['RCIN']:
        T['setpoint_3_'] = _interp(tR, data['RCIN']['TimeUS'], np.asarray(data['RCIN'][f'C{thr}'], float) - 1000)
    elif 'AOut' in rate:
        T['setpoint_3_'] = np.asarray(rate['AOut'], float) * 1000
    else:
        T['setpoint_3_'] = np.zeros(N)
    for msg, ax in (('PIDR', 0), ('PIDP', 1), ('PIDY', 2)):
        if msg not in data:
            continue
        pid = data[msg]
        for src, dst in (('P', 'axisP'), ('I', 'axisI'), ('D', 'axisD'), ('FF', 'axisF')):
            if src in pid:
                T[f'{dst}_{ax}_'] = _interp(tR, pid['TimeUS'], pid[src])
    if 'RCOU' in data:
        rc = data['RCOU']
        chans = [0] * 8
        for ch in range(1, 15):
            fn = parms.get(f'SERVO{ch}_FUNCTION')
            if fn is not None and 33 <= fn <= 40:
                chans[int(fn) - 33] = ch
        if not any(chans[:4]):
            for ch in (1, 2, 3, 4, 9, 10, 11, 12):
                col = f'C{ch}'
                if col in rc and np.max(rc[col]) > 900:
                    free = [i for i, c in enumerate(chans) if c == 0]
                    if free:
                        chans[free[0]] = ch
        lo, hi = parms.get('MOT_PWM_MIN', 1000), parms.get('MOT_PWM_MAX', 2000)
        # ArduCopter up to 4.1 (both 0 by default) takes them only when both are over 0 and MAX over MIN, else the
        # throttle channel's range (both 0 read every motor as inf); from 4.2 they are 1000/2000 by default and it
        # will not arm on others
        if not 0 < lo < hi:
            lo, hi = parms.get(f'RC{thr}_MIN', 1100), parms.get(f'RC{thr}_MAX', 1900)  # 1100..1900 its RC defaults
            if hi <= lo:
                lo, hi = 1100, 1900
        for m, ch in enumerate(chans):
            col = f'C{ch}'
            if ch and col in rc:
                T[f'motor_{m}_'] = (_interp(tR, rc['TimeUS'], rc[col]) - lo) / (hi - lo) * 100
    for k in range(4):
        T[f'debug_{k}_'] = np.zeros(N)
    if 'SIDD' in data and 'F' in data['SIDD']:
        sd = data['SIDD']
        for c in ('Targ', 'F', 'Gx', 'Gy', 'Gz'):
            T[f'sidd_{c}'] = _interp(tR, sd['TimeUS'], sd[c])
    dt = np.median(np.diff(tR)) / 1e6
    # the rate as written, as for the other logs (rounded to 0.1 kHz, RATE's usual 10 Hz read 0 kHz)
    lograte = float(1 / dt / 1000)
    g = lambda k, d=0: parms.get(k, d)  # noqa: E731
    si = [('Firmware revision', 'ArduPilot')]
    for name, ax in (('rollPID', 'RLL'), ('pitchPID', 'PIT'), ('yawPID', 'YAW')):
        si.append((name, sprintf('%.4f,%.4f,%.4f', *(float(g(f'ATC_RAT_{ax}_{t}')) for t in 'PID'))))
    si.append(('d_min', '0,0,0'))
    si.append(('feedforward_weight', sprintf('%.0f,%.0f,%.0f', *(float(g(f'ATC_RAT_{ax}_FF')) * 100
                                                                 for ax in ('RLL', 'PIT', 'YAW')))))
    si.append(('debug_mode', '0'))
    si.append(('looptime', sprintf('%.0f', float(np.median(np.diff(tR))))))
    for k in ('INS_GYRO_FILTER', 'ATC_RAT_RLL_FLTE', 'ATC_RAT_RLL_FLTD', 'INS_HNTCH_ENABLE', 'INS_HNTCH_FREQ',
              'INS_HNTCH_BW', 'INS_HNTC2_ENABLE', 'INS_HNTC2_FREQ', 'INS_HNTC2_BW', 'SCHED_LOOP_RATE', 'LOG_BITMASK',
              'SID_AXIS', 'SID_MAGNITUDE', 'SID_F_START_HZ', 'SID_F_STOP_HZ', 'SID_T_REC'):
        if k in parms:
            si.append((k, sprintf('%g', float(parms[k]))))
    return T, si, lograte
