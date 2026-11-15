"""The Filter Simulation window's building blocks (helpers of PSfilterSim). The window's type menu counts from 1
(1 PT1, 2 biquad, 3 PT2, 4 PT3; 0 or 0 Hz is off), unlike Betaflight's 0-based enum. A notch is given by its centre
and cutoff (no cutoff: 0.7 of the centre) or by its centre and Q x 100 (as dyn_notch_q)."""
import functools
import re

import numpy as np

from ..autotune.controller import bf_filters, freqz, notch_q
from ..octave import oround
from . import bf_names

TYPES = ('pt1', 'biquad', 'pt2', 'pt3')


def lfilter(b, a, x):
    from scipy import signal  # here, not on top: scipy.signal takes 1 s to import, the window opens without it

    return signal.lfilter(b, a, x)


def freqz_n(b, a, n, fs):
    """Octave's freqz(b, a, N, Fs): N points from 0 up to (not including) Fs/2, from FFTs of length 2N."""
    f = fs * np.arange(n) / (2 * n)
    H = np.fft.fft(np.asarray(b, float), 2 * n)[:n] / np.fft.fft(np.asarray(a, float), 2 * n)[:n]
    return H, f


def _lpf(kind_idx, hz, fs):
    if kind_idx == 0 or hz == 0 or kind_idx > len(TYPES):
        return None
    return bf_filters(TYPES[kind_idx - 1], hz, fs)


def _notch(center, cutoff, fs):
    if center == 0:
        return None
    if cutoff <= 0:
        cutoff = center * 0.7
    q = notch_q(center, cutoff)
    return bf_filters('notch', center, fs, q) if q > 0 else None


def _kept(H):
    """A response as it is kept: for whoever asks for the same filter again, so not to be written to."""
    H.flags.writeable = False
    return H


# each response kept by what it was made from. The chain is made again at every step of a Filters field, twice (the
# fields' and the log's), and transformed all its lowpasses and notches anew, 18 transforms a time, for the one
# filter that changed
@functools.lru_cache(maxsize=512)
def lpf_response(kind_idx, hz, fs, n):
    ba = _lpf(kind_idx, hz, fs)
    return _kept(np.ones(n, dtype=complex) if ba is None else freqz_n(*ba, n, fs)[0])


@functools.lru_cache(maxsize=512)
def notch_response(center, cutoff, fs, n):
    ba = _notch(center, cutoff, fs)
    return _kept(np.ones(n, dtype=complex) if ba is None else freqz_n(*ba, n, fs)[0])


@functools.lru_cache(maxsize=512)
def notch_response_q(center, q100, fs, n):
    if center == 0:
        return _kept(np.ones(n, dtype=complex))
    return _kept(freqz_n(*bf_filters('notch', center, fs, q100 / 100), n, fs)[0])


def _at_rate(ba, f, fs):
    """A filter run at fs (the PID loop's rate) on the gyro's grid f: none over its Nyquist."""
    H = np.ones(len(f), dtype=complex) if ba is None else freqz(*ba, f, fs)
    H[np.asarray(f) >= fs / 2] = np.nan
    return H


def lowpass_on(f, kind_idx, hz, fs):
    """A lowpass run at fs on the frequencies f (the gyro's grid), none over fs's Nyquist."""
    return _at_rate(_lpf(kind_idx, hz, fs), f, fs)


def apply_lpf(x, kind_idx, hz, fs):
    ba = _lpf(kind_idx, hz, fs)
    return np.asarray(x, float) if ba is None else lfilter(*ba, x)


def apply_notch(x, center, cutoff, fs):
    ba = _notch(center, cutoff, fs)
    return np.asarray(x, float) if ba is None else lfilter(*ba, x)


def apply_notch_q(x, center, q100, fs):
    if center == 0:
        return np.asarray(x, float)
    return lfilter(*bf_filters('notch', center, fs, q100 / 100), x)


def settings_from_header(si):
    """The simulator's starting point from the log header: filters as flown (menu index = BF enum + 1, 0 = off),
    the gyro loop rate and pid_process_denom (the D-term filters run at the PID loop's), the RPM filter's harmonics,
    Q, minimum, fade and weights where the header has them (else 3, 500, 100 Hz, 50 Hz, 100 %), the dynamic notch
    (count, Q, minimum, maximum; none without them), a 200 Hz motor line and 4 motors as the window starts. A
    dynamic LPF 1 (Betaflight 4.1+) is set at its minimum, the cutoff at no throttle, with its maximum, the cutoff
    at full throttle, in <key>_max (0: a static filter); Octave reads its static Hz, which the quad does not use
    then."""
    from ..io.params import filter_params
    from ..octave import str2double

    fp = filter_params(si)
    # a type past PT3 (INAV's LULU) is no linear filter: off
    menu = lambda t, hz: (0, 0) if hz == 0 or t > 3 else (int(t + 1), hz)  # noqa: E731
    h = dict(si)
    # INAV names its RPM filter rpm_gyro_* (harmonics 1 on the 7.0 log, read as Betaflight's default 3), off with
    # rpm_gyro_filter_enabled 0
    harm = str2double(h.get('rpm_filter_harmonics', h.get('rpm_gyro_harmonics', '')))
    if str2double(h.get('rpm_gyro_filter_enabled', '')) == 0:
        harm = 0
    q = str2double(h.get('rpm_filter_q', h.get('rpm_gyro_q', '')))
    # where the notches stop: Betaflight 4.3+'s minimum, fade and weight per harmonic, its defaults where the header
    # has none (100 Hz, 50 Hz, 100 % each)
    lo = str2double(h.get('rpm_filter_min_hz', h.get('rpm_gyro_min_hz', '')))
    fade = str2double(h.get('rpm_filter_fade_range_hz', ''))
    ws = tuple(str2double(x) for x in h.get('rpm_filter_weights', '').split(','))
    # the dynamic notch: dyn_notch_count from 4.3, before it two notches where dyn_notch_width_percent is over 0
    num = lambda k: str2double(h.get(k, ''))  # noqa: E731
    dmin, dcount = num('dyn_notch_min_hz'), num('dyn_notch_count')
    if dcount != dcount:
        dcount = (2 if num('dyn_notch_width_percent') > 0 else 1) if dmin > 0 else 0
    denom = num('pid_process_denom')
    denom = int(denom) if denom >= 1 else 1
    # Betaflight 2026.6.0-6.2 never run it on an exact 2 kHz PID loop (dyn_notch_at; such a log has FFT_FREQ all 0)
    m = re.search(r'Betaflight 2026\.6\.(\d+)', h.get('Firmware revision', ''))
    s = dict(fs=fp['gyro_rate_hz'] or 8000,
             gyro_lpf1=menu(fp['gyro_lpf1_type'], fp['gyro_lpf1_hz']),
             gyro_lpf2=menu(fp['gyro_lpf2_type'], fp['gyro_lpf2_hz']),
             dterm_lpf1=menu(fp['dterm_lpf1_type'], fp['dterm_lpf1_hz']),
             dterm_lpf2=menu(fp['dterm_lpf2_type'], fp['dterm_lpf2_hz']),
             gyro_notch1=(fp['gyro_notch1_hz'], fp['gyro_notch1_cut']),
             gyro_notch2=(fp['gyro_notch2_hz'], fp['gyro_notch2_cut']),
             dterm_notch=(fp['dterm_notch_hz'], fp['dterm_notch_cut']),
             rpm_base=200.0, rpm_harmonics=int(harm) if harm == harm else 3, rpm_q=q if q == q else 500.0,
             rpm_min=lo if lo == lo else 100.0, rpm_fade=fade if fade == fade else 50.0,
             rpm_weights=ws if len(ws) == 3 and all(w == w for w in ws) else (100.0, 100.0, 100.0),
             dyn_count=int(dcount), dyn_q=num('dyn_notch_q') if num('dyn_notch_q') > 0 else 300.0,
             dyn_min=dmin if dmin > 0 else 0.0, dyn_max=num('dyn_notch_max_hz') if num('dyn_notch_max_hz') > 0 else 0.0,
             pid_denom=denom, dyn_bug=bool(m and int(m.group(1)) <= 2), rpm_low=0.0, motors=4, gyro_lpf1_max=0,
             dterm_lpf1_max=0)
    for k in ('gyro', 'dterm'):
        lo, hi = fp[f'{k}_lpf1_dyn_min_hz'], fp[f'{k}_lpf1_dyn_max_hz']
        if lo > 0:
            s[f'{k}_lpf1'] = menu(fp[f'{k}_lpf1_type'], lo)
            s[f'{k}_lpf1_max'] = hi if hi > lo else 0
        s[f'{k}_lpf1_expo'] = fp[f'{k}_lpf1_dyn_expo']
    s.update(cli_settings(h))
    return s


def cli_settings(h):
    """What an advice may set besides the filters, as the log has it (fields in the Filters tab, not simulated but
    for bidirectional DShot): the blackbox rate in its release's setting (4.3+ blackbox_sample_rate 1/N from the
    header's P interval, before it blackbox_p_ratio), high resolution ON/OFF (4.4+; None without it), the fields the
    blackbox leaves out (bb_off, of the release's bb_flags; None without them), the motor poles (Betaflight's 14
    without them), dshot_bidir ON/OFF (None without it), the configurator's filter sliders ON/OFF (4.3+; None without
    them), the PID sliders' master multiplier x100 and their mode (4.3+; None without them), whether the header has
    the RPM filter's weights (4.3+). h: the header as a dict."""
    from ..octave import str2double

    rel = bf_names.release(h.get('Firmware revision'))
    p = str2double(h.get('P interval', ''))
    if rel == '4.3.0':
        name, rate = 'blackbox_sample_rate', f'1/{int(p)}' if p == p and p >= 1 else ''
    else:
        name, rate = 'blackbox_p_ratio', h.get('blackbox_p_ratio', '').strip()
    on_off = lambda k: None if k not in h else ('ON' if str2double(h[k]) == 1 else 'OFF')  # noqa: E731
    whole = lambda k: int(str2double(h[k])) if str2double(h.get(k, '')) >= 0 else None  # noqa: E731
    poles = str2double(h.get('motor_poles', ''))
    mult = lambda k: str2double(h.get(f'simplified_{k}_filter_multiplier', ''))  # noqa: E731
    flags, mask = bb_flags(h.get('Firmware revision')), str2double(h.get('fields_disabled_mask', ''))
    if mask != mask:
        flags = None
    return dict(bb_rate=rate, bb_rate_name=name, bb_hires=on_off('blackbox_high_resolution'),
                bb_flags=flags, bb_off=tuple(n for i, n in enumerate(flags) if int(mask) >> i & 1) if flags else None,
                motor_poles=int(poles) if poles == poles and poles > 0 else 14, dshot_bidir=on_off('dshot_bidir'),
                slider_gyro=on_off('simplified_gyro_filter'), slider_dterm=on_off('simplified_dterm_filter'),
                slider_gyro_mult=mult('gyro') if mult('gyro') > 0 else 100,
                slider_dterm_mult=mult('dterm') if mult('dterm') > 0 else 100,
                master=whole('simplified_master_multiplier'), pids_mode=whole('simplified_pids_mode'),
                has_weights='rpm_filter_weights' in h)


# blackbox_disable_<name> of each bit of the header's fields_disabled_mask, from 4.3 (blackbox_fielddefs.h,
# FlightLogFieldSelect_e): 4.5 added rpm and gyrounfilt, 2025.12 attitude (after gyro: the bits from acc on moved up
# one) and servos
_BB_43 = ('pids', 'rc', 'setpoint', 'bat', 'mag', 'alt', 'rssi', 'gyro', 'acc', 'debug', 'motors', 'gps')
BB_BITS = {(4, 3): _BB_43, (4, 5): _BB_43 + ('rpm', 'gyrounfilt'),
           (2025, 12): _BB_43[:8] + ('attitude',) + _BB_43[8:] + ('rpm', 'gyrounfilt', 'servos')}


def bb_flags(fw):
    """The fields a Betaflight release (its 'Firmware revision') can leave out of the blackbox, in the order of their
    bits in fields_disabled_mask; None before 4.3 or for another firmware."""
    m = re.search(r'Betaflight (\d+)\.(\d+)', str(fw or ''))
    if not m:
        return None
    v = (int(m.group(1)), int(m.group(2)))
    got = [names for at, names in BB_BITS.items() if at <= v]
    return got[-1] if got else None


# Betaflight's lowpass defaults the configurator's slider scales (gyro.h, pid.h): LPF 1 (its dynamic minimum, or its
# static Hz), LPF 1's dynamic maximum, LPF 2
SLIDER_HZ = {'gyro': (250, 500, 500), 'dterm': (75, 150, 150)}


def lowpasses(s, k):
    """Chain k's ('gyro', 'dterm') lowpasses in settings s: LPF 1, its full-throttle Hz, LPF 2."""
    return s[f'{k}_lpf1'], s.get(f'{k}_lpf1_max', 0), s[f'{k}_lpf2']


def slider_on(s, base, k):
    """s with chain k's lowpasses as the configurator's slider sets them when switched ON: the log's own where its
    slider was on (the slider set them), else Betaflight's defaults x the multiplier / 100, 1000 Hz at most, each one
    that is on (one off stays off; simplified_tuning.c)."""
    s = dict(s)
    if base.get(f'slider_{k}') == 'ON':
        for key, v in zip((f'{k}_lpf1', f'{k}_lpf1_max', f'{k}_lpf2'), lowpasses(base, k)):
            s[key] = v
        return s
    m = base.get(f'slider_{k}_mult', 100)
    lo, hi, lp2 = (min(1000, int(v * m // 100)) for v in SLIDER_HZ[k])
    kind, hz = s[f'{k}_lpf1']
    if kind and hz > 0:
        if dynamic(s, f'{k}_lpf1'):
            s[f'{k}_lpf1_max'] = hi
        s[f'{k}_lpf1'] = (kind, lo)
    kind, hz = s[f'{k}_lpf2']
    if kind and hz > 0:
        s[f'{k}_lpf2'] = (kind, lp2)
    return s


def dynamic(s, key):
    """Whether the lowpass key of settings s is dynamic: on, with a maximum over its minimum."""
    kind, lo = s[key]
    return bool(kind) and s.get(f'{key}_max', 0) > lo > 0


DYN_STEPS, DYN_HOLD_S = 100, 0.005  # Betaflight's mixer: the throttle in 1/100s, a new cutoff at most every 5 ms


def dyn_cutoff(throttle, lo, hi, expo):
    """Betaflight's dynamic lowpass cutoff at throttle 0..1: dynLpfCutoffFreq with an expo (4.3+), else
    dynThrottle's curve held at the minimum (4.1-4.2, and an expo of 0). lo at no throttle, hi at full."""
    t = np.asarray(throttle, float)
    if expo > 0:
        return (hi - lo) * (t * (1 - t) * expo / 10 + t) + lo
    return np.maximum(t * (1 - t * t / 3) * 1.5 * hi, lo)


def _dyn_segments(throttle, fs):
    """Where the cutoff changes, as Betaflight's mixer changes it: the throttle quantized to DYN_STEPS, the first
    level at the first sample, each next the first sample, DYN_HOLD_S after the last change, on another level.
    (start indices, levels 0..DYN_STEPS)."""
    q = np.rint(np.clip(np.asarray(throttle, float), 0, 1) * DYN_STEPS).astype(int)
    hold = max(1, int(round(DYN_HOLD_S * fs)))
    edges = np.flatnonzero(np.diff(q)) + 1  # where q leaves the level it had
    starts, levels = [0], [q[0]]
    i = hold
    while i < len(q):
        if q[i] == levels[-1]:
            k = np.searchsorted(edges, i, side='right')  # the first sample after i where q moves
            if k == len(edges):
                break
            i = edges[k]
            if q[i] == levels[-1]:
                continue
        starts.append(i)
        levels.append(q[i])
        i += hold
    return np.array(starts), np.array(levels)


def _lpf_varying(x, kind_idx, starts, hz, fs):
    """x through a lowpass whose cutoff is hz[j] from starts[j] on, its state kept across a change (Betaflight
    updates the gain in place: pt1FilterUpdateCutoff; PT2 and PT3 as its cascade of PT1s; a biquad from its last
    inputs and outputs)."""
    from scipy.signal import lfilter as lf
    from scipy.signal import lfiltic

    kind = TYPES[kind_idx - 1]
    ends = np.r_[starts[1:], len(x)]
    y = np.asarray(x, float)
    if kind in ('pt1', 'pt2', 'pt3'):
        n, corr = {'pt1': (1, 1.0), 'pt2': (2, 1.553773974), 'pt3': (3, 1.961459177)}[kind]
        for _ in range(n):
            out, last = np.empty_like(y), 0.0
            for a, b, f in zip(starts, ends, hz):
                if not 0 < f < fs / 2:
                    out[a:b] = y[a:b]
                else:
                    k = (1 / fs) / (1 / (2 * np.pi * f * corr) + 1 / fs)
                    out[a:b] = lf([k], [1.0, k - 1], y[a:b], zi=[(1 - k) * last])[0]
                last = out[b - 1]
            y = out
        return y
    out = np.empty_like(y)
    for a, b, f in zip(starts, ends, hz):
        bb, aa = bf_filters('biquad', f, fs)
        if len(aa) == 1:
            out[a:b] = y[a:b]
            continue
        zi = lfiltic(bb, aa, out[max(0, a - 2):a][::-1], y[max(0, a - 2):a][::-1])
        out[a:b] = lf(bb, aa, y[a:b], zi=zi)[0]
    return out


def _lpf1(x, s, key, fs, throttle):
    """LPF 1: dynamic, its cutoff following the throttle (0..1) where one is given, else at its minimum."""
    if throttle is None or not dynamic(s, key):
        return apply_lpf(x, *s[key], fs)
    starts, levels = _dyn_segments(throttle, fs)
    hz = dyn_cutoff(levels / DYN_STEPS, s[key][1], s[f'{key}_max'], s.get(f'{key}_expo', 0))
    return _lpf_varying(x, s[key][0], starts, hz, fs)


def phase_delay_ms(ph_deg, f):
    """How late a sine at each frequency comes out, in ms: -phase / (2 pi f), the phase in degrees; at 0 Hz, 0 / 0,
    the bin beside it. The group delay (-d phase / d omega) drew a spike of some 20 ms at each notch and a faded
    notch dipped to -10 ms; at the low end, where the window reads its delays, the two are the same."""
    f = np.asarray(f, float)
    with np.errstate(divide='ignore', invalid='ignore'):
        pd = -np.radians(ph_deg) / (2 * np.pi * f) * 1000
    pd[f == 0] = pd[1]
    return pd


def chain(s, nfft=4096):
    """The gyro and D-term chains for settings s (settings_from_header's keys): responses on freqz's grid, phase
    delays and the delays the window prints, read at the second bin (1 Hz at 8 kHz). Phases in degrees: the
    lowpasses unwrapped, the notches as the sum of each notch's phase (an unwrap of the cascade falls by 180 at every
    zero on the unit circle). The D-term filters at the PID loop's rate (fs / pid_denom), NaN over its Nyquist."""
    fs = s['fs']
    fp = fs / s.get('pid_denom', 1)
    lpf = lambda key: lpf_response(*s[key], fs, nfft)  # noqa: E731
    deg = lambda H: np.angle(H) * 180 / np.pi  # noqa: E731
    f = fs * np.arange(nfft) / (2 * nfft)  # freqz_n's grid, without its two transforms
    dlpf = lambda kind, hz: lowpass_on(f, kind, hz, fp)  # noqa: E731
    g_lpf = lpf('gyro_lpf1') * lpf('gyro_lpf2')
    d_lpf = dlpf(*s['dterm_lpf1']) * dlpf(*s['dterm_lpf2'])
    n1, n2 = notch_response(*s['gyro_notch1'], fs, nfft), notch_response(*s['gyro_notch2'], fs, nfft)

    def gyro_notches(line):
        """The static notches, then the RPM and the dynamic ones with the motors on this line."""
        on_line = dict(s, rpm_base=line)
        g, ph = n1 * n2, deg(n1) + deg(n2)
        for fc, w in rpm_stages(on_line):
            H = 1 + w * (notch_response_q(fc, s['rpm_q'], fs, nfft) - 1)
            g, ph = g * H ** s['motors'], ph + s['motors'] * deg(H)
        at = dyn_notch_at(on_line)
        if at is not None:
            H = notch_response_q(at, s['dyn_q'], fs, nfft)
            g, ph = g * H ** s['dyn_count'], ph + s['dyn_count'] * deg(H)
        return g, ph

    g_n, g_ph = gyro_notches(s['rpm_base'])
    d_n = _at_rate(_notch(*s['dterm_notch'], fp), f, fp)
    out = dict(f=f, gyro_lpf=g_lpf, dterm_lpf=d_lpf, gyro_notch=g_n, dterm_notch=d_n,
               gyro_lpf_ph=np.unwrap(np.angle(g_lpf)) * 180 / np.pi,
               dterm_lpf_ph=np.unwrap(np.angle(d_lpf)) * 180 / np.pi, gyro_notch_ph=g_ph, dterm_notch_ph=deg(d_n))
    for k in ('gyro_lpf', 'dterm_lpf', 'gyro_notch', 'dterm_notch'):
        out[k + '_pd'] = phase_delay_ms(out[k + '_ph'], f)
        out[k + '_delay_ms'] = float(out[k + '_pd'][1])
    out['gyro_delay_ms'] = out['gyro_lpf_delay_ms'] + out['gyro_notch_delay_ms']
    out['dterm_delay_ms'] = out['dterm_lpf_delay_ms'] + out['dterm_notch_delay_ms']
    # the gyro's notches again with the motors on the low-throttle line (rpm_low; 0: none), where an RPM minimum
    # acts: on the hover line a raise to under it changes nothing
    lo = s.get('rpm_low', 0)
    H, ph = gyro_notches(lo) if lo > 0 else (None, None)
    pd = None if H is None else phase_delay_ms(ph, f)
    out.update(gyro_notch_lo=H, gyro_notch_lo_ph=ph, gyro_notch_lo_pd=pd,
               gyro_notch_lo_delay_ms=None if H is None else float(pd[1]),
               gyro_delay_lo_ms=None if H is None else out['gyro_lpf_delay_ms'] + float(pd[1]))
    # a dynamic LPF 1 at full throttle, its maximum (the responses above are at its minimum, no throttle); None for
    # a static one
    for k in ('gyro', 'dterm'):
        H = None
        if dynamic(s, f'{k}_lpf1') and k == 'gyro':
            H = lpf_response(s[f'{k}_lpf1'][0], s[f'{k}_lpf1_max'], fs, nfft) * lpf(f'{k}_lpf2')
        elif dynamic(s, f'{k}_lpf1'):
            H = dlpf(s[f'{k}_lpf1'][0], s[f'{k}_lpf1_max']) * dlpf(*s[f'{k}_lpf2'])
        out[f'{k}_lpf_hi'] = H
        out[f'{k}_lpf_hi_ph'] = None if H is None else np.unwrap(np.angle(H)) * 180 / np.pi
        out[f'{k}_lpf_hi_pd'] = None if H is None else phase_delay_ms(out[f'{k}_lpf_hi_ph'], f)
        out[f'{k}_lpf_hi_delay_ms'] = None if H is None else float(out[f'{k}_lpf_hi_pd'][1])
    return out


LPF_MS, NOTCH_MS = 4, 100  # how long the row-4 step and impulse run through each column
NOISE = 0.03  # the "Add noise" amplitude


def _chains(s, x):
    """x through the gyro and D-term lowpasses (LPF2 then LPF1) and notches (notch 2, notch 1, each RPM harmonic
    once per motor, then the dynamic notches), as PSfilterSim filters its row 4. The D-term filters take every
    pid_denom-th sample, the PID loop's, and hold their output between."""
    fs = s['fs']
    n = max(int(s.get('pid_denom', 1)), 1)
    lp = lambda x, k, rate: apply_lpf(x, *s[k], rate)  # noqa: E731
    held = lambda y: np.repeat(y, n)[:len(x)]  # noqa: E731
    g_lpf = lp(lp(x, 'gyro_lpf2', fs), 'gyro_lpf1', fs)
    d_lpf = held(lp(lp(x[::n], 'dterm_lpf2', fs / n), 'dterm_lpf1', fs / n))
    g_n = apply_notch(apply_notch(x, *s['gyro_notch2'], fs), *s['gyro_notch1'], fs)
    for fc, w in rpm_stages(s):
        for _ in range(s['motors']):
            g_n = g_n + w * (apply_notch_q(g_n, fc, s['rpm_q'], fs) - g_n)
    at = dyn_notch_at(s)
    for _ in range(s['dyn_count'] if at is not None else 0):
        g_n = apply_notch_q(g_n, at, s['dyn_q'], fs)
    return g_lpf, d_lpf, g_n, held(apply_notch(x[::n], *s['dterm_notch'], fs / n))


def dyn_notch_dead(s):
    """Betaflight 2026.6.0-6.2 (dyn_bug) on an exact 2 kHz PID loop: 1.0f / (500 * 1e-6f) falls under the dynamic
    notch's 2000 Hz minimum and it never runs (#15710, fixed after 6.2). Another PID loop (pid_process_denom, as an
    advice proposes) runs it."""
    return bool(s.get('dyn_bug')) and round(1e6 / s['fs'] * s.get('pid_denom', 1)) == 500


def dyn_notch_at(s):
    """Where the dynamic notches sit, or None with none running: on the motor line, held at dyn_notch_min_hz when
    the line is out of min..max (dyn_notch_max_hz 0: no top), the way the filter advisor counts their delay; the
    quad's follow the gyro's peaks, the motors' in flight."""
    n, lo, hi = s.get('dyn_count', 0), s.get('dyn_min', 0), s.get('dyn_max', 0)
    if n <= 0 or lo <= 0 or dyn_notch_dead(s):
        return None
    line = s['rpm_base']
    return float(line) if lo <= line <= (hi or np.inf) else float(lo)


def rpm_stages(s):
    """[(centre Hz, weight)] of the RPM notches on the motor line as Betaflight (4.3+) sets them: harmonic k at k x the
    line, held at rpm_filter_min_hz and under 0.48 of the loop rate, its weight (rpm_filter_weights) faded from 0 at
    the minimum to whole at the minimum + rpm_filter_fade_range_hz; a notch blends its output with its input by the
    weight, and one at 0 is left out. Settings without the minimum: every harmonic whole. None with dshot_bidir OFF:
    without the motors' telemetry the RPM filter does nothing."""
    if s.get('dshot_bidir') == 'OFF':
        return []
    lo, fade, ws = s.get('rpm_min', 0), s.get('rpm_fade', 0), s.get('rpm_weights', (100, 100, 100))
    out = []
    for k in range(1, s['rpm_harmonics'] + 1):
        fk = s['rpm_base'] * k
        w = ws[min(k - 1, len(ws) - 1)] / 100 * (min(max((fk - lo) / fade, 0), 1) if fade > 0 else float(fk >= lo))
        if w > 0 and fk > 0:
            out.append((min(max(fk, lo), 0.48 * s['fs']), w))
    return out


def time_rows(s, mode='step', chirp=(0, 1000, 1.0), noise=False, seed=None):
    """PSfilterSim's row 4 for both columns: mode 'step' or 'impulse' (4 ms into the lowpasses, 100 ms into the
    notches; t in ms) or 'chirp' (the test chirp lo..hi Hz over dur s into both; t in s); with noise, the input with
    N(0, 0.03) added goes through as well. {'lpf': {t, input, gyro, dterm[, noisy_*], gyro_hi, dterm_hi},
    'notch': {...}}; the lowpasses at their minimum, and *_hi through a dynamic LPF1 at full throttle (None for a
    static one)."""
    fs = s['fs']
    out = {}
    rng = np.random.default_rng(seed)
    for col, ms in (('lpf', LPF_MS), ('notch', NOTCH_MS)):
        if mode == 'chirp':
            lo, hi, dur = chirp
            t = np.arange(int(oround(fs * dur))) / fs
            x = log_chirp(t, lo, dur, hi)
        else:
            n = int(oround(fs * ms / 1000))
            t = np.arange(n) / fs * 1000
            x = np.ones(n) if mode == 'step' else np.r_[1.0, np.zeros(n - 1)]
        g_lpf, d_lpf, g_n, d_n = _chains(s, x)
        r = dict(t=t, input=x, gyro=g_lpf if col == 'lpf' else g_n, dterm=d_lpf if col == 'lpf' else d_n)
        if noise:
            nx = x + rng.standard_normal(len(x)) * NOISE
            ng_lpf, nd_lpf, ng_n, nd_n = _chains(s, nx)
            r.update(noisy_input=nx, noisy_gyro=ng_lpf if col == 'lpf' else ng_n,
                     noisy_dterm=nd_lpf if col == 'lpf' else nd_n)
        if col == 'lpf':
            for k, i in (('gyro', 0), ('dterm', 1)):
                key = f'{k}_lpf1'
                r[f'{k}_hi'] = (_chains(dict(s, **{key: (s[key][0], s[f'{key}_max'])}), x)[i] if dynamic(s, key)
                                else None)
        out[col] = r
    return out


# the Test Signal window's sources: column prefix, the name it shows
TEST_SOURCES = (('gyroADC', 'Gyro'), ('axisP', 'P-term'), ('axisDpf', 'D-term prefilt'), ('axisD', 'D-term'),
                ('setpoint', 'Setpoint'), ('pidsum', 'PID sum'), ('piderr', 'PID error'))


def test_chain(x, s, source, fs, throttle=None):
    """A logged signal through the filters of settings s as PSTestSignalConfig filters it: gyro LPF1, LPF2, notch
    1, notch 2, and for a D-term source the D-term LPF1, LPF2 and notch after them. No RPM notches: their line
    follows the motors through the log, which a fixed setting cannot. throttle (0..1 per sample, the log's
    setpoint[3] / 1000): a dynamic LPF1 follows it as the quad's did; without it LPF1 stays at its minimum."""
    y = _lpf1(np.asarray(x, float), s, 'gyro_lpf1', fs, throttle)
    y = apply_lpf(y, *s['gyro_lpf2'], fs)
    y = apply_notch(y, *s['gyro_notch1'], fs)
    y = apply_notch(y, *s['gyro_notch2'], fs)
    if source in ('axisDpf', 'axisD'):
        y = _lpf1(y, s, 'dterm_lpf1', fs, throttle)
        y = apply_lpf(y, *s['dterm_lpf2'], fs)
        y = apply_notch(y, *s['dterm_notch'], fs)
    return y


CLI_TYPES = ('PT1', 'BIQUAD', 'PT2', 'PT3')


def apply_set(s, sets, base=None):
    """A filter advice's CLI values (pidscope-ml's 'set', Betaflight 4.3+ names) on settings s: (a copy of s with
    what the simulator holds changed, {name: value} of the rest, which only the CLI text carries). A lowpass 1 whose
    dyn_min_hz is 0 is static, at its static Hz (off at 0); a static notch is its _hz and _cutoff (off at 0 Hz). The
    names of a release before 4.3 (the advisor's for such a log) taken as their 4.3 ones. A lowpass turned on with
    no type given takes base's (the log's) type, PT1 where it was off (Betaflight's default): "gyro_lpf2_static_hz
    500" says "PT1 500 Hz", and over a PT2 typed here it read as applied."""
    s, rest = dict(s), {}
    on_off = lambda v: 'ON' if str(v).upper() in ('ON', '1') else 'OFF'  # noqa: E731
    sets = dict(bf_names.current(name, v) for name, v in sets.items())
    for key in LPF_KEYS:
        if sets.get(f'{key}_static_hz') and f'{key}_type' not in sets and base is not None:
            sets[f'{key}_type'] = CLI_TYPES[max(int(base[key][0]), 1) - 1]
    for name, v in sets.items():
        notch, _, part = name.rpartition('_')
        if notch in NOTCH_KEYS and part in ('hz', 'cutoff'):
            hz, cut = s[notch]
            s[notch] = (v, cut) if part == 'hz' else (hz, v)
            continue
        key, _, what = name.rpartition('_lpf')
        key = f'{key}_lpf{what[:1]}'
        if key in LPF_KEYS and what[1:] == '_static_hz':
            continue  # after the dynamic range, which decides whether the static Hz is used
        if key in LPF_KEYS and what[1:] == '_type':
            t = str(v).upper()
            if t in CLI_TYPES:
                s[key] = (CLI_TYPES.index(t) + 1, s[key][1])
            continue
        if key in LPF_KEYS and what[1:] == '_dyn_min_hz':
            if v == 0:
                s[f'{key}_max'] = 0
            else:
                s[key] = (s[key][0] or 1, v)
        elif key in LPF_KEYS and what[1:] == '_dyn_max_hz':
            s[f'{key}_max'] = v
        elif name == 'rpm_filter_q':
            s['rpm_q'] = v
        elif name == 'rpm_filter_min_hz':
            s['rpm_min'] = v
        elif name == 'rpm_filter_fade_range_hz':  # 4.3 on (none before: commented out in an older log's CLI)
            s['rpm_fade'] = v
        elif name in ('blackbox_sample_rate', 'blackbox_p_ratio'):  # fields, not simulated (cli_settings)
            s['bb_rate'], s['bb_rate_name'] = str(v), name
        elif name == 'blackbox_high_resolution':
            s['bb_hires'] = on_off(v)
        elif name == 'motor_poles':
            s['motor_poles'] = int(v)
        elif name == 'rpm_filter_harmonics':
            s['rpm_harmonics'] = v
        elif name == 'rpm_filter_weights':  # "100,100,80", a weight per harmonic in %
            s['rpm_weights'] = tuple(float(x) for x in str(v).split(','))
        elif name == 'dshot_bidir':
            s['dshot_bidir'] = on_off(v)
        elif name.startswith('blackbox_disable_') and s.get('bb_flags'):
            off, n = set(s.get('bb_off') or ()), name[len('blackbox_disable_'):]
            (off.add if on_off(v) == 'ON' else off.discard)(n)
            s['bb_off'] = tuple(x for x in s['bb_flags'] if x in off)
        elif name == 'simplified_master_multiplier':
            s['master'] = int(v)
        elif name in SIM_NAMES:  # the dynamic notch and the PID loop
            s[SIM_NAMES[name]] = int(v) if name in ('dyn_notch_count', 'pid_process_denom') else v
        else:
            rest[name] = v
    for key in LPF_KEYS:
        v = sets.get(f'{key}_static_hz')
        if v is not None and not dynamic(s, key):
            s[key] = (0, 0) if v == 0 else (s[key][0] or 1, v)
    return s, rest


LPF_KEYS = ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2')
NOTCH_KEYS = ('gyro_notch1', 'gyro_notch2', 'dterm_notch')
# CLI names (4.3+) the simulator holds a field for besides the filters above: name -> settings key
SIM_NAMES = {'dyn_notch_count': 'dyn_count', 'dyn_notch_q': 'dyn_q', 'dyn_notch_min_hz': 'dyn_min',
             'dyn_notch_max_hz': 'dyn_max', 'pid_process_denom': 'pid_denom'}


def _lowpasses_differ(s, base, k):
    return any(s.get(x, 0) != base.get(x, 0) for x in (f'{k}_lpf1', f'{k}_lpf2', f'{k}_lpf1_max'))


RPM_CLI = (('rpm_harmonics', 'rpm_filter_harmonics'), ('rpm_q', 'rpm_filter_q'), ('rpm_min', 'rpm_filter_min_hz'),
           ('rpm_fade', 'rpm_filter_fade_range_hz'))


def _hz(v):
    return int(oround(v))


def _filter_cli(s, base=None):
    """[(section, name, value)] of the four lowpasses and the static notches in Betaflight's CLI names (4.3's): type
    and static Hz (an off one as PT1 at 0 Hz), LPF 1's dynamic range (dyn min 0 for a static one: with a dynamic one
    left on, the quad ignores the static Hz), the notches' centre and cutoff. Hz in whole numbers, as Betaflight
    takes them. With base (the log's), the configurator's filter slider before its lowpasses where it differs from the
    log's: as the Filters tab sets it (slider_gyro, slider_dterm), else OFF where a lowpass differs (left on, the
    configurator computes them again from its multiplier)."""
    out = []
    for title, keys in (('Gyro Lowpass', ('gyro_lpf1', 'gyro_lpf2')), ('Gyro Notch', ('gyro_notch1', 'gyro_notch2')),
                        ('D-term Lowpass', ('dterm_lpf1', 'dterm_lpf2')), ('D-term Notch', ('dterm_notch',))):
        k = keys[0].split('_')[0]
        if base is not None and 'Lowpass' in title:
            now = s.get(f'slider_{k}')  # as set in the Filters tab; unknown (no header line): OFF where they differ
            if now is None:
                now = 'OFF' if _lowpasses_differ(s, base, k) else None
            if now is not None and now != base.get(f'slider_{k}'):
                out.append((title, f'simplified_{k}_filter', now))
        for k in keys:
            a, b = s[k]
            if 'lpf' in k:
                out.append((title, f'{k}_type', CLI_TYPES[max(int(a), 1) - 1]))
                out.append((title, f'{k}_static_hz', _hz(b) if a else 0))
                if k.endswith('lpf1'):
                    dyn = dynamic(s, k)
                    out.append((title, f'{k}_dyn_min_hz', _hz(b) if dyn else 0))
                    if dyn:
                        out.append((title, f'{k}_dyn_max_hz', _hz(s[f'{k}_max'])))
            else:
                out.append((title, f'{k}_hz', _hz(a)))
                out.append((title, f'{k}_cutoff', _hz(b)))
    return out


def _log_value(header, name, new):
    """A setting as the log's header has it, an ON/OFF one's 0/1 as OFF/ON (None: not in the header)."""
    v = header.get(name)
    if v is not None and str(new).upper() in ('ON', 'OFF') and v.strip() in ('0', '1'):
        return ('OFF', 'ON')[int(v)]
    return v


def changes(s, base, extra=None, header=None):
    """What the simulator holds that differs from the log, [(section, CLI name, the log's value or None, the new
    value)] in 4.3's names: the filters, the slider off where a lowpass differs, the RPM filter, the dynamic notch and
    the PID loop, then extra ({name: value} of an applied advice the simulator has no field for, as the advice names
    them). Copy CLI writes them and nothing else: no line the Filters tab's fields do not show."""
    header = header or {}
    was = {name: v for _, name, v in _filter_cli(base)}
    out = []
    for title, name, v in _filter_cli(s, base):
        if name.startswith('simplified_'):
            old = base.get(f'slider_{name.split("_")[1]}') or _log_value(header, name, v)
            if old != v:  # a slider already off in the log: nothing to turn off
                out.append((title, name, old, v))
        elif was.get(name) != v:
            out.append((title, name, was.get(name), v))
    for key, name in RPM_CLI:
        if s.get(key) != base.get(key):
            out.append(('RPM Filter', name, None if base.get(key) is None else _hz(base[key]), _hz(s[key])))
    weights = lambda w: ','.join(str(_hz(x)) for x in w)  # noqa: E731
    if s.get('rpm_weights') and base.get('rpm_weights') and s['rpm_weights'] != base['rpm_weights']:
        out.append(('RPM Filter', 'rpm_filter_weights', weights(base['rpm_weights']), weights(s['rpm_weights'])))
    for name, key in SIM_NAMES.items():
        if s.get(key) != base.get(key):
            out.append(('Dynamic Notch, PID Loop', name, None if base.get(key) is None else _hz(base[key]),
                        _hz(s[key])))
    for key, name, title in (('bb_rate', s.get('bb_rate_name') or 'blackbox_sample_rate', 'Blackbox'),
                             ('bb_hires', 'blackbox_high_resolution', 'Blackbox'),
                             ('motor_poles', 'motor_poles', 'Motors'), ('dshot_bidir', 'dshot_bidir', 'Motors'),
                             ('master', 'simplified_master_multiplier', 'PID Sliders')):
        if s.get(key) not in (None, '') and s.get(key) != base.get(key):
            out.append((title, name, base.get(key), s[key]))
    if s.get('bb_off') is not None and base.get('bb_off') is not None:
        for n in s.get('bb_flags') or ():
            now, was = n in s['bb_off'], n in base['bb_off']
            if now != was:
                out.append(('Blackbox', f'blackbox_disable_{n}', ('OFF', 'ON')[was], ('OFF', 'ON')[now]))
    out += [('From the advice', name, _log_value(header, name, v), v) for name, v in (extra or {}).items()]
    return out


def cli(s, base=None, extra=None, release=None, header=None):
    """The simulator's filters as Betaflight CLI (PSfilterSim's Copy CLI), then save. Without base, all four lowpasses
    and the notches (and extra); with base (the log's settings), only what differs from it (changes): each line one
    the Filters tab lists.
    extra: {name: value} the simulator has no field for (an applied advice), written as they are.
    release: the log's Betaflight release (bf_names.release): the names as it has them; what it has not, said in a
    comment (the slider, 4.3+, left out). header: the log's settings, for the slider's value before."""
    rows = ([(t, n, v) for t, n, _, v in changes(s, base, extra, header)] if base is not None else
            _filter_cli(s) + [('From the advice', n, v) for n, v in (extra or {}).items()])
    out, last = ['# PIDscope Filter Sim -> BF CLI'], None
    for title, name, v in rows:
        if title != last:
            out.append(f'# {title}')
            last = title
        out.append(f'set {name} = {v}')
        if name == 'simplified_master_multiplier':
            out.append('simplified_tuning apply')  # the PIDs computed from the sliders: set alone, they stay
    out.append('save')
    if release is not None:
        out = [_in_release(line, release) for line in out]
    return '\n'.join(x for x in out if x is not None)


def _in_release(line, release):
    if not line.startswith('set '):
        return line
    name, _, v = line[4:].partition(' = ')
    got = bf_names.in_release(name, v, release)
    if got is not None:
        return f'set {got[0]} = {got[1]}'
    return None if name.startswith('simplified_') else f'# not in Betaflight {release[:3]}: {line}'


def log_chirp(t, f0, dur, f1):
    """sin of the log sweep f0 * beta^t, beta = (f1/f0)^(1/dur); f0 under 1 Hz reads 1, f1 at or under f0 reads
    f0 + 1."""
    f0 = 1 if f0 <= 0 else f0
    f1 = f0 + 1 if f1 <= f0 else f1
    beta = (f1 / f0) ** (1 / dur)
    return np.sin(2 * np.pi * f0 * (beta ** np.asarray(t, float) - 1) / np.log(beta))
