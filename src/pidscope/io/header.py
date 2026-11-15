"""The log header as the Octave PIDscope reads it.

setup_info      the "H" lines of one section as (name, value) pairs (PSimport)
section_of      the section number of a decoder CSV (PSimport)
firmware_version, debug_mode_indices, apply_high_res   (PSparseBFversion, PSdebugModeIndices, PSapplyHighRes)

A header line is a name up to its first run of colons and a value after it (Octave kept only lines with one run of
colons: "Firmware date" and "Log start datetime" were dropped); a section runs from its "Firmware version"/"Firmware
revision" line to the first end marker after it, else over its run of "H " lines.
"""
import functools
import os
import re
import threading

import numpy as np

END_MARKERS = ('throttle_boost_cutoff', 'debug_mode', 'motor_pwm_rate', 'use_unsynced_pwm', 'gyro_32khz_hardware_lpf',
               'gyro_hardware_lpf', 'yaw_deadband', 'deadband', 'pidsum_limit_yaw', 'pidsum_limit',
               'energyCumulative (mAh)', 'looptime')
_READING = threading.Lock()


def _lines(log_path):
    # textscan '%s' with Delimiter '\n': whole lines, leading blanks dropped, empty lines skipped
    with open(log_path, 'rb') as f:
        text = f.read().decode('latin-1')  # one decode of the whole file, not one per line
    return [s for s in (b.lstrip(' \b\t').rstrip('\r') for b in text.split('\n')) if s]


def _hits(lines, text):
    return [i for i, s in enumerate(lines) if text in s]


PRODUCT = 'H Product:Blackbox flight data recorder by Nicholas Sherlock'  # where the decoder starts a section


def sections(log_path):
    """[(first line, last line)] of every section's header, as PSimport finds them; numbered as the decoder numbers
    the sections, from each line ending in the Product line, and None for one cut before its firmware line."""
    lines = _lines(log_path)
    starts = _hits(lines, 'Firmware version') or _hits(lines, 'Firmware revision')
    ends = []
    for m in END_MARKERS:
        ends = _hits(lines, m)
        if ends:
            break
    # each start with the first end before the next start; a header cut short of the marker (a 14-section log with
    # sections 8 and 11 so), as KISS's without one, to the end of its run of "H " lines (frames that happen to
    # start "H " are not header): paired in order, every later section read another's header and the last ones none
    out = []
    for k, st in enumerate(starts):
        nxt = starts[k + 1] if k + 1 < len(starts) else len(lines)
        e = next((x for x in ends if st < x < nxt), None)
        if e is None:
            e = st
            while e + 1 < nxt and lines[e + 1].startswith('H '):
                e += 1
        out.append((st, e))
    # the decoder starts a section at each Product line, one that follows frame bytes on its line too; a session
    # whose header stops before its firmware line is one there and none here, so every later section read another's
    # header and the last ones none (a public 2026.12 log: "asked for log section 3 but ... holds 2")
    prods = [i for i, s in enumerate(lines) if s.endswith(PRODUCT)]
    if prods:
        bounds = prods + [len(lines)]
        out = [next(((st, e) for st, e in out if bounds[k] <= st < bounds[k + 1]), None) for k in range(len(prods))]
    return lines, out


def setup_info(log_path, section):
    """The (name, value) pairs of section `section` (1-based)."""
    st = os.stat(log_path)
    with _READING:  # the sections' CSVs are read side by side: the first thread reads the log, the others wait
        infos = _all_setup_info(os.fspath(log_path), st.st_size, st.st_mtime_ns)
    if section < 1 or section > len(infos):
        raise ValueError(f'asked for log section {section} but {os.fspath(log_path)} holds {len(infos)}')
    return list(infos[section - 1])


@functools.lru_cache(maxsize=4)
def _all_setup_info(log_path, size, mtime):
    """Every section's pairs from one read of the log (each section read it whole again: 0.56 s a time on a 30 MB
    log); size and time tell a changed file."""
    lines, secs = sections(log_path)
    infos = []
    for sec in secs:
        out = []
        for s in (lines[sec[0]:sec[1] + 1] if sec else ()):  # None: a header cut before its firmware line
            # the name up to the first colons, repeated ones counting as one ("H Craft name::WTD" on INAV), the value
            # the rest, its own colons kept
            parts = re.split(':+', s, maxsplit=1)
            if len(parts) == 2:
                k, v = parts
                if k[:2] == 'H ':
                    k = k[2:]
                out.append((k, v))
        infos.append(tuple(out))
    return tuple(infos)


def section_of(csv_path):
    """The decoder names each section <log>.NN.csv (and drops <log>.NN.gps.csv beside it)."""
    base = os.path.splitext(os.path.basename(os.fspath(csv_path)))[0]
    m = re.search(r'\.(\d+)$', base)
    if not m:
        raise ValueError(f'cannot tell which log section "{base}" belongs to')
    return int(m.group(1))


# header keys renamed between Betaflight versions: one row in a comparison (PSdispSetupInfo's list)
ALIASES = (('gyro_lowpass_type', 'gyro_lpf1_type'), ('gyro_lowpass_hz', 'gyro_lpf1_static_hz'),
           ('gyro_lowpass2_type', 'gyro_lpf2_type'), ('gyro_lowpass2_hz', 'gyro_lpf2_static_hz'),
           ('dterm_lowpass_type', 'dterm_lpf1_type'), ('dterm_lowpass_hz', 'dterm_lpf1_static_hz'),
           ('dterm_lowpass2_type', 'dterm_lpf2_type'), ('dterm_lowpass2_hz', 'dterm_lpf2_static_hz'),
           ('d_min', 'd_max'), ('feedforward_weight', 'ff_weight'), ('dshot_idle_value', 'motor_idle'),
           ('gyro_to_use', 'gyro_enabled_bitmask'))
_CANON = {k: pair[0] for pair in ALIASES for k in pair}


def compare_setups(setups):
    """Several logs' header lines side by side (PSdispSetupInfo): [(key, [value or None per log], differs)], in
    the first log's order, then the lines only later logs have. A key renamed between versions (ALIASES) is one
    row, named as the first log that has it names it; values are compared without surrounding spaces."""
    per_log, order, names = [], [], {}
    for si in setups:
        d = {}
        for k, v in si:
            c = _CANON.get(k.strip(), k.strip())
            if c not in d:
                d[c] = v.strip()
            if c not in names:
                names[c] = k.strip()
                order.append(c)
        per_log.append(d)
    rows = []
    for c in order:
        vals = [d.get(c) for d in per_log]
        rows.append((names[c], vals, len(set(vals)) > 1))
    return rows


def values(si, name):
    return [v for k, v in si if k == name]


def firmware_version(si):
    """(type, major, minor); ('Unknown', 0, 0) without a firmware line."""
    ver = values(si, 'Firmware version') or values(si, 'Firmware revision')
    if not ver:
        return 'Unknown', 0, 0
    ver = ver[0].strip()
    ft = values(si, 'Firmware type')
    if ft:
        typ = ft[0].strip()
    else:
        words = ver.split()
        typ = words[0] if words else 'Unknown'
    tok = re.findall(r'(\d+)\.(\d+)\.(\d+)', ver) or re.findall(r'(\d+)\.(\d+)', ver)
    major = minor = 0
    for t in tok:
        if int(t[0]) >= 2:
            major, minor = int(t[0]), int(t[1])
            break
    if major == 0 and tok:
        major, minor = int(tok[0][0]), int(tok[0][1])
    return typ, major, minor


#                         GYRO_  GYRO_  RC_    FFT_   DSHOT_ RPM_   FEED-  CHIRP
#                         FILT   SCALED INTERP FREQ   RPM    FILTER FWD
_BF31 = (-1, 3, 9, -1, -1, -1, -1, -1)       # 3.1: the unfiltered gyro in GYRO (3); no dynamic notch
_BF32 = (-1, 8, 9, 21, -1, -1, -1, -1)       # 3.2: in NOTCH (8)
_BF33 = (-1, 6, 7, 17, -1, -1, -1, -1)       # 3.3: in NOTCH (6); its GYRO (3) before the lowpass
_BF34 = (3, 6, 7, 17, -1, -1, -1, -1)        # 3.4, 3.5
_BF40 = (3, 6, 7, 17, 47, 48, -1, -1)
_BF41 = (3, 6, 7, 17, 45, 46, -1, -1)        # 4.1, 4.2
_BF43 = (3, 6, 7, 17, 45, 46, 59, -1)        # 4.3-4.5; master's 4.6.0 until 954cc1da3
_BF46_S3 = (3, -1, 6, 16, 44, 45, 58, -1)    # 4.6.0 from 954cc1da3 (GYRO_SCALED out)
_BF46_S4 = (3, -1, 6, 16, 45, 46, 59, -1)    # from d244239f3 (OPTICALFLOW in at 28)
_BF2025 = (3, -1, 6, 16, 45, 46, 59, 97)     # from 899ce6731 (CHIRP), 2025.12
_BF2026 = (3, -1, 6, 16, 45, 46, 59, 96)
_INAV1 = (-1, 1, -1, -1, -1, -1, -1, -1)     # INAV 1.x-2.3: GYRO 1 (the gyro before its lowpass); 2.3's FFT_FREQ
#                                              (24: roll and pitch centres in debug 0, 1, gyro in 2, 3) not read
#                                              for want of a log to check it on
_INAV24 = (-1, 1, -1, -1, -1, 17, -1, -1)    # 2.4: RPM_FREQ (each motor's Hz) 17
_INAV25 = (-1, 1, -1, 20, -1, 17, -1, -1)    # 2.5: DYNAMIC_FILTER_FREQUENCY 20
_INAV3 = (-1, 1, -1, 19, -1, 16, -1, -1)     # 2.6-5.1: RPM_FREQ 16, DYNAMIC_FILTER_FREQUENCY 19
_NONE = (-1,) * 8                            # INAV 6.0 on: no gyro, notch or motor mode
_EMU = (3, 6, 7, 17, -1, -1, -1, -1)         # EmuFlight 0.3-0.4: 45, 46 are ANGLE, HORIZON
_RF = (3, 6, -1, 17, 45, -1, -1, -1)         # Rotorflight 4.3-4.6: DYN_NOTCH_FREQ 17 (x10), RPM_FILTER one notch's
_MODES = ('GYRO_FILTERED', 'GYRO_SCALED', 'RC_INTERPOLATION', 'FFT_FREQ', 'DSHOT_RPM_TELEMETRY', 'RPM_FILTER',
          'FEEDFORWARD', 'CHIRP')


def _bf46(revision, date):
    """The debug.h a master build saying 4.6.0 was made with: (positions, notch centres from debug 1) by its commit,
    else by its build date (a build holds no change dated after it)."""
    import datetime

    from . import bf46

    m = re.search(r'\(([0-9a-f]{7,})\)', revision or '')
    flags = None
    if m:
        hits = [f for h, f in (r.split() for r in bf46.COMMITS.split('\n') if r)
                if h.startswith(m.group(1)) or m.group(1).startswith(h)]
        flags = hits[0] if len(hits) == 1 else None
    if flags is None:
        # "Nov  5 2024 10:00:00", the month in English whatever the locale (strptime's %b follows the one Qt sets)
        months = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
        p = (date or '').split()
        try:
            built = datetime.date(int(p[2]), months.index(p[0]) + 1, int(p[1]))
        except (IndexError, ValueError):
            built = None
        flags = ''.join('1' if built is not None and built >= datetime.date.fromisoformat(d) else '0'
                        for _, d in bf46.CHANGES)
    table = _BF2025 if flags[4] == '1' else _BF46_S4 if flags[3] == '1' else _BF46_S3 if flags[2] == '1' else _BF43
    return table, flags[0] == '1'


def debug_mode_indices(fw_type, major, minor, revision='', date=''):
    """Positions in the firmware's debug mode enum (src/main/build/debug.h at its tags; -1 = the mode, or one that
    holds the same, does not exist), each firmware and version its own (Betaflight 4.3-4.5's read them all: INAV 7's
    debug_mode 6, VIBE, taken as the prefiltered gyro). GYRO_SCALED is the unfiltered gyro whatever its name there,
    RPM_FILTER each motor's Hz, FFT_FREQ the dynamic notch centres: from debug FFT_FIRST, times FFT_SCALE; with
    FFT_AXES debug k holds axis k's one centre (INAV 2.5-4.0), else the three are one axis's. revision, date: the
    header's, for master builds saying 4.6.0 (four tables by commit)."""
    fw = (fw_type or '').lower()
    first, scale, axes = 0, 1.0, False
    if fw == 'inav':
        v = (major, minor)
        table = (_NONE if v >= (6, 0) else _INAV3 if v >= (2, 6) else _INAV25 if v >= (2, 5) else
                 _INAV24 if v >= (2, 4) else _INAV1)
        axes = (2, 5) <= v < (4, 1)
    elif fw == 'emuflight':
        table = _EMU
    elif fw == 'rotorflight':
        table, scale = _RF, 0.1
    elif fw == 'betaflight' and major == 3:
        table = {1: _BF31, 2: _BF32, 3: _BF33}.get(minor, _BF34 if minor >= 4 else _BF31)
    elif fw == 'betaflight' and major == 4 and minor >= 6:
        table, new = _bf46(revision, date)
        first = 1 if new else 0
    elif fw == 'betaflight' and major >= 2025:
        table, first = (_BF2026 if major >= 2026 else _BF2025), 1
    elif fw == 'betaflight' and major == 4:
        table = _BF40 if minor < 1 else _BF41 if minor < 3 else _BF43
    else:
        table = _BF43  # KISS, FETTEC, QuickSilver, unknown: Octave's way
    idx = dict(zip(_MODES, table))
    idx.update(FFT_FIRST=first, FFT_SCALE=scale, FFT_AXES=axes)
    return idx


def in_mode(debug_idx, debug_mode, name):
    """Whether the log was taken in debug mode name: one its firmware has (-1, none, is never the log's)."""
    k = (debug_idx or {}).get(name, -1)
    return k >= 0 and debug_mode == k


def mode_name(debug_idx, debug_mode):
    """The name of the log's debug mode among those the window reads; None for another."""
    return next((k for k in _MODES if in_mode(debug_idx, debug_mode, k)), None)


_HIGH_RES = re.compile(r'^(gyroADC|gyroUnfilt|rcCommand)_\d+_$|^setpoint_[0-2]_$')


def apply_high_res(T, si):
    """Undo blackbox_high_resolution: BF logs gyroADC, gyroUnfilt, rcCommand and setpoint[0..2] times 10;
    setpoint[3] (the mixer throttle) is written without the scale."""
    for k, v in si:
        if k.strip() == 'blackbox_high_resolution':
            try:
                on = float(v.strip()) > 0
            except ValueError:
                on = False
            if not on:
                return T
            break
    else:
        return T
    for name in list(T):
        if _HIGH_RES.match(name) and np.issubdtype(np.asarray(T[name]).dtype, np.number):
            T[name] = T[name] / 10
    return T
