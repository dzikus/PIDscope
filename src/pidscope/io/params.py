"""Settings read off the log header (PSparseFilterParams, PSparsePIDGains). Values as entered in the firmware."""
from ..octave import oround, str2double, strsplit
from .header import firmware_version


def _hval(si, key, default):
    for k, v in si:
        if k.strip() == key:
            x = str2double(v)
            return default if x != x else x
    return default


def _hstr(si, key, default):
    for k, v in si:
        if k.strip() == key:
            return v.strip()
    return default


def _hlist(si, key, default):
    for k, v in si:
        if k.strip() == key:
            x = [str2double(p) for p in strsplit(v.strip(), ',')]
            return default if any(a != a for a in x) else x
    return default


def filter_params(si):
    """Filter settings: Betaflight's 4.3+ names (gyro_lpf1_*) first, then 4.0-4.2's (gyro_lowpass_*, the D-term
    types as dterm_filter_type / dterm_filter2_type), then INAV's (gyro_lpf_*, dterm_lpf_*). Type enum 0=PT1,
    1=BIQUAD, 2=PT2, 3=PT3 (INAV's 4, LULU, no linear filter); a filter is off when its hz is 0. Octave reads
    neither the 4.0-4.2 D-term types (PT1 whatever they were) nor INAV's names (every filter off)."""
    h = lambda key, d: _hval(si, key, d)  # noqa: E731
    fp = dict(
        gyro_lpf1_type=h('gyro_lpf1_type', h('gyro_lowpass_type', h('gyro_lpf_type', 0))),
        gyro_lpf1_hz=h('gyro_lpf1_static_hz', h('gyro_lowpass_hz', h('gyro_lowpass_hz_roll', h('gyro_lpf_hz', 0)))),
        gyro_lpf2_type=h('gyro_lpf2_type', h('gyro_lowpass2_type', 0)),
        gyro_lpf2_hz=h('gyro_lpf2_static_hz', h('gyro_lowpass2_hz', h('gyro_lowpass2_hz_roll', 0))),
        dterm_lpf1_type=h('dterm_lpf1_type', h('dterm_lowpass_type', h('dterm_filter_type', h('dterm_lpf_type', 0)))),
        dterm_lpf1_hz=h('dterm_lpf1_static_hz', h('dterm_lowpass_hz', h('dterm_lowpass_hz_roll',
                                                                          h('dterm_lpf_hz', 0)))),
        dterm_lpf2_type=h('dterm_lpf2_type', h('dterm_lowpass2_type', h('dterm_filter2_type', 0))),
        dterm_lpf2_hz=h('dterm_lpf2_static_hz', h('dterm_lowpass2_hz', h('dterm_lowpass2_hz_roll',
                                                                          h('dterm_lpf2_hz', 0)))),
        dterm_notch_hz=h('dterm_notch_hz', 0),
        dterm_notch_cut=h('dterm_notch_cutoff', 0),
    )
    for name, key in (('hz', 'gyro_notch_hz'), ('cut', 'gyro_notch_cutoff')):
        v = [str2double(p) for p in strsplit(_hstr(si, key, '0,0'), ',')]
        if any(a != a for a in v):
            v = [0, 0]
        fp[f'gyro_notch1_{name}'] = v[0]
        fp[f'gyro_notch2_{name}'] = v[1] if len(v) > 1 else 0
    # the dynamic LPF 1 (BF 4.1+, "min,max"; 4.3+ names first): its cutoff follows the throttle from min to max; min
    # 0 leaves the static one
    fw, *version = firmware_version(si)
    for k, since in (('gyro', [4, 3]), ('dterm', [4, 2])):
        v = (_hlist(si, f'{k}_lpf1_dyn_hz', []) or _hlist(si, f'{k}_lowpass_dyn_hz', [])) + [0, 0]
        fp[f'{k}_lpf1_dyn_min_hz'], fp[f'{k}_lpf1_dyn_max_hz'] = v[0], v[1]
        # the curve between them: dynThrottle's, as an expo of 0 has it, or one with an expo, 5 by default, which
        # Betaflight logs from 4.5 on only
        fp[f'{k}_lpf1_dyn_expo'] = h(f'{k}_lpf1_dyn_expo', 5 if fw == 'Betaflight' and version >= since else 0)
    lt = h('looptime', 0)
    fp['gyro_rate_hz'] = oround(1e6 / lt) if lt > 0 else 0
    denom = max(h('pid_process_denom', 1), 1)
    fp['pid_rate_hz'] = oround(fp['gyro_rate_hz'] / denom)
    return fp


ADRC = ('Flown with ADRC (pid_type 1): the header\'s PID fields are not the gains that flew, so the flown loop is '
        'unknown and no PID tune is proposed')


def flown_with_adrc(si):
    """Betaflight PR #15400's ADRC (pid_type 1, written only by its builds, per PID profile so per section):
    rollPID/pitchPID/yawPID are not what flew (early builds kept ADRC's parameters there, later ones write adrcWC /
    adrcWO / adrcB0 and leave the profile's PID). The PID sum the log carries is still the mixer's input, so a plant
    measured from it stands; a loop built from those fields does not."""
    return _hval(si, 'pid_type', 0) == 1


def pid_gains(si, axis):
    """P, I, D, F and dMax of one axis (0 roll, 1 pitch, 2 yaw); adrc: the fields are ADRC's, not gains."""
    pid = _hlist(si, ('rollPID', 'pitchPID', 'yawPID')[axis], [0, 0, 0])
    ff = _hlist(si, 'feedforward_weight', [])
    if not ff:
        ff = _hlist(si, 'ff_weight', [0, 0, 0])
    pick = lambda lst, n: lst[n] if len(lst) > n else 0  # noqa: E731
    return dict(axis=axis, P=pid[0], I=pid[1], D=pid[2], F=pick(ff, axis),
                dMax=pick(_hlist(si, 'd_max', [0, 0, 0]), axis), adrc=flown_with_adrc(si))
