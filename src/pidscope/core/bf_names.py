"""The CLI names of the filter settings the simulator writes, per Betaflight release, read from each release's
cli/settings.c (4.1 has 4.0's, 4.4 to 2026.6 have 4.3's). Before 4.3 the lowpasses, the RPM filter and the number
of dynamic notches went by other names; 4.0 and 4.1 set the dynamic notch's range by dyn_notch_range, no maximum."""
import re

_COMMON = ('gyro_notch1_hz', 'gyro_notch1_cutoff', 'gyro_notch2_hz', 'gyro_notch2_cutoff', 'dterm_notch_hz',
           'dterm_notch_cutoff', 'pid_process_denom')
_OLD_LPF = ('gyro_lowpass_type', 'gyro_lowpass_hz', 'gyro_lowpass2_type', 'gyro_lowpass2_hz', 'dterm_lowpass_type',
            'dterm_lowpass_hz', 'dterm_lowpass2_hz', 'dyn_notch_width_percent')
_V40 = _COMMON + _OLD_LPF + ('dterm_lowpass2_type', 'dyn_lpf_gyro_min_hz', 'dyn_lpf_gyro_max_hz',
                             'dyn_lpf_dterm_min_hz', 'dyn_lpf_dterm_max_hz', 'gyro_rpm_notch_harmonics',
                             'gyro_rpm_notch_q', 'gyro_rpm_notch_min', 'dyn_notch_q', 'dyn_notch_min_hz',
                             'dyn_notch_range')
NAMES = {
    '3.5.0': frozenset(_COMMON + _OLD_LPF),
    '4.0.0': frozenset(_V40),
    '4.2.0': frozenset(_V40 + ('dyn_notch_max_hz',)) - {'dyn_notch_range'},
    '4.3.0': frozenset(_COMMON + (
        'simplified_gyro_filter', 'simplified_dterm_filter', 'gyro_lpf1_type', 'gyro_lpf1_static_hz',
        'gyro_lpf1_dyn_min_hz', 'gyro_lpf1_dyn_max_hz', 'gyro_lpf2_type', 'gyro_lpf2_static_hz', 'dterm_lpf1_type',
        'dterm_lpf1_static_hz', 'dterm_lpf1_dyn_min_hz', 'dterm_lpf1_dyn_max_hz', 'dterm_lpf2_type',
        'dterm_lpf2_static_hz', 'rpm_filter_harmonics', 'rpm_filter_q', 'rpm_filter_min_hz',
        'rpm_filter_fade_range_hz', 'dyn_notch_count', 'dyn_notch_q', 'dyn_notch_min_hz', 'dyn_notch_max_hz')),
}
# a 4.3 name -> its name before 4.3 (the same meaning and unit); dyn_notch_count has none: 4.0-4.2 set one notch or
# two by dyn_notch_width_percent (0, or over 0: 8 the default)
ALIASES = {'gyro_lpf1_type': 'gyro_lowpass_type', 'gyro_lpf1_static_hz': 'gyro_lowpass_hz',
           'gyro_lpf1_dyn_min_hz': 'dyn_lpf_gyro_min_hz', 'gyro_lpf1_dyn_max_hz': 'dyn_lpf_gyro_max_hz',
           'gyro_lpf2_type': 'gyro_lowpass2_type', 'gyro_lpf2_static_hz': 'gyro_lowpass2_hz',
           'dterm_lpf1_type': 'dterm_lowpass_type', 'dterm_lpf1_static_hz': 'dterm_lowpass_hz',
           'dterm_lpf1_dyn_min_hz': 'dyn_lpf_dterm_min_hz', 'dterm_lpf1_dyn_max_hz': 'dyn_lpf_dterm_max_hz',
           'dterm_lpf2_type': 'dterm_lowpass2_type', 'dterm_lpf2_static_hz': 'dterm_lowpass2_hz',
           'rpm_filter_harmonics': 'gyro_rpm_notch_harmonics', 'rpm_filter_q': 'gyro_rpm_notch_q',
           'rpm_filter_min_hz': 'gyro_rpm_notch_min'}
_CURRENT = {old: new for new, old in ALIASES.items()}
# the names the table knows; any other (an advice's motor_poles) is left as it is
KNOWN = frozenset().union(*NAMES.values(), ALIASES, ALIASES.values(), {'dyn_notch_count'})


def release(fw):
    """The release of the table not newer than a 'Firmware revision' of Betaflight (the oldest one for an older
    version), None for another firmware."""
    m = re.search(r'Betaflight (\d+)\.(\d+)(?:\.(\d+))?', str(fw or ''))
    if not m:
        return None
    v = tuple(int(x or 0) for x in m.groups())
    tag = next(iter(NAMES))
    for t in NAMES:
        if tuple(int(x) for x in t.split('.')) <= v:
            tag = t
    return tag


def in_release(name, value, tag):
    """(name, value) as the release calls it, or None where it has no such setting (one the table does not know as
    it is)."""
    names = NAMES[tag]
    if name in names or name not in KNOWN:
        return name, value
    if ALIASES.get(name) in names:
        return ALIASES[name], value
    if name == 'dyn_notch_count' and 'dyn_notch_width_percent' in names:
        return 'dyn_notch_width_percent', 8 if float(value) >= 2 else 0
    return None


def current(name, value):
    """(name, value) in 4.3's names, from an older release's."""
    if name == 'dyn_notch_width_percent':
        return 'dyn_notch_count', 2 if float(value) > 0 else 1
    return _CURRENT.get(name, name), value
