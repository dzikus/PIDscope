"""The log reading and the analyses compared with the Octave PIDscope on real logs.

A tool to compare with Octave when that is wanted, not a check of the program: the port was held to Octave number
for number while it was being ported, and has since been made more correct than it on purpose
(docs/FIRMWARE_SUPPORT.md), so a log that differs here is no fault and the suite is not kept green. It knows two of
those differences (the log rate as written, Betaflight's motor percent) and the Freq x Throttle axis
(octave_thr_freq); the others show as failures.

PIDSCOPE_REF names a directory made by tools/parity_flight.sh on x2: sample.tsv (id, log, inav) and <id>/ with
the Octave results (status.txt, NN.mat per section). Without it the test is skipped.
"""
import csv
import math
import os
import re

import numpy as np
import pytest

REF = os.environ.get('PIDSCOPE_REF')
pytestmark = pytest.mark.parity


def rows():
    if not REF:
        return []
    with open(os.path.join(REF, 'sample.tsv')) as f:
        return [r for r in csv.reader(f, delimiter='\t')]


def ostr(v):
    """An Octave string field: '' comes back from loadmat as an empty array."""
    return v if isinstance(v, str) else ''


def same_number(a, b):
    a, b = float(a), float(b)
    return (math.isnan(a) and math.isnan(b)) or a == b


def octave_cells(c):
    a = np.asarray(c, dtype=object)
    if a.size == 0:
        return []
    a = a.reshape(-1, 2) if a.ndim == 1 else a
    return [(str(k), '' if isinstance(v, np.ndarray) and v.size == 0 else str(v)) for k, v in a]


def column_diff(name, py, oc):
    """None when equal, else a short description."""
    oc = np.atleast_1d(np.asarray(oc))
    py = np.asarray(py)
    if py.dtype == object or oc.dtype == object or oc.dtype.kind in 'US':
        p = [str(x) for x in py]
        o = [str(x) for x in oc.ravel()]
        return None if p == o else f'{name}: text differs ({len(p)} vs {len(o)} rows)'
    oc = oc.astype(float).ravel()
    if py.shape != oc.shape:
        return f'{name}: {py.shape} vs {oc.shape}'
    bad = ~((py == oc) | (np.isnan(py) & np.isnan(oc)))
    if not bad.any():
        return None
    with np.errstate(divide='ignore', invalid='ignore'):
        rel = np.nanmax(np.abs(py[bad] - oc[bad]) / np.maximum(np.abs(oc[bad]), 1e-300))
    if rel < 1e-9:
        return None  # summation order (cumsum, median of floats); far below any plot or metric
    return f'{name}: {bad.sum()} of {py.size} differ, max rel {rel:.3g}'


@pytest.mark.parametrize('row', rows(), ids=lambda r: r[0])
def test_flight_matches_octave(row):
    from scipy.io import loadmat

    from pidscope.io import load_log

    rid, log, inav = row
    ref = os.path.join(REF, rid)
    sf = os.path.join(ref, 'status.txt')
    status = open(sf).read().strip() if os.path.exists(sf) else ''
    if not status:
        pytest.skip('Octave did not finish this log (time limit)')
    try:
        flights = load_log(log, inav=inav == '1', every_column=True)  # Octave's import keeps them all
        err = None
    except Exception as e:  # noqa: BLE001 - compared with Octave's failure below
        flights, err = [], repr(e)
    if status.startswith('error'):
        known = [b for b in OCTAVE_BUGS if b in status]
        if known and flights:
            pytest.xfail(f'Octave bug ({known[0]}); Python reads {len(flights)} sections')
        assert not flights, f'Octave failed ({status}) but Python read {len(flights)} sections'
        return
    assert err is None, f'Python failed: {err}'
    n = int(status.split()[1])
    assert len(flights) == n, f'{len(flights)} sections vs Octave {n}'
    problems = []
    for L in flights:
        # the analyses compared on Octave's log rate, rounded to 0.1 kHz: ours is the rate as written (on purpose,
        # docs/FIRMWARE_SUPPORT.md), which moves every frequency of a log off the 0.1 kHz steps
        from pidscope.octave import oround
        L.lograte = oround(L.lograte * 10) / 10
        # and on Octave's motor percent, x / 2000: ours is over the header's motorOutput (on purpose, the same doc)
        if L.motor_range:
            lo, hi = L.motor_range
            for c in [c for c in L.T if c.startswith('motor_')]:
                L.T[c] = (L.T[c] / 100 * (hi - lo) + lo) / 20
        m_ = re.search(r'\.(\d+)\.csv$', L.name)
        sec = m_.group(1) if m_ else '01'  # an ArduPilot .bin is one flight
        R = loadmat(os.path.join(ref, sec + '.mat'), simplify_cells=True)
        # the pairs Octave keeps: ours also reads a value with colons of its own (Firmware date, Log start datetime)
        if octave_cells(R['SetupInfo']) != [p for p in L.setup_info if ':' not in p[1]]:
            problems.append(f'{sec}: SetupInfo differs')
        for py_name, oc_name in (('lograte', 'lograte'), ('fw_major', 'fwMajor'), ('fw_minor', 'fwMinor'),
                                 ('debug_mode', 'debugmode'), ('gyro_debug_axis', 'gyroDebugAxis')):
            if not same_number(getattr(L, py_name), R[oc_name]):
                problems.append(f'{sec}: {py_name} {getattr(L, py_name)} vs {R[oc_name]}')
        for py_name, oc_name in (('fw_type', 'fwType'), ('roll_pidf', 'rollPIDF'), ('pitch_pidf', 'pitchPIDF'),
                                 ('yaw_pidf', 'yawPIDF')):
            o = R[oc_name] if isinstance(R[oc_name], str) else ''
            if getattr(L, py_name) != o:
                problems.append(f'{sec}: {py_name} {getattr(L, py_name)!r} vs {o!r}')
        rf = None if R['rfMotorCount'] == -1 else int(R['rfMotorCount'])
        if L.rf_motor_count != rf:
            problems.append(f'{sec}: rf_motor_count {L.rf_motor_count} vs {rf}')
        T = R['T']
        if set(T) != set(L.T):
            problems.append(f'{sec}: columns only in Python {sorted(set(L.T) - set(T))}, '
                            f'only in Octave {sorted(set(T) - set(L.T))}')
        for c in sorted(set(T) & set(L.T)):
            d = column_diff(c, L.T[c], T[c])
            if d:
                problems.append(f'{sec}: {d}')
        if 'step' in R:
            problems += [f'{sec}: {p}' for p in step_diff(L, R['step'])]
        if 'chirp' in R:
            problems += [f'{sec}: {p}' for p in chirp_diff(L, R['chirp'])]
        if 'spec' in R:
            problems += [f'{sec}: {p}' for p in spec_diff(L, R['spec'])]
        if 'piderr' in R:
            problems += [f'{sec}: {p}' for p in piderr_diff(L, R['piderr'])]
        if 'stats' in R:
            problems += [f'{sec}: {p}' for p in stats_diff(L, R['stats'])]
        if 'delays' in R:
            problems += [f'{sec}: {p}' for p in delays_diff(L, R['delays'])]
        if 'motor' in R:
            problems += [f'{sec}: {p}' for p in motor_diff(L, R['motor'])]
    assert not problems, '\n'.join(problems[:30])


def db_diff(name, py, oc, atol=1e-6):
    """Spectra in dB compared absolutely (1e-6 dB); amplitudes with rtol 1e-9; -Inf (log of an all-zero bin) must
    match exactly."""
    oc = np.atleast_1d(np.asarray(oc, dtype=float))
    py = np.asarray(py, dtype=float)
    if py.size == 0 and oc.size == 0:
        return None
    if py.shape != oc.shape and py.ravel().shape == oc.ravel().shape:
        oc = oc.reshape(py.shape)
    if py.shape != oc.shape:
        return f'{name}: shape {py.shape} vs {oc.shape}'
    same = (py == oc) | (np.isnan(py) & np.isnan(oc))
    with np.errstate(invalid='ignore'):
        close = np.abs(py - oc) <= atol + 1e-9 * np.abs(oc)
    bad = ~(same | close)
    worst = np.nanmax(np.abs(py - oc)[bad]) if bad.any() else 0.0
    return None if not bad.any() else f'{name}: {bad.sum()} of {py.size} differ, max {worst:.3g}'


def motor_diff(L, ref):
    from pidscope.core import motor_noise
    from pidscope.core.step import default_trim

    t0, t1 = default_trim(L)
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    try:
        r = motor_noise.analyse(L.T, sel, L.lograte * 1000)
    except ValueError as e:
        return [] if 'motor' in ostr(ref['error']).lower() else [f'motor: Python failed ({e}), Octave did not']
    if ostr(ref['error']):
        return [f'motor: Octave failed ({ref["error"]}), Python did not']
    out = []
    for name, p, o in (('rms', r['rms_db'], ref['rms']), ('bands', r['band_db'], ref['bands'])):
        d = db_diff(f'motor {name}', p, o, atol=1e-9)
        if d:
            out.append(d)
    coh = np.array([[c for c in g['Cxy']] for g in r['coherence']])
    oc = np.asarray(ref['coh'], dtype=float).reshape(coh.shape) if np.size(ref['coh']) == coh.size else ref['coh']
    d = db_diff('motor coherence', coh, oc, atol=1e-9)
    if d:
        out.append(d)
    return out


def delays_diff(L, ref):
    from pidscope.core import delays
    from pidscope.core.step import default_trim

    t0, t1 = default_trim(L)
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    d = delays.filter_delays(L.T, sel, L.lograte, L.debug_mode, L.debug_idx, L.fw_major)
    num = lambda v: math.nan if v is None else float(v)  # noqa: E731
    got = [num(d['gyro_filter_ms']), num(d['sp_smoothing_ms']), *d['sp_gyro_ms'], num(d['dterm_filter_ms']),
           d['gyro_phase_deg'], d['dterm_phase_deg']]
    want = [ref['gyro'], ref['sp'], *np.atleast_1d(ref['spgyro']), ref['dterm'], ref['gphase'], ref['dphase']]
    out = []
    # without the prefiltered gyro Octave measures the gyro filter and setpoint smoothing against debug[0], whatever
    # is in it; Python leaves them unmeasured (docs/FIRMWARE_SUPPORT.md, gap 5), and the gyro filter's phase with them
    unlike = {'gyro', 'sp', 'gphase'} if 'gyroPrefilt_0_' not in L.T else set()
    for name, a, b in zip(('gyro', 'sp', 'spgyro R', 'spgyro P', 'spgyro Y', 'dterm', 'gphase', 'dphase'), got, want):
        if name in unlike:
            continue
        b = float(np.asarray(b, dtype=float).ravel()[0]) if np.size(b) else math.nan
        # num2str prints 4 significant digits past the integer part; the number it reads back is what is compared
        if not ((math.isnan(a) and math.isnan(b)) or abs(a - b) <= 1e-4 * max(1, abs(b))):
            out.append(f'delays {name}: {a} vs Octave {b}')
    return out


def stats_diff(L, ref):
    from pidscope.core import stats
    from pidscope.core.step import default_trim

    if ostr(ref['error']):
        return [f'stats: Octave failed ({ref["error"]})']
    t0, t1 = default_trim(L)
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    out = []
    H = np.vstack([h['y'] if h['y'] is not None else np.full(101, np.nan) for h in stats.stick_histograms(L.T, sel)])
    r = db_diff('stats hist', H, ref['hist'], atol=1e-12)
    if r:
        out.append(r)
    g = stats.mean_sd(L.T, sel)
    M = np.full((8, 4), np.nan)
    S = np.full((8, 4), np.nan)
    for i, (_, _, label, _) in enumerate(stats.GROUPS):
        M[i, :len(g[label]['mean'])] = g[label]['mean']
        S[i, :len(g[label]['sd'])] = g[label]['sd']
    for name, p, o in (('means', M, ref['means']), ('sds', S, ref['sds'])):
        r = db_diff(f'stats {name}', p, o, atol=1e-9)
        if r:
            out.append(r)
    return out


def piderr_diff(L, ref):
    from pidscope.core import piderr
    from pidscope.core.step import default_trim

    if ostr(ref['error']):
        return [f'piderr: Octave failed ({ref["error"]})']
    t0, t1 = default_trim(L)
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    out = []
    d = piderr.distribution(L.T, sel, 100)
    for name, p, o in (('y', np.vstack([x['y'] for x in d]), ref['y']), ('sd', [x['sd'] for x in d], ref['sd'])):
        r = db_diff(f'piderr {name}', p, o, atol=1e-9)
        if r:
            out.append(r)
    m, se = piderr.error_vs_stick(L.T, sel)
    for name, p, o in (('m', m, ref['m']), ('se', se, ref['se'])):
        r = db_diff(f'piderr {name}', p, o, atol=1e-9)
        if r:
            out.append(r)
    try:
        _, p, s = piderr.kstest2(d[0]['y'], d[1]['y'])
    except ValueError:
        p = s = math.nan
    for name, a, b in (('ks p', p, ref['ksp']), ('ks d', s, ref['ksd'])):
        b = float(np.asarray(b, dtype=float).ravel()[0]) if np.size(b) else math.nan
        if not ((math.isnan(a) and math.isnan(b)) or abs(a - b) <= 1e-9 * max(1, abs(b))):
            out.append(f'piderr {name}: {a} vs Octave {b}')
    return out


def psd_diff(name, py, oc):
    """A PSD in dB: equal to 1e-6 dB, or, where it differs, by less than 1e-9 of the array's peak power. The bins
    that fail the first test sit 70-250 dB under the peak (the Nyquist bin of an integer-valued gyro, where the FFT
    sums nearly equal values of opposite sign and FFTW and numpy round differently)."""
    d = db_diff(name, py, oc)
    if d is None:
        return None
    oc = np.atleast_1d(np.asarray(oc, dtype=float)).reshape(np.shape(py))
    py = np.asarray(py, dtype=float)
    with np.errstate(over='ignore', invalid='ignore'):
        lp, lo = 10 ** (py / 10), 10 ** (oc / 10)
        floor = 1e-9 * np.nanmax(lo[np.isfinite(lo)]) if np.isfinite(lo).any() else 0
        ok = (py == oc) | (np.isnan(py) & np.isnan(oc)) | (np.abs(py - oc) <= 1e-6) | (np.abs(lp - lo) <= floor)
    return None if ok.all() else d


def spec_diff(L, ref):
    from pidscope.core import spectrum
    from pidscope.core.step import default_trim

    out = []
    if ostr(ref['error']):
        out.append(f'spec: Octave failed ({ref["error"]})')
        return out
    t0, t1 = default_trim(L)
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    d2 = ref['d2'] if isinstance(ref['d2'], list) else ([ref['d2']] if isinstance(ref['d2'], dict) else [])
    py = {(s['signal'], spectrum.AXES.index(s['axis'])): s for s in spectrum.spec_all(L, (t0, t1))}
    if len(py) != len(d2):
        out.append(f'spec d2: {len(py)} curves vs Octave {len(d2)}')
    for oc in d2:
        s = py.get((oc['signal'], int(oc['axis'])))
        if s is None:
            out.append(f'spec d2 {oc["signal"]} {oc["axis"]}: missing in Python')
            continue
        for k in ('f', 'amp'):
            d = (psd_diff if k == 'amp' else db_diff)(f'spec d2 {oc["signal"]} {oc["axis"]} {k}', s[k], oc[k])
            if d:
                out.append(d)
    thr = ref['thr'] if isinstance(ref['thr'], list) else [ref['thr']]
    throt = L.T['setpoint_3_'][sel] / 10
    for oc in thr:
        a = int(oc['axis'])
        dat = L.T[f'gyroADC_{a}_'][sel]
        try:
            fP, aP = spectrum.thr_spec(throt, dat, L.lograte, True)
            fA, aA = spectrum.thr_spec(throt, dat, L.lograte, False)
            # Octave's axis for the comparison (octave_thr_freq), and for what it read off that axis
            fP, fA = octave_thr_freq(fP, throt, dat, L.lograte), octave_thr_freq(fA, throt, dat, L.lograte)
            fund, _ = spectrum.estimate_rpm(fP[0], aP, 3)
            tpa = spectrum.tpa_detect(aP, fP[0], True)
        except Exception as e:  # noqa: BLE001
            if not ostr(oc['error']):
                out.append(f'thr {a}: Python failed ({e!r}), Octave did not')
            continue
        if ostr(oc['error']):
            out.append(f'thr {a}: Octave failed ({oc["error"]}), Python did not')
            continue
        for name, p, o in (('freqP', fP, oc['freqP']), ('ampP', aP, oc['ampP']), ('freqA', fA, oc['freqA']),
                           ('ampA', aA, oc['ampA']), ('fund', fund, oc['fund'])):
            d = (psd_diff if name == 'ampP' else db_diff)(f'thr {a} {name}', p, o)
            if d:
                out.append(d)
        t = np.atleast_1d(np.asarray(oc['tpa'], dtype=float))
        if t.size == 3 and (bool(tpa[0]) != bool(t[0]) or tpa[1] != t[1] or abs(tpa[2] - t[2]) > 1e-6):
            out.append(f'thr {a} tpa: {tpa} vs Octave {tuple(t)}')
    tf = ref['tf']
    if isinstance(tf, dict):
        Tm, F, S = spectrum.time_freq(L.T['gyroADC_0_'][sel], L.lograte, 5, 2)
        for name, p, o in (('Tm', Tm, tf['Tm']), ('F', F, tf['F']), ('S', S, tf['S'])):
            d = (psd_diff if name == 'S' else db_diff)(f'tf {name}', p, o)
            if d:
                out.append(d)
    return out


def octave_thr_freq(freq, throt, dat, F):
    """thr_spec's frequencies as PSthrSpec names them, one bin up on the rows flown. An Octave behaviour the port
    does not copy: PSthrSpec's amplitudes start at the DC bin (psdx(1 : N / 2)) and its axis at the bin after it
    (Fs = (F * 1000) * (1 : (N / 2)) / N), so its map reads 3.33 Hz high, a bin over the motors' lines; the port's
    axis starts at 0 Hz. The amplitudes are the same, and PSestimateRPM and PStpaDetect read off Octave's axis give
    Octave's numbers."""
    from pidscope.core import spectrum

    out = np.zeros_like(freq)
    n = freq.shape[1]
    N = int(round(F * 1000 * spectrum.SEGMENT_S))
    flown = spectrum.rows_flown(spectrum.throttle_segments(throt, F, len(dat)))
    out[flown] = (F * 1000) * np.arange(1, n + 1) / N
    return out


def complex_diff(name, py, oc, band=None, rtol=1e-6):
    """Bins compared inside the trusted band only: outside it the estimates are ratios of near-zero spectra, where
    FFTW and numpy's FFT round differently (seen up to 1e-4 relative there, 1e-7 inside)."""
    oc = np.atleast_1d(np.asarray(oc)).ravel()
    if py is None:
        return None if oc.size == 0 else f'{name}: missing in Python'
    py = np.asarray(py).ravel()
    if py.shape != oc.shape:
        return f'{name}: {py.shape} vs {oc.shape}'
    m = np.ones(py.shape, bool) if band is None else band
    with np.errstate(divide='ignore', invalid='ignore'):
        d = np.abs(py[m] - oc[m])
        rel = d / np.abs(oc[m])
        floor = 1e-8 * np.nanmax(np.abs(oc[m])) if m.any() else 0.0
    # near a zero of the curve the relative error means nothing: G_ff on galina_8 (feedforward active in 7% of the
    # run) differs 6e-4 relative there, 5e-11 of its peak
    bad = ~(rel <= rtol) & ~(d <= floor) & ~((py[m] == oc[m]) | (np.isnan(py[m]) & np.isnan(oc[m])))
    return (None if not bad.any() else
            f'{name}: {bad.sum()} of {m.sum()} bins in band differ, max rel {np.nanmax(rel):.3g}')


def chirp_diff(L, ref):
    from pidscope.chirp.identify import identify_chirp

    out = []
    ref = ref if isinstance(ref, list) else [ref]
    fs = 1000 * L.lograte
    sel = (L.tta > L.tta[0] + 2e6) & (L.tta < L.tta[-1] - 1e6)
    for a, oc in enumerate(ref):
        ax = ('Roll', 'Pitch', 'Yaw')[a]
        try:
            py = identify_chirp(L.T, L.setup_info, fs, sel, a)
        except Exception as e:  # noqa: BLE001
            if not ostr(oc['error']):
                out.append(f'chirp {ax}: Python failed ({e!r}), Octave did not')
            continue
        if ostr(oc['error']):
            if "no member 'i0'" in oc['error'] and not py.ok:
                continue  # Octave bug: an empty window (log under 3 s) crashes PSidentifyChirp; Python says no chirp
            out.append(f'chirp {ax}: Octave failed ({oc["error"]}), Python did not')
            continue
        if bool(py.ok) != bool(oc['ok']) or py.msg != (oc['msg'] if isinstance(oc['msg'], str) else ''):
            out.append(f'chirp {ax}: ok/msg {py.ok} {py.msg!r} vs {oc["ok"]} {oc["msg"]!r}')
            continue
        if not py.ok:
            continue
        if (py.i0 + 1, py.i1 + 1, py.nSeg) != (int(oc['i0']), int(oc['i1']), int(oc['nSeg'])):
            out.append(f'chirp {ax}: window {py.i0 + 1}..{py.i1 + 1} n{py.nSeg} vs '
                       f'{oc["i0"]}..{oc["i1"]} n{oc["nSeg"]}')
            continue
        f = np.atleast_1d(np.asarray(oc['freq'], dtype=float)).ravel()
        lo = float(oc['fTrustLo']) if np.size(oc['fTrustLo']) and np.isfinite(oc['fTrustLo']) else 2.0
        band = (f > max(2.0, lo)) & (f <= float(oc['fTrust']))
        for k in ('freq', 'G_track', 'C_track', 'G_plant', 'G_uw', 'C_uw', 'G_ff'):
            d = complex_diff(f'chirp {ax} {k}', getattr(py, k), oc[k], None if k == 'freq' else band)
            if d:
                out.append(d)
        for k in ('fTrust', 'fTrustLo', 'fStart', 'fReached', 'durSec', 'gyroVar', 'satFrac', 'thrStd', 'FsPid'):
            a_ = float(getattr(py, k)) if getattr(py, k) is not None else math.nan
            b_ = float(np.asarray(oc[k], dtype=float).ravel()[0]) if np.size(oc[k]) else math.nan
            if not ((math.isnan(a_) and math.isnan(b_)) or abs(a_ - b_) <= 1e-9 * max(1.0, abs(b_))):
                out.append(f'chirp {ax} {k}: {a_} vs Octave {b_}')
        if 'gateOk' in oc:
            out += [f'chirp {ax}: {p}' for p in tune_diff(py, oc)]
    return out


EXPERT = dict(pmTarget=42, pClamp=[0.25, 3.5], dClamp=[0.6, 3.5])


def tune_diff(id_, oc):
    from pidscope.autotune.gates import autotune_gates
    from pidscope.autotune.search import autotune_search

    out = []
    id_.fp = dict(id_.fp, throttle=None)  # Octave takes a dynamic D-term lowpass at its static Hz
    ok, msgs, _ = autotune_gates(id_)
    om = oc['gateMsgs'] if isinstance(oc['gateMsgs'], str) else ''
    if bool(ok) != bool(oc['gateOk']) or '; '.join(msgs) != om:
        out.append(f'gates {ok} {msgs} vs Octave {oc["gateOk"]} {om!r}')
    for name, opt in (('tDef', {}), ('tExp', EXPERT)):
        t = oc[name]
        if not isinstance(t, dict):
            continue
        r = autotune_search(id_, opt)
        if ostr(t['error']):
            out.append(f'{name}: Octave failed ({t["error"]})')
            continue
        got = (bool(r.ok), r.reason, r.gains['P'], r.gains['I'], r.gains['D'])
        want = (bool(t['ok']), ostr(t['reason']), t['P'], t['I'], t['D'])
        if got[:2] != want[:2] or not all(float(a) == float(b) for a, b in zip(got[2:], want[2:])):
            out.append(f'{name}: {got} vs Octave {want}')
            continue
        for k in ('pm', 'gm', 'ms', 'wcp', 'wcg', 'peakDb', 'peak', 'peak0', 'pm0', 'wcp0'):
            a_, b_ = float(getattr(r, k)), float(t[k])
            if k == 'pm0' and r.reason == 'no-crossover' and math.isnan(a_) and b_ == 180:
                continue  # an all-NaN plant: Octave's complex NaNs narrow to a real NA whose angle is 0
            if not ((math.isnan(a_) and math.isnan(b_)) or abs(a_ - b_) <= 1e-7 * max(1.0, abs(b_))):
                out.append(f'{name} {k}: {a_} vs Octave {b_}')
        notes = '; '.join(r.notes)
        if notes != (t['notes'] if isinstance(t['notes'], str) else ''):
            out.append(f'{name} notes: {notes!r} vs Octave {t["notes"]!r}')
    return out


def step_diff(L, ref):
    from pidscope.core.step import step_all

    out = []
    ref = ref if isinstance(ref, list) else [ref]
    for py, oc in zip(step_all(L), ref):
        ax = py['axis']
        if ostr(oc['error']) and py['nSeg'] and not oc['nSeg']:
            out.append(f'step {ax}: Octave failed ({oc["error"]}), Python has {py["nSeg"]} segments')
            continue
        if py['nSeg'] != oc['nSeg']:
            out.append(f'step {ax}: {py["nSeg"]} segments vs Octave {oc["nSeg"]}')
            continue
        if py['nSeg'] and not np.array_equal(py['t'], np.atleast_1d(oc['t'])):
            out.append(f'step {ax}: time axis differs')
        for k in ('mean', 'sd'):
            if py['nSeg'] >= 2:
                d = column_diff(f'step {ax} {k}', py[k], oc[k])
                if d:
                    out.append(d)
        for k in ('latency', 'latencyStd', 'peak', 'peakTime', 'peakStd', 'settleMin', 'settleMax', 'xcorrLatency'):
            if k not in oc:
                continue
            a, b = float(py[k]), float(np.asarray(oc[k], dtype=float).ravel()[0]) if np.size(oc[k]) else math.nan
            if k == 'xcorrLatency' and ((abs(a) > 100 and abs(b) > 100)
                                        or (L.lograte > 0 and abs(a - b) <= 1 / L.lograte + 1e-9)):
                # past any real latency the correlation is flat (an axis nobody moved), and a broad peak can hold
                # two lags within rounding of each other: FFTW and numpy's FFT break such ties differently (seen:
                # 701 vs 704 ms, 39540 vs 39530 ms, and one sample apart at 16.5 vs 17 ms)
                continue
            if not ((math.isnan(a) and math.isnan(b)) or abs(a - b) <= 1e-9 * max(1.0, abs(b))):
                out.append(f'step {ax} {k}: {a} vs Octave {b}')
    return out


# Octave failures the port does not copy: it reads these logs
OCTAVE_BUGS = ('invalid UTF-8',          # regexp on a header with non-UTF-8 bytes (Octave 11)
               "'files' undefined")      # PSgetcsv: an extension outside its list leaves `files` unset
