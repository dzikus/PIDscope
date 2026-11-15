"""blackbox_decode run on a log and its output picked as PSgetcsv picks it.

The decoder writes one <log>.NN.csv per section; event and GPS files are removed. With several sections, those
under 1 KB hold no flight and are dropped together with their duration label. Files whose name still carries
.bbl/.bfl after the log's own name are the decoder's side outputs and are skipped; Octave looked at the whole name,
so a log named x.BFL.txt (a GitHub attachment) yielded nothing there.
"""
import glob
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

LOG_EXT = ('.bfl', '.bbl', '.txt', '.btfl')
LABEL_CHARS = 18  # PSgetcsv: result(a(k) : a(k)+17)


@dataclass
class Decoded:
    csv: list = field(default_factory=list)
    labels: list = field(default_factory=list)
    output: str = ''
    header: str = None  # the file whose "H" lines head the sections, when it is not the log (QuickSilver)
    gave_up: list = field(default_factory=list)  # sections the decoder hung or failed on (a damaged log), left out


def find_decoder(inav=False):
    """PIDSCOPE_DECODER(_INAV), else the decoder bundled in bin/ of a packaged build, else PATH."""
    env = os.environ.get('PIDSCOPE_DECODER_INAV' if inav else 'PIDSCOPE_DECODER')
    if env:
        return env
    name = ('blackbox_decode_INAV' if inav else 'blackbox_decode') + ('.exe' if os.name == 'nt' else '')
    if getattr(sys, 'frozen', False):
        p = os.path.join(getattr(sys, '_MEIPASS', os.path.dirname(sys.executable)), 'bin', name)
        if os.path.isfile(p):
            return p
    return shutil.which(name) or name


LOG_START = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'  # where the decoder starts a section


def _sections(log):
    """How many sections the decoder will find: it starts one at each of these lines."""
    with open(log, 'rb') as f:
        return f.read().count(LOG_START)


def _is_blackbox(log):
    """A blackbox log by its first header line, whatever its extension (GitHub's attachments come as .log)."""
    try:
        with open(log, 'rb') as f:
            return LOG_START in f.read(65536)
    except OSError:
        return False



def time_limit(log):
    """Seconds the decoder gets: it reads about 4 MB a second, so 20 s and 2 s a MB leave room many times over. On
    two damaged logs it never ends (no output, all of a core): a fixed 300 s left the window empty for 5 minutes."""
    return 20 + 2 * os.path.getsize(log) / 1e6


def _run(cmd, timeout):
    """(output, ok, hung)"""
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.stdout.decode('latin-1'), p.returncode == 0, False
    except subprocess.TimeoutExpired as e:
        return (e.stdout or b'').decode('latin-1'), False, True


def _hung(log, timeout):
    return TimeoutError(f'blackbox_decode gave up on {os.path.basename(log)} after {timeout:.0f} s: the log looks '
                        'damaged')


def decode(log, outdir, decoder=None, inav=False, sel=None, timeout=None):
    """sel: 1-based sections to keep (others deleted); None keeps every section with data. A section the decoder
    hangs on or fails on is left out (gave_up); a log it hangs on as a whole raises TimeoutError."""
    log, outdir = os.fspath(log), os.fspath(outdir)
    fname, ext = os.path.splitext(os.path.basename(log))
    if ext.lower() == '.json':
        from . import quicksilver
        hdr, csv = quicksilver.to_csv(log, outdir)
        return Decoded(csv=[csv], header=hdr)
    if ext.lower() not in LOG_EXT and not _is_blackbox(log):
        raise ValueError(f'not a blackbox log: {log}')
    decoder = decoder or find_decoder(inav)
    timeout = timeout or time_limit(log)
    n = _sections(log)
    fbase = os.path.join(outdir, fname)
    gave_up = []
    if inav:
        # the INAV decoder has no --output-dir: run it on a copy inside outdir
        src = os.path.join(outdir, fname + ext)
        if os.path.abspath(src) != os.path.abspath(log):
            shutil.copyfile(log, src)
        target = [src]
    else:
        target = ['--output-dir', outdir, log]
    if n > 1:
        # a decoder per section at once: one run decodes them one after another (7 s for a three-flight 30 MB log,
        # 1.6 s its longest flight); their outputs in section order read as one run's
        with ThreadPoolExecutor(min(n, os.cpu_count() or 1)) as pool:
            runs = list(pool.map(lambda k: _run([decoder, '--index', str(k), *target], timeout), range(1, n + 1)))
        if all(h for _, _, h in runs):
            raise _hung(log, timeout)
        # a section it hung on or failed on is left out alone (one crash took every section with it); failed on
        # every one, it reads as a log of one section it fails on
        gave_up = [k for k, (_, good, h) in enumerate(runs, 1) if h or not good]
        if len(gave_up) == n:
            return Decoded(output='\n'.join(o for o, _, _ in runs))
        for k in gave_up:  # whatever it wrote before it stopped
            for f in glob.glob(glob.escape(f'{fbase}.{k:02d}') + '*'):
                os.remove(f)
        out, ok, hung = '\n'.join(o for k, (o, _, _) in enumerate(runs, 1) if k not in gave_up), True, False
    else:
        out, ok, hung = _run([decoder, *target], timeout)
    if hung:
        raise _hung(log, timeout)
    r = Decoded(output=out, gave_up=gave_up)
    if not ok:
        return r

    for pat in ('*.event', '*.gps.gpx', '*.gps.csv'):
        for j in glob.glob(glob.escape(fbase) + pat):
            os.remove(j)
    # .bbl/.bfl looked for after the log's own name: x.bbl.txt (a GitHub attachment) has sections x.bbl.01.csv
    side = lambda f: any(e in os.path.basename(f)[len(fname):].lower() for e in ('.bbl', '.bfl'))  # noqa: E731
    files = [f for f in sorted(glob.glob(glob.escape(fbase) + '*.csv')) if not side(f)]
    if not files:
        return r
    keep = list(range(len(files)))
    if len(files) > 1:
        at = []
        i = out.find('duration')
        while i >= 0:
            at.append(i)
            i = out.find('duration', i + 1)
        labels = [out[at[k]:at[k] + LABEL_CHARS] if k < len(at) else os.path.basename(files[k])
                  for k in range(len(files))]
        small = [os.path.getsize(f) < 1000 for f in files]
        for f, s in zip(files, small):
            if s:
                os.remove(f)
        files = [f for f, s in zip(files, small) if not s]
        labels = [lab for lab, s in zip(labels, small) if not s]
        if not files:
            return r
        keep = list(range(len(files))) if sel is None else [k - 1 for k in sel if 1 <= k <= len(files)]
        for k, f in enumerate(files):
            if k not in keep:
                os.remove(f)
        r.labels = [labels[k] for k in keep]
    r.csv = [files[k] for k in keep]
    return r
