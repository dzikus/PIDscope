"""The plant of each axis estimated from an ordinary flight by pidscope-ml's model (inference only), and its filter
advisor.

Neither's code is here: they are a program of their own, pidscope-engine (pidscope-ml's release, beside the
application, or named by PIDSCOPE_ENGINE), one process for the session. A flight is written for it as files
(flight_<k>.mat with the kept columns in single precision, flight_<k>_vbat.mat, unfilt_<k>.mat, summary.json) and
asked for through JSON lines: a separate program, it need not go out as source with this GPL one. Without it the
model and the advisor are unavailable and say why. The plants carry the tune rule (tune_pm_margin_deg,
tune_wcp_max_ratio) that autotune.presets.search_options applies.
"""
import atexit
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading

import numpy as np

from ..octave import oround

KEEP = re.compile(r'^(setpoint|gyroADC|axisP|axisI|axisD|axisF|motor|rcCommand|debug|eRPM)_\d+_$')
SIDE = ('vbatLatest_V_', 'amperageLatest_A_')

ENGINE = 'pidscope-engine'
MISSING = (f'{ENGINE} not found: a release carries it beside the program; PIDSCOPE_ENGINE names one for a source '
           'checkout')


def engine_exe():
    """pidscope-engine's program: PIDSCOPE_ENGINE, else the one a packaged build carries (its folder beside the
    application's executable); None in a source checkout without it."""
    p = os.environ.get('PIDSCOPE_ENGINE')
    if not p and getattr(sys, 'frozen', False):
        p = os.path.join(os.path.dirname(sys.executable), ENGINE, ENGINE + ('.exe' if os.name == 'nt' else ''))
    return p if p and os.path.isfile(p) else None


class Engine:
    """One pidscope-engine process ("serve": a JSON request a line on its stdin, a reply a line on its stdout),
    started at the first call; the analysis threads call it one at a time. A line that is no reply (something its
    modules printed) is passed over; a process that ended is started again for the next call."""

    def __init__(self, exe):
        self.exe, self.proc, self.lock, self.n = exe, None, threading.Lock(), 0

    def _start(self):
        # no console window of its own on Windows; stderr not read, so not kept
        self.proc = subprocess.Popen([self.exe, 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding='utf-8', bufsize=1,
                                     creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def call(self, op, **kw):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            self.n += 1
            try:
                self.proc.stdin.write(json.dumps(dict(kw, id=self.n, op=op)) + '\n')
                self.proc.stdin.flush()
                while True:
                    line = self.proc.stdout.readline()
                    if not line:
                        raise BrokenPipeError
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(r, dict) and r.get('id') == self.n:
                        break
            except OSError:
                self.close()
                raise RuntimeError(f'{ENGINE} stopped ({op})') from None
        if not r.get('ok'):
            err = r.get('error') or f'{ENGINE} failed ({op})'
            if err.startswith('ValueError: '):  # as the modules raise it in a checkout: the log cannot give it
                raise ValueError(err[len('ValueError: '):])
            raise RuntimeError(err)
        return r['result']

    def close(self):
        p, self.proc = self.proc, None
        if p is not None and p.poll() is None:
            try:
                p.stdin.close()
                p.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                p.kill()


_ENGINES = {}


def _engine():
    """The session's engine process; RuntimeError without the program."""
    exe = engine_exe()
    if exe is None:
        raise RuntimeError(MISSING)
    if exe not in _ENGINES:
        _ENGINES[exe] = Engine(exe)
    return _ENGINES[exe]


@atexit.register
def close_engine():
    for e in _ENGINES.values():
        e.close()


def available():
    """(ok, why not) for the model: pidscope-engine there or not."""
    return (True, '') if engine_exe() else (False, MISSING)


def _json_num(x):
    return None if isinstance(x, float) and not math.isfinite(x) else x


def write_analysis(flight, out_dir, k=1, vbat=True, exclude=None, compress=True, unfilt=False):
    """flight_<k>.mat (+ _vbat.mat unless vbat is False) and summary.json in out_dir; returns the flight file's path.
    The model scales the measured gain by the battery voltage when the side file is there. compress=False for
    files read once and thrown away: zlib on a whole flight takes over a second. unfilt: the unfiltered gyro
    (gyroUnfilt, after the high resolution's / 10) in unfilt_<k>.mat beside it, for the filter advisor, where the log
    has it."""
    from scipy.io import savemat  # here, not on top: the window opens without scipy

    os.makedirs(out_dir, exist_ok=True)
    sig = {'tta_us': np.asarray(flight.tta, dtype=float)[:, None]}
    # the columns as they are now: the Test signal tab adds its own to a flight while this thread may be writing it
    for name, v in list(flight.T.items()):
        if KEEP.match(name):
            v = np.asarray(v, dtype=float)
            if name.startswith('motor') and flight.motor_range:
                # back to Octave's x / 2000: the model was trained, and the advisor's thresholds set, on it
                lo, hi = flight.motor_range
                v = (v / 100 * (hi - lo) + lo) / 20
            sig[name] = v.astype(np.float32)[:, None]
    path = os.path.join(out_dir, f'flight_{k}.mat')
    savemat(path, sig, do_compression=compress)
    if vbat:
        side = {n: np.asarray(flight.T[n], dtype=np.float32)[:, None] for n in SIDE if n in flight.T}
        savemat(os.path.join(out_dir, f'flight_{k}_vbat.mat'), side, do_compression=compress)
    uf = [f'gyroUnfilt_{a}_' for a in range(3)]
    if unfilt and all(n in flight.T for n in uf):
        savemat(os.path.join(out_dir, f'unfilt_{k}.mat'),
                {n: np.asarray(flight.T[n], dtype=np.float32)[:, None] for n in uf}, do_compression=compress)
    si = flight.setup_info
    # Octave's rate, rounded to 0.1 kHz, as the motors: the model and the advisor were built on it (the rate as
    # written, 1 % over the header's nominal loop on a 4-inch, set the advisor's filter chain off the peaks)
    lograte = oround(flight.lograte * 10) / 10 if math.isfinite(flight.lograte) else flight.lograte
    entry = dict(name=flight.name, durSec=float(flight.tta[-1] / 1e6), lograte=_json_num(float(lograte)),
                 fwType=flight.fw_type, fwMajor=flight.fw_major, fwMinor=flight.fw_minor,
                 debugmode=_json_num(float(flight.debug_mode)), rollPIDF=flight.roll_pidf,
                 pitchPIDF=flight.pitch_pidf, yawPIDF=flight.yaw_pidf, step=[], error='',
                 # jsonencode writes the N x 2 cell column by column
                 setup=[k_ for k_, _ in si] + [v for _, v in si])
    sp = os.path.join(out_dir, 'summary.json')
    flights = []
    if os.path.exists(sp):
        with open(sp) as f:
            flights = json.load(f)['flights']
    # the model reads the firmware off the FIRST entry: a flight on its own fills the places ahead of it with its own
    # entry, not with empty ones
    while len(flights) < k:
        flights.append(dict(entry))
    flights[k - 1] = entry
    with open(sp, 'w') as f:
        json.dump(dict(flights=flights, error=''), f)
    if exclude:
        with open(os.path.join(out_dir, 'exclude.json'), 'w') as f:
            json.dump({'reason': exclude}, f)
    return path


def preload():
    """The engine's process started (its first answer takes a second or more): what the window does while it waits
    for a log."""
    if engine_exe():
        _engine().call('version')


def advice_available():
    """(ok, why not) for the filter advisor: pidscope-engine there or not."""
    return available()


def advise(flight, k=1, prop_in=None):
    """pidscope-ml's filter advisor on one flight, written as for the model; its result as the engine gives it (the
    findings, each 'kind' apply or note, 'set' {CLI name: value} where it has values, the texts to show: 'title',
    'detail', a note's 'look' (the tab to see it in) or 'held_text'; 'facts', the prop wash's 'text'). prop_in: the
    craft's prop size in inches as the pilot gives it (no log has it)."""
    eng = _engine()
    with tempfile.TemporaryDirectory(prefix='pidscope_advice_') as d:
        path = write_analysis(flight, d, k, compress=False, unfilt=True)
        out = eng.call('advise', path=path, **({'prop_in': prop_in} if prop_in else {}))
    out.pop('file', None)
    return out


def predict_file(path, model=None):
    """The model on an analysis file as it stands."""
    return _engine().call('predict', path=os.fspath(path), **({'model': model} if model else {}))


def predict(flight, model=None, k=1, freq=None, vbat=True, exclude=None):
    """Per axis: the measured or learned plant and, on Betaflight, the motor-structure plant for the autotune
    (freq/mag/phase plus its tune rule). k: the flight's place in its log (flight_<k>). freq: the grid the
    motor-structure plant is given on (default the model's own, 200 points log-spaced 1..500 Hz; GRID for the
    autotune)."""
    eng = _engine()
    with tempfile.TemporaryDirectory(prefix='pidscope_plant_') as d:
        kw = dict(path=write_analysis(flight, d, k, vbat, exclude, compress=False))
        if freq is not None:
            kw['freq'] = np.asarray(freq, dtype=float).tolist()
        if model:
            kw['model'] = model
        out = eng.call('predict', **kw)
    out.pop('file', None)
    return out


# The autotune's grid for an estimated plant: the 0.4 Hz spacing of a chirp's 2.5 s Welch segments, up to the top
# of the model's range. Without a chirp nothing marks where the measurement ends; the plant's own rule (aim
# tune_pm_margin_deg above the preset, keep the crossover within tune_wcp_max_ratio of the flown one) is what holds
# the tune near the flown loop.
GRID = np.round(np.arange(0, 1251) * 0.4, 10)
F_TOP = 500.0


def plant_id(flight, axis, p):
    """A search input (ChirpId) from the model's motor-structure plant of one axis and the flight's header."""
    from ..chirp.identify import AXES, ChirpId
    from ..io import params

    f = np.asarray(p['freq'], dtype=float)
    G = np.asarray(p['mag'], dtype=float) * np.exp(1j * np.asarray(p['phase'], dtype=float))
    pos = GRID[1:]
    if len(f) != len(pos) or not np.allclose(f, pos):
        # another grid: magnitude in log, phase unwrapped
        mag = np.exp(np.interp(np.log(pos), np.log(f), np.log(np.abs(G))))
        ph = np.interp(np.log(pos), np.log(f), np.unwrap(np.angle(G)))
        G = mag * np.exp(1j * ph)
    Gp = np.r_[1e9 + 0j, G]  # DC: the integrator, read only by the reported step
    si = flight.setup_info
    fp = params.filter_params(si)
    # the median throttle in the air (over 5 %): where a dynamic D-term lowpass sat while the model's plant was flown
    thr = np.asarray(flight.T['setpoint_3_'], dtype=float) / 1000 if 'setpoint_3_' in flight.T else np.zeros(0)
    air = thr[thr > 0.05]
    fp['throttle'] = float(np.median(air)) if air.size else None
    fs_pid = fp['pid_rate_hz'] if fp['pid_rate_hz'] > 0 else 1000 * flight.lograte
    return ChirpId(ok=True, freq=GRID.copy(), G_plant=Gp, C_track=np.ones(len(GRID)), gains=params.pid_gains(si, axis),
                   fp=fp, FsPid=fs_pid, axisIdx=axis, axisName=AXES[axis], fTrust=F_TOP)


def tune_axis(flight, axis, p, preset='EXPERT'):
    """The search on an estimated plant with the preset and the plant's own rule. A plant the model refused (yaw it
    could not measure) gives ok False with the reason."""
    from ..autotune import presets, search

    out = dict(ok=False, reason='', k_from=p.get('k_from'), lag_from=p.get('lag_from'), lag_note=p.get('lag_note', ''),
               on_chirp_logs=p.get('on_chirp_logs'), gains=None, pm=np.nan, ms=np.nan, wcp=np.nan, pm0=np.nan,
               wcp0=np.nan, notes=[])
    if 'freq' not in p:
        out['reason'] = p.get('refused', 'no plant')
        return out
    from ..io import params
    if params.flown_with_adrc(flight.setup_info):
        out['reason'] = params.ADRC  # the plant stands; the flown gains it would scale are not gains
        return out
    id_ = plant_id(flight, axis, p)
    g = id_.gains
    d_hi = 1.0 if g.get('dMax') and g['dMax'] > g['D'] else 1.25
    r = search.autotune_search(id_, presets.search_options(preset, dict(dClampHi=d_hi), p))
    out.update(ok=r.ok, reason=r.reason, notes=r.notes, pm=r.pm, ms=r.ms, wcp=r.wcp, pm0=r.pm0, wcp0=r.wcp0,
               gains={k: r.gains[k] for k in 'PIDF'} if r.ok else None)
    return out
