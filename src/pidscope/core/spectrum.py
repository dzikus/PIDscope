"""Spectra as the Octave PIDscope computes them.

spec2d      PSSpec2d: Hann-tapered FFT of the whole window, amplitude |Y|/N or PSD in dB (10 log10 |Y|^2/(Fs N),
            doubled from bin 2 to the bin before the last of the FULL transform, so Nyquist is doubled too)
thr_spec    PSthrSpec: 300 ms segments binned by throttle (1..100 %, each bin +-1 %), PSD + 40 dB or amplitude
time_freq   PStimeFreqCalc: 300 ms PSD segments along time, each smoothed (lowess), frequency rows flipped
motor_hz, time_lines  PSfreqTime + PSplotRPMOverlay: the motor lines drawn on the time spectrogram
estimate_rpm  PSestimateRPM: motor fundamental per throttle bin from the 80..500 Hz peaks, harmonic-checked
tpa_detect  PStpaDetect: 30..80 Hz energy at 50..90 % throttle against 10..30 %
rc2deg      PSrc2deg: Betaflight rate curve, RC command to deg/s
spec_all    PSanalyze's Spectral Analyzer defaults: PSD, smoothing 3, gyro and prefiltered gyro
"""
import numpy as np
from ..octave import colon, hann, oround, str2double
from .smooth import smooth_lowess, smooth_lowess_rows, smooth_moving

AXES = ('Roll', 'Pitch', 'Yaw')
SEGMENT_S = 0.3
THROTTLE_BINS = 100


def _colon_len(end):
    """How many elements 1:end has in Octave (a fractional end is cut down)."""
    return int(np.floor(end + 1e-10))


def spec2d(Y, F, psd):
    """(freq Hz, spectrum) or (None, None) under 4 samples. F in kHz."""
    # scipy's real transform: the N/2+1 bins kept, 3x faster than numpy's full one on a 4 min flight at 2 kHz
    # (493085 samples, a prime factor of 5801)
    from scipy.fft import rfft

    Y = np.asarray(Y, dtype=float).ravel()
    N = len(Y)
    if N < 4:
        return None, None
    m = _colon_len(N / 2 + 1)
    f = (F * 1000) * np.arange(m) / N
    Yf = rfft(Y * hann(N))
    if psd:
        p = np.abs(Yf) ** 2 / (F * 1000 * N)
        # doubled from bin 2 to the one before the last of the full transform: every bin kept but the first
        p[1:] = 2 * p[1:]
        with np.errstate(divide='ignore'):
            return f, 10 * np.log10(p)
    return f, np.abs(Yf) / N


def thr_subsample(n, F):
    with np.errstate(divide='ignore'):
        dur = np.float64(n) / (np.float64(F) * 1000)
    return 5 if dur <= 20 else 3 if dur <= 60 else 1


def octave_nanmean(x):
    """src/compat/nanmean.m on a vector: NaN as 0, the sum taken one sample after another (as Octave's sum; numpy
    adds pairwise), over the count of the rest."""
    x = np.asarray(x, dtype=float).ravel()
    m = ~np.isnan(x)
    n = int(m.sum())
    return float(np.cumsum(np.where(m, x, 0.0))[-1] / n) if n else float('nan')


def _nanmean_rows(x):
    """src/compat/nanmean.m along rows: NaN ignored, all-NaN columns NaN."""
    m = ~np.isnan(x)
    n = m.sum(axis=0).astype(float)
    n[n == 0] = np.nan
    return np.where(m, x, 0).sum(axis=0) / n


def throttle_segments(X, F, n=None):
    """PSthrSpec's segments of a throttle trace X (percent; F in kHz) for a signal of n samples (X's own length by
    default): (the segment's length in samples, each segment's first sample in the order of their mean throttle,
    those means sorted), or None where there is none. They depend on the throttle alone: made once a flight for
    every signal and axis mapped against it."""
    X = np.asarray(X, dtype=float).ravel()
    n = len(X) if n is None else n
    seg = F * 1000 * SEGMENT_S
    sub = thr_subsample(len(X), F)
    seg_i = int(round(seg))
    if seg_i < 2:
        return None  # a log rate that rounds to 0 kHz: no segment
    starts = colon(1, seg / sub, n)  # 1-based
    first, rows_t = [], []
    for i in range(len(starts) - sub - 1):
        s = int(oround(starts[i]))
        if s + seg_i > n:
            break
        s -= 1
        rows_t.append(octave_nanmean(X[s:s + seg_i + 1]))
        first.append(s)
    if not rows_t:
        return None
    Tm = np.array(rows_t)
    Tm[Tm < 0] = 0
    order = np.argsort(Tm, kind='stable')  # NaN sorts last, as in Octave
    return seg_i, np.array(first)[order], Tm[order]


def rows_flown(cut):
    """Which of the 100 throttle rows some segment falls in, as thr_spec bins them; cut: throttle_segments'."""
    means = np.zeros(0) if cut is None else cut[2]
    return np.array([bool(((means > i - 1) & (means <= i + 1)).any()) for i in range(1, THROTTLE_BINS + 1)])


def thr_spec(X, Y, F, psd, segments=None):
    """(freq, ampMat), both 100 x seg/2: row i (0-based) averages the segments whose mean throttle lies in
    (i, i+2] percent; freq is each column's frequency from 0 Hz (the DC bin) on the rows flown, zeros on the others.
    X: throttle in percent; Y: the signal; F in kHz. A log rate off Octave's 0.1 kHz steps (the rate as written)
    makes the segment and its starts fractions of a sample: both rounded to the nearest one.
    segments: throttle_segments(X, F), when the caller has them already."""
    X = np.asarray(X, dtype=float).ravel()
    Y = np.asarray(Y, dtype=float).ravel()
    seg_i = int(round(F * 1000 * SEGMENT_S))
    half_cols = max(_colon_len(seg_i / 2), 0)
    amp = np.zeros((THROTTLE_BINS, half_cols))
    freq = np.zeros((THROTTLE_BINS, half_cols))
    cut = segments if segments is not None and len(X) == len(Y) else throttle_segments(X, F, len(Y))
    if cut is None:
        return freq, amp
    seg_i, first, Ts = cut
    Ys = Y[first[:, None] + np.arange(seg_i)]
    N = seg_i
    # each bin by its own frequency, from 0 Hz. PSthrSpec names them one bin up (Fs = (F * 1000) * (1 : (N / 2)) /
    # N, for psdx(1 : N / 2), which starts at the DC bin): its map read 3.33 Hz high, a bin over the motors' lines
    # (true Hz, from eRPM). Not copied; the amplitudes are Octave's
    fs_row = (F * 1000) * np.arange(_colon_len(N / 2)) / N
    Yf = np.fft.fft(Ys * hann(N), axis=1)
    if psd:
        p = np.abs(Yf) ** 2 / (F * 1000 * N)
        p[:, 1:-1] = 2 * p[:, 1:-1]
        with np.errstate(divide='ignore'):
            S = 10 * np.log10(p[:, :len(fs_row)]) + 40
    else:
        S = (np.abs(Yf) / N)[:, :len(fs_row)]
    # a segment of a constant signal (the setpoint with the stick centred on a digital link) has no power, -inf dB,
    # and took its row's mean with it: the smoothing spread that 7 rows each way and the <100 Hz readout said
    # mean=-inf. It is left out, and a bin silent in every segment of a row sits at the floor, as a row never flown
    silent = np.isneginf(S)
    S[silent] = np.nan
    for i in range(1, THROTTLE_BINS + 1):
        ind = (Ts > i - 1) & (Ts <= i + 1)
        if ind.any():
            row = _nanmean_rows(S[ind])
            row[silent[ind].all(axis=0)] = 0.0
            amp[i - 1, :len(fs_row)] = row
            freq[i - 1, :len(fs_row)] = fs_row
    return freq, amp


def _starts(n, F, subsample):
    seg = F * 1000 * SEGMENT_S
    return seg, colon(1, int(oround(seg / subsample)), n - seg).astype(int)


def time_windows(n, F, subsample):
    """The samples [lo, hi) each time_freq column is computed from: a segment from its start sample while that is
    under one segment, else centred on it (so the second and third columns cover the same samples)."""
    seg, smpls = _starts(n, F, subsample)
    seg_i, half = int(round(seg)), int(oround(seg / 2))
    # every column seg_i samples: a segment of a fraction of a sample (a log rate off the 0.1 kHz steps) rounds to
    # an odd seg_i, one under the 2 x half a centred one took
    return [(i - 1, i - 1 + seg_i) if i < seg else (i - 1 - half, i - 1 - half + seg_i) for i in smpls]


def time_freq(Y, F, smooth_factor, subsample):
    """(Tm s, freq Hz, specMat): specMat is freq x time with the highest frequency in the first row."""
    from scipy.fft import rfft

    Y = np.asarray(Y, dtype=float).ravel()
    Tm = _starts(len(Y), F, subsample)[1] / (F * 1000)
    wins = time_windows(len(Y), F, subsample)
    # no column either where a segment is under spec2d's 4 samples (ArduPilot's RATE at 10 Hz: 3), which has no
    # frequencies
    N = min(len(Y), wins[0][1]) - wins[0][0] if wins else 0
    if N < 4:
        return Tm, np.zeros(0), np.zeros((0, 0))
    lo = np.array([w[0] for w in wins])
    if lo[0] < 0 or lo[-1] + N > len(Y):  # a window cut by an end of the signal: each on its own, as spec2d has it
        spec = []
        for a, b in wins:
            f, s = spec2d(Y[a:b], F, True)
            spec.append(smooth_lowess(s, smooth_factor))
        return Tm, f, np.flipud(np.array(spec).T)
    # spec2d's PSD of every window, the windows tapered and scaled together, then smooth_lowess of every row: a
    # window at a time, a 4 min flight's 1640 took 250 ms an axis. Each window still has its own transform: all in
    # one call, the transform works on several rows at a time and some bins come out one bit apart
    f = (F * 1000) * np.arange(_colon_len(N / 2 + 1)) / N
    p = np.abs(np.array([rfft(y) for y in Y[lo[:, None] + np.arange(N)] * hann(N)])) ** 2 / (F * 1000 * N)
    p[:, 1:] = 2 * p[:, 1:]
    with np.errstate(divide='ignore'):
        S = 10 * np.log10(p)
    return Tm, f, np.flipud(smooth_lowess_rows(S, smooth_factor).T)


def motor_hz(T, sel, setup_info, debug_mode, debug_idx):
    """Motor frequencies in Hz (samples x motors) for the RPM overlay, as PSfreqTime finds them: the RPM_FILTER debug
    channels 0..3 when the log was taken in that mode, else eRPM x 100 / pole pairs / 60 (motor_poles, 14 when the
    header lacks it or it reads under 2); None without either."""
    from ..io.header import in_mode

    if in_mode(debug_idx, debug_mode, 'RPM_FILTER') and all(f'debug_{k}_' in T for k in range(4)):
        return np.column_stack([np.asarray(T[f'debug_{k}_'], float)[sel] for k in range(4)])
    cols = []
    while len(cols) < 8 and f'eRPM_{len(cols)}_' in T:
        cols.append(f'eRPM_{len(cols)}_')
    if not cols:
        return None
    poles = str2double(dict(setup_info).get('motor_poles', ''))
    poles = poles if poles >= 2 else 14  # NaN too: Octave would keep NaN and draw nothing
    return np.column_stack([np.asarray(T[c], float)[sel] for c in cols]) * 100 / (poles / 2) / 60


def per_axis(sets, lines):
    """lines(s) for each axis's set of notch centres, made once for a set shared by the axes (Betaflight's)."""
    done = {}
    for s in sets:
        if id(s) not in done:
            done[id(s)] = lines(s)
    return [done[id(s)] for s in sets]


def time_lines(hz, windows, fmax, harmonics=(1, 2, 3), span=5):
    """The motor lines on the time spectrogram (PSplotRPMOverlay, time mode), windows x motors x harmonics: per
    window the mean of h x f over the samples where it lies in (0, fmax), NaN where none does; then each line's
    points smoothed by a span-point moving average, the gaps left as gaps."""
    hz = np.asarray(hz, dtype=float)
    out = np.full((len(windows), hz.shape[1], len(harmonics)), np.nan)
    for w, (lo, hi) in enumerate(windows):
        for j, h in enumerate(harmonics):
            v = hz[lo:hi] * h
            ok = (v > 0) & (v < fmax)
            cnt = ok.sum(axis=0)
            with np.errstate(invalid='ignore'):
                out[w, :, j] = np.where(cnt > 0, np.where(ok, v, 0).sum(axis=0) / cnt, np.nan)
    if span > 1:
        for m in range(out.shape[1]):
            for j in range(out.shape[2]):
                line = out[:, m, j]
                ok = ~np.isnan(line)
                if ok.sum() >= span:
                    line[ok] = smooth_moving(line[ok], span)
    return out


def throttle_lines(hz, thr, fmax, harmonics=(1, 2, 3), span=5):
    """The motor lines on a Freq x Throttle map (PSplotRPMOverlay, throttle mode), 100 bins x motors x harmonics:
    per 1..100 % bin the mean of h x f over the samples whose throttle lies within 1 % of it, keeping (0, fmax);
    NaN where none; then each line's points smoothed by a span-point moving average, the gaps left as gaps.
    The dynamic-notch centres go through the same with harmonics (1,)."""
    hz = np.asarray(hz, dtype=float)
    thr = np.asarray(thr, dtype=float).ravel()
    out = np.full((THROTTLE_BINS, hz.shape[1], len(harmonics)), np.nan)
    # the throttle sorted once: each bin's samples come from a stretch of it, not from a pass over the whole flight
    # for each of the hundred bins (0.5 s for the motors of a 4 min flight). Which samples a bin takes is still
    # asked of the same |thr - b| <= 1, and they are summed in the order of the flight, so the lines are the same
    order = np.argsort(thr, kind='stable')  # NaN last
    ths = thr[order]
    for b in range(1, THROTTLE_BINS + 1):
        cand = np.sort(order[np.searchsorted(ths, b - 1.5):np.searchsorted(ths, b + 1.5, side='right')])
        near = cand[np.abs(thr[cand] - b) <= 1]
        if not near.size:
            continue
        sub = hz[near]
        for j, h in enumerate(harmonics):
            v = sub * h
            ok = (v > 0) & (v < fmax)
            cnt = ok.sum(axis=0)
            with np.errstate(invalid='ignore'):
                out[b - 1, :, j] = np.where(cnt > 0, np.where(ok, v, 0).sum(axis=0) / cnt, np.nan)
    if span > 1:
        for m in range(out.shape[1]):
            for j in range(out.shape[2]):
                line = out[:, m, j]
                ok = ~np.isnan(line)
                if ok.sum() >= span:
                    line[ok] = smooth_moving(line[ok], span)
    return out


def smooth_estimate(harm, k=7):
    """The estimated motor lines as PSplotSpec draws them: per column, the mean of the finite positive values in a
    k-point window around each bin; NaN where fewer than two."""
    harm = np.asarray(harm, dtype=float)
    out = np.full_like(harm, np.nan)
    n, w = harm.shape[0], k // 2
    for c in range(harm.shape[1]):
        col = harm[:, c]
        for i in range(n):
            chunk = col[max(0, i - w):min(n, i + w + 1)]
            chunk = chunk[np.isfinite(chunk) & (chunk > 0)]
            if chunk.size >= 2:
                out[i, c] = chunk.mean()
    return out


def estimate_rpm(freq_axis, amp, n_harmonics=3):
    """(fundamental per throttle bin, harmonics): NaN where no motor line is found."""
    freq_axis = np.asarray(freq_axis, dtype=float).ravel()
    amp = np.asarray(amp, dtype=float)
    nb = amp.shape[0]
    fund = np.full(nb, np.nan)
    fmask = (freq_axis >= 80) & (freq_axis <= 500)
    fidx = np.nonzero(fmask)[0]
    if not fidx.size:
        return fund, np.full((nb, n_harmonics), np.nan)
    for t in range(nb):
        spec = amp[t]
        if np.all(spec == 0):
            continue
        band = spec[fidx]
        floor = np.median(band)
        with np.errstate(invalid='ignore'):  # -inf dB where the signal is 0: NaN, no peak above it, as in Octave
            thr = floor + (band.max() - floor) * 0.3
        j = np.arange(1, len(band) - 1)
        pk = j[(band[j] > band[j - 1]) & (band[j] > band[j + 1]) & (band[j] > thr)]
        if not pk.size:
            continue
        top = pk[np.argsort(-band[pk], kind='stable')[0]]
        f0 = freq_axis[fidx[top]]
        m2 = (freq_axis >= f0 * 1.8) & (freq_axis <= f0 * 2.2)
        if m2.any() and spec[m2].max() > floor * 1.5:
            fund[t] = f0
        else:
            mh = (freq_axis >= f0 * 0.4) & (freq_axis <= f0 * 0.6) & fmask
            fund[t] = f0 / 2 if mh.any() and spec[mh].max() > floor * 1.3 else f0
    ok = ~np.isnan(fund)
    if ok.sum() > 5:
        fund[ok] = smooth_moving(fund[ok], 5)
    return fund, fund[:, None] * np.arange(1, n_harmonics + 1)[None, :]


def tpa_detect(amp, freq_row, psd, flown=None):
    """(flag, onset throttle %, ratio dB): throttle-correlated noise growth in 30..80 Hz. flown: the rows some segment
    fell in (throttle_map's); the others are thr_spec's zeros, no noise measured, and stay out of the means (counted,
    a flight at 26..70 % with the same noise everywhere read +7 dB, and with PSD one never at 10..30 % always got a
    hint). Without it every row counts, as in Octave."""
    amp = np.asarray(amp, dtype=float)
    if amp.size == 0 or amp.ndim < 2 or amp.shape[1] < 2 or freq_row is None or len(freq_row) == 0:
        return False, 0, 0
    if flown is not None:
        amp = np.where(np.asarray(flown, bool)[:, None], amp, np.nan)
    freq_row = np.asarray(freq_row, dtype=float).ravel()
    fi = np.nonzero((freq_row >= 30) & (freq_row <= 80))[0]
    if not fi.size:
        return False, 0, 0
    lo = np.arange(10, 31)
    hi = np.arange(50, 91)
    lo, hi = lo[lo <= amp.shape[0]], hi[hi <= amp.shape[0]]
    if not lo.size or not hi.size:
        return False, 0, 0
    # the mean over the cells with a value: a cell of no power (-inf dB) made Octave's mean -inf, a hint of "+inf dB"
    # or none at all; NaN for a block of none
    def mean(b):
        b = b[np.isfinite(b)]
        return b.mean() if b.size else np.nan

    e_lo = mean(amp[np.ix_(lo - 1, fi)])
    e_hi = mean(amp[np.ix_(hi - 1, fi)])
    if psd:
        if not (np.isfinite(e_lo) and np.isfinite(e_hi)):  # a block of no value: no hint
            return False, 0, 0
        ratio = e_hi - e_lo
    else:
        if not (e_lo > 0 and e_hi > 0):  # a band nothing was flown at: 0, or NaN with the rows flown given
            return False, 0, 0
        ratio = 20 * np.log10(e_hi / e_lo)
    flag = bool(ratio > 6)
    if not flag:
        return False, 0, float(ratio)
    thresh = e_lo + 3 if psd else e_lo * 1.5
    for t in range(amp.shape[0]):
        if mean(amp[t, fi]) > thresh:
            return True, t + 1, float(ratio)
    return True, 0, float(ratio)


def rc2deg(X, rc_rate, rc_expo, super_rate, C):
    """RC command (-500..500) to deg/s through the Betaflight rate curve."""
    rc_rate, rc_expo, super_rate = rc_rate / 100, rc_expo / 100, super_rate / 100
    x = np.asarray(X, dtype=float) / 500
    xa = np.abs(x)
    if rc_rate > 2:
        rc_rate = rc_rate + (rc_rate - 2) * 14.54
    if rc_expo > 0:
        x = x * xa ** 3 * rc_expo + x * (1 - rc_expo)
    rate = C * rc_rate * x
    if super_rate > 0:
        rate = rate * (1 / (1 - xa * super_rate))
    return rate


def fspecial_gaussian(shape, sigma):
    """PIDscope's fspecial shim, 'gaussian': exp(-(x^2+y^2)/(2 sigma^2)) on an nr x nc grid centred on 0, values
    under eps of the peak set to 0, normalised to sum 1."""
    nr, nc = shape
    x, y = np.meshgrid(np.arange(nc) - (nc - 1) / 2, np.arange(nr) - (nr - 1) / 2)
    h = np.exp(-(x ** 2 + y ** 2) / (2 * sigma ** 2))
    h[h < np.finfo(float).eps * h.max()] = 0
    s = h.sum()
    return h / s if s else h


def filter2(h, X):
    """Octave's filter2(h, X): conv2(X, h rotated 180 degrees, 'same'), whose central part starts at
    floor(size(h) / 2) + 1 (1-based) of the full convolution: one sample later than scipy's for an even kernel."""
    from scipy.signal import convolve2d

    X = np.asarray(X, dtype=float)
    full = convolve2d(X, np.asarray(h, float)[::-1, ::-1], mode='full')
    r0, c0 = h.shape[0] // 2, h.shape[1] // 2
    return full[r0:r0 + X.shape[0], c0:c0 + X.shape[1]]


THR_HZ_PER_BIN = 3.33  # PSplotSpec's bin width for the <100 Hz numbers (a 300 ms segment)
THR_SIGNALS = (('gyroADC', 'Gyro'), ('gyroPrefilt', 'Gyro prefilt'), ('piderr', 'PID error'),
               ('setpoint', 'Setpoint'), ('axisP', 'P-term'), ('axisD', 'D-term'), ('axisDpf', 'D-term prefilt'),
               ('pidsum', 'PID sum'))  # the Freq x Throttle window's list, without NONE


def throttle_map(flight, trim, signal, smoothing=3, psd=False, segments=None):
    """One Freq x Throttle column as PSplotSpec draws it, per axis: PSthrSpec of the signal against the throttle
    (setpoint_3_ / 10), smoothed by filter2(fspecial('gaussian', [5k k], 4)), plus the baseline (-40 dB with PSD,
    PSthrSpec having added 40; 0 without), the smoothing over the rows flown where they carry half of it or more
    (Octave took the rows never reached as zeros: the edges of a narrow throttle band came out half as bright as its
    middle). [dict(f: the frequency of each column, map: 100 x columns, raw: PSthrSpec's matrix,
    flown: the throttle rows some segment fell in) or None] x 3; None where the axis has no such signal (no D-term on
    yaw). segments: a dict the caller keeps for this flight and trim, where the throttle's segments are left for
    the next signal mapped against it."""
    t0, t1 = trim
    sel = (flight.tta > t0 * 1e6) & (flight.tta < t1 * 1e6)
    T = flight.T
    thr = np.asarray(T['setpoint_3_'], float)[sel] / 10
    segments = {} if segments is None else segments
    if 'cut' not in segments:
        segments['cut'] = throttle_segments(thr, flight.lograte)
    # the rows flown from the segments' throttle, as thr_spec bins them: not from the amplitude (a signal of zeros
    # has none to tell the rows by), nor from the row of frequencies (its first is 0 Hz, a slow log's only one)
    flown = rows_flown(segments['cut'])
    h = fspecial_gaussian((5 * smoothing, smoothing), 4)
    out = []
    for a in range(3):
        col = f'{signal}_{a}_'
        if signal.startswith('axisD') and a == 2 or col not in T:
            out.append(None)
            continue
        f, amp = thr_spec(thr, np.asarray(T[col], float)[sel], flight.lograte, psd, segments['cut'])
        if not f.size or not flown.any():
            out.append(None)
            continue
        # over the share of the smoothing that falls on flown rows, at least half: a row from half up at its value, a
        # row flown alone and the fringe outside a band still dimmed, half as much as Octave (taken only on the rows
        # flown, the rows missed inside a band stood out as dark stripes and a lone row as a bright bar)
        w = filter2(h, np.repeat(flown[:, None], amp.shape[1], axis=1).astype(float))
        m = filter2(h, amp) / np.maximum(w, 0.5)
        out.append(dict(f=f[np.argmax(flown)], map=m + (-40.0 if psd else 0.0), raw=amp, flown=flown))
    return out


def band_stats(m, f_lo, f_hi, flown=None):
    """The '<100Hz' column's numbers: the mean (nanmean) and the peak of the map's columns from f_lo to f_hi Hz in
    3.33 Hz bins, over the throttle rows flown (flown: throttle_map's). Without it every row, as Octave: the rows
    never reached counted at the map's floor, and a flight at a narrow throttle read the lower the narrower."""
    band = np.asarray(m, float)[:, int(oround(f_lo / THR_HZ_PER_BIN)):int(oround(f_hi / THR_HZ_PER_BIN))]
    if flown is not None:
        band = band[np.asarray(flown, bool)]
    if not band.size or np.isnan(band).all():  # all NaN: nanmean and nanmax warn on it
        return float('nan'), float('nan')
    with np.errstate(invalid='ignore'):
        return float(np.nanmean(band)), float(np.nanmax(band))


# the Spectral Analyzer's signal list (PSplotSpec2D): key, the name its list shows; testSignal exists once the
# Test signal tab has applied its filters to the logs
SIGNALS = (('gyroADC', 'Gyro'), ('gyroPrefilt', 'Gyro prefilt'), ('axisD', 'D-term'), ('axisDpf', 'D-term prefilt'),
           ('axisP', 'P-term'), ('piderr', 'PID error'), ('setpoint', 'Setpoint'), ('axisF', 'F-term'),
           ('pidsum', 'PID sum'), ('motorAvg', 'Motors'), ('testSignal', 'Test signal'))


def spec_signal(flight, trim, signal, smoothing=3, psd=True):
    """One signal's spectrum per axis as the Spectral Analyzer draws it: PSSpec2d of the window, smoothed by lowess
    over log10(n) * smoothing^3 bins (1..5, 3 the default). None for an axis without the signal (no D-term on
    yaw). 'motorAvg' is the motors' mean, the same for every axis. [dict(f, amp) or None] x 3."""
    t0, t1 = trim
    sel = (flight.tta > t0 * 1e6) & (flight.tta < t1 * 1e6)
    T = flight.T

    def spectrum_of(y):
        f, amp = spec2d(y, flight.lograte, psd) if y is not None else (None, None)
        return None if f is None else dict(f=f, amp=smooth_lowess(amp, np.log10(len(amp)) * smoothing ** 3))

    if signal == 'motorAvg':
        cols = [f'motor_{m}_' for m in range(4) if f'motor_{m}_' in T]
        one = spectrum_of(np.mean([np.asarray(T[c], float)[sel] for c in cols], axis=0) if cols else None)
        return [None if one is None else dict(one) for _ in range(3)]  # computed once, not once an axis
    out = []
    for a in range(3):
        if signal.startswith('axisD') and a == 2 or f'{signal}_{a}_' not in T:
            out.append(None)
        else:
            out.append(spectrum_of(np.asarray(T[f'{signal}_{a}_'], float)[sel]))
    return out


def spec_all(flight, trim, max_points=2000):
    """The Spectral Analyzer's defaults per PSanalyze: PSD, smoothing 3 (lowess over log10(n)*27 bins), gyro and,
    where logged, the prefiltered gyro; thinned to max_points after smoothing."""
    t0, t1 = trim
    sel = (flight.tta > t0 * 1e6) & (flight.tta < t1 * 1e6)
    out = []
    for sig in ('gyroADC', 'gyroPrefilt'):
        for a, name in enumerate(AXES):
            col = f'{sig}_{a}_'
            if col not in flight.T:
                continue
            f, amp = spec2d(flight.T[col][sel], flight.lograte, True)
            if f is None:
                continue
            amp = smooth_lowess(amp, np.log10(len(amp)) * 3 ** 3)
            idx = np.arange(0, len(f), max(1, int(np.ceil(len(f) / max_points))))
            out.append(dict(signal=sig, axis=name, psd=True, smoothing=3, f=f[idx], amp=amp[idx]))
    return out
