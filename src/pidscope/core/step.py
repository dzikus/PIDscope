"""Step response by deconvolution of gyro over setpoint, as the Octave PIDscope computes it.

step_response   PSstepcalc: 2 s segments (stride segment/subsample), Hann window, 100 zeros each side,
                H = G conj(S) / (|S|^2 + 1e-4), step = cumsum(ifft(H)); a segment is kept when its peak setpoint lies
                in [min_rate, max_rate] and its 200..500 ms response stays inside (0.5, 3)
step_subsample  PSstepSubsample: 10 up to 20 s of log, 7 up to 60 s, else 3
step_metrics    PSstepMetrics: mean, sd, half-height latency, peak before 150 ms, spreads, settle range
step_all        PSanalyze's Step Response defaults on the three axes of a flight
"""
import numpy as np
from ..octave import colon, hann, oround
from .smooth import smooth_lowess

SMOOTH_SPANS = (1, 20, 40, 60)
PAD = 100
DURATION_MS = 500


def _octave_range(stop, step):
    return colon(0, step, stop)


def step_response(sp, gy, lograte, y_correction=False, smooth_factor=1, subsample=5, min_rate=40, max_rate=500):
    """(segments x samples, t in ms). lograte in kHz."""
    sp = np.asarray(sp, dtype=float).ravel()
    gy = np.asarray(gy, dtype=float).ravel()
    if smooth_factor > 1:
        gy = smooth_lowess(gy, SMOOTH_SPANS[smooth_factor - 1])
    seg_len = lograte * 2000
    if not (np.isfinite(lograte) and lograte > 0):
        # Octave builds t = 0:Inf:500 = [0] and then fails on the empty segment list; nothing to measure
        return np.zeros((0, 1)), np.zeros(1)
    t = _octave_range(DURATION_MS, 1 / lograte)
    # the window as long as its time axis: a rate off the 0.1 kHz steps makes it a fraction (123.5 samples at 247 Hz),
    # which rounding took one past 0:1/lograte:500
    seg_len_i, wnd_i = int(round(seg_len)), len(t) - 1
    empty = np.zeros((0, wnd_i + 1))
    stride = int(oround(seg_len / subsample))
    if len(sp) == 0 or stride < 1:
        return empty, t
    starts = np.arange(0, len(sp), stride)
    # Octave counts the segments that end before the LAST stride start, not before the end of the log
    nseg = int(np.sum(starts + seg_len < starts[-1]))
    if nseg == 0:
        return empty, t
    idx = starts[:nseg, None] + np.arange(seg_len_i + 1)[None, :]
    SPs, GYs = sp[idx], gy[idx]
    peak = np.max(np.abs(SPs), axis=1)
    ok = (peak >= min_rate) & (peak <= max_rate)
    if not ok.any():
        return empty, t
    SPs, GYs = SPs[ok], GYs[ok]
    w = hann(SPs.shape[1])
    z = np.zeros((SPs.shape[0], PAD))
    A = np.hstack([z, GYs * w, z])
    B = np.hstack([z, SPs * w, z])
    n = A.shape[1]
    A = np.fft.fft(A, axis=1) / n
    B = np.fft.fft(B, axis=1) / n
    Bc = np.conj(B)
    resp = np.cumsum(np.real(np.fft.ifft((A * Bc) / (B * Bc + 0.0001), axis=1)), axis=1)
    ssw = np.nonzero((t > 200) & (t < DURATION_MS))[0]
    if y_correction:
        ssm = np.nanmean(resp[:, ssw], axis=1)
        f = np.where(ssm != 1, 2 - ssm, 1.0)
        resp = resp * f[:, None]
    ss = resp[:, ssw]
    keep = (ss.min(axis=1) > 0.5) & (ss.max(axis=1) < 3)
    return resp[keep, :wnd_i + 1], t


def xcorr_latency(sp, gy, lograte):
    """The Step Response window's cross-correlation latency in ms: finddelay(H, G) / lograte, the lag of the
    largest |xcorr| over all lags (src/compat/finddelay.m), positive when the gyro trails the setpoint."""
    from scipy.signal import correlate, correlation_lags

    x = np.asarray(sp, dtype=float).ravel()
    y = np.asarray(gy, dtype=float).ravel()
    if np.isnan(x).any() or np.isnan(y).any():
        # a NaN makes the FFT correlation all NaN (and scipy warn): its argmax is the first lag either way
        c = np.full(len(x) + len(y) - 1, np.nan)
    else:
        c = correlate(x, y, mode='full', method='fft')
    lags = correlation_lags(len(x), len(y), mode='full')
    with np.errstate(divide='ignore', invalid='ignore'):
        return float(np.float64(-lags[np.argmax(np.abs(c))]) / np.float64(lograte))


def steps_xcorr_latency(S, sp, gy, lograte):
    """xcorr_latency where the log has steps to measure it on (S: step_response's, two at least, as the half height
    asks) and the lag lies within the step's 0..500 ms; NaN otherwise. In a hover the largest correlation lay
    anywhere in the log, seconds away."""
    if np.ndim(S) != 2 or np.shape(S)[0] < 2 or not len(sp):
        return float('nan')
    lag = xcorr_latency(sp, gy, lograte)
    return lag if 0 <= lag <= DURATION_MS else float('nan')


def step_subsample(n_samples, lograte):
    with np.errstate(divide='ignore', invalid='ignore'):
        dur = np.float64(n_samples) / (np.float64(lograte) * 1000)  # Octave: x/0 = Inf
    return 10 if dur <= 20 else 7 if dur <= 60 else 3


def _nanstd(x, axis=None):
    """src/compat/nanstd.m: N-1, but a single value gives 0, none gives NaN."""
    x = np.asarray(x, dtype=float)
    m = ~np.isnan(x)
    n = m.sum(axis=axis)
    with np.errstate(invalid='ignore', divide='ignore'):
        mu = np.where(m, x, 0).sum(axis=axis) / np.where(n == 0, np.nan, n)
        d = np.where(m, x - (np.expand_dims(mu, axis) if axis is not None else mu), 0) ** 2
        s = np.sqrt(d.sum(axis=axis) / np.where(n == 0, np.nan, np.maximum(n - 1, 1)))
    return s


def step_metrics(S, t, xcorr_lag=None):
    nan = float('nan')
    m = dict(mean=None, sd=None, latency=nan, latencyStd=nan, peak=nan, peakTime=nan, peakStd=nan,
             settleMin=nan, settleMax=nan)
    S = np.asarray(S, dtype=float)
    if S.ndim != 2 or S.shape[0] < 2:
        return m
    t = np.asarray(t)[:S.shape[1]]
    mean = np.nanmean(S, axis=0)
    m['mean'] = mean
    m['sd'] = _nanstd(S, axis=0)
    if xcorr_lag is not None:
        m['latency'] = xcorr_lag
    else:
        above = np.nonzero(mean > 0.5)[0]
        if above.size:
            m['latency'] = float(t[above[0]])
    pk = np.nonzero(t < 150)[0]
    m['peak'] = float(np.max(mean[pk]))
    m['peakTime'] = float(t[pk[np.argmax(mean[pk])]])
    seg_peaks = S[:, pk].max(axis=1)
    above = S > 0.5
    lat = t[np.argmax(above, axis=1)].astype(float)
    lat[~above.any(axis=1)] = nan
    m['peakStd'] = float(_nanstd(seg_peaks))
    m['latencyStd'] = float(_nanstd(lat))
    st = np.nonzero((t > 200) & (t < 500))[0]
    if st.size:
        m['settleMin'] = float(np.min(mean[st]))
        m['settleMax'] = float(np.max(mean[st]))
    return m


def default_trim(flight):
    """The desktop's default window: 2 s off the start, 1 s off the end (PSload)."""
    tta = flight.tta
    return oround((tta[0] / 1e6 + 2) * 10) / 10, oround((tta[-1] / 1e6 - 1) * 10) / 10


AXES = ('Roll', 'Pitch', 'Yaw')


def step_all(flight, trim=None):
    """The Step Response window's defaults: automatic stride, no Y correction, no smoothing, 40..500 deg/s
    (20 on Rotorflight). One dict per axis, PSanalyze's fields."""
    t0, t1 = trim if trim is not None else default_trim(flight)
    sel = (flight.tta > t0 * 1e6) & (flight.tta < t1 * 1e6)
    min_rate = 20 if flight.fw_type.lower() == 'rotorflight' else 40
    out = []
    for a, name in enumerate(AXES):
        H = flight.T[f'setpoint_{a}_'][sel]
        G = flight.T[f'gyroADC_{a}_'][sel]
        S, t = step_response(H, G, flight.lograte, False, 1, step_subsample(len(H), flight.lograte), min_rate, 500)
        m = step_metrics(S, t)
        out.append(dict(axis=name, nSeg=S.shape[0], t=t,
                        xcorrLatency=steps_xcorr_latency(S, H, G, flight.lograte), **m))
    return out
