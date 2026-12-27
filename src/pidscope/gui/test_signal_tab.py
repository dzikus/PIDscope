"""The Test signal tab (the Octave app's Test Signal Configuration): a logged signal of the highlighted flight run
through the filters set in the Filters tab (its spectrum and a stretch of its trace, before and after), and on
Apply the same for every loaded flight, kept as the signal 'testSignal' that the Log and Spectra tabs then offer."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..core import filtersim
from . import theme
from .flight_tabs import card, keep_one_on, plot, say_failed
from .worker import AnalysisTab, Job

AXES = ('Roll', 'Pitch', 'Yaw')
WINDOWS = (('0.5 s', 0.5), ('1 s', 1.0), ('2 s', 2.0), ('5 s', 5.0), ('the whole log', np.inf))  # 1 s by default


def hanning(n):
    """Octave's hanning(n): 0.5 - 0.5 cos(2 pi (1:n) / (n + 1)), no zeros at the ends."""
    return 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(1, n + 1) / (n + 1))


def psd(x, fs):
    """The window's preview spectrum: pwelch with a hanning window of the largest power of two up to 4096 samples,
    half overlap; in dB."""
    from scipy.signal import welch  # here, not on top: scipy.signal takes 1 s to import, the window opens without it

    n = int(2 ** np.floor(np.log2(min(4096, len(x)))))
    f, p = welch(np.asarray(x, float), fs, window=hanning(n), nperseg=n, noverlap=n // 2, detrend=False)
    return f, 10 * np.log10(p + 1e-12)


def _throttle(L):
    """The throttle a dynamic lowpass followed in flight, 0..1: Betaflight logs it as setpoint[3] x 1000."""
    return np.asarray(L.T['setpoint_3_'], float) / 1000 if 'setpoint_3_' in L.T else None


class TestSignalTab(QWidget, AnalysisTab):
    """Computed in the pool as the other tabs are: a dynamic lowpass follows the throttle through the whole flight,
    0.3 to 0.6 s an axis of a 4 min flight, and Apply runs three axes of every flight. On the window's own thread
    that froze it at every box ticked and every Filters field changed."""
    applied = Signal()

    def __init__(self, pool=None, filters_tab=None, flights=None):
        super().__init__()
        self.init_analysis(pool)
        self.filters_tab, self.flights = filters_tab, flights or (lambda: [])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        c, v = card('Test signal')
        note = QLabel('A logged signal through the filters set in the Filters tab (no RPM notches: their line '
                      'follows the motors through the log).', objectName='dim')
        note.setWordWrap(True)
        v.addWidget(note)
        self.source = QComboBox()
        self.source.addItems([s[1] for s in filtersim.TEST_SOURCES])
        self.win = QComboBox()
        self.win.addItems([w[0] for w in WINDOWS])
        self.win.setCurrentIndex(1)
        for label, w in (('Source', self.source), ('Trace', self.win)):
            row = QHBoxLayout()
            row.addWidget(QLabel(label, objectName='dim'))
            row.addWidget(w, 1)
            v.addLayout(row)
        row = QHBoxLayout()
        self.axes_on = [QCheckBox(n[0]) for n in AXES]
        self.axes_on[0].setChecked(True)  # roll, as the window starts
        for cb in self.axes_on:
            row.addWidget(cb)
        keep_one_on(self.axes_on)
        v.addLayout(row)
        self.apply_btn = QPushButton('Apply to every log')
        self.apply_btn.clicked.connect(self.apply)
        v.addWidget(self.apply_btn)
        self.status = theme.words(QLabel('', objectName='dim'))
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        v.addStretch(1)
        c.setFixedWidth(300)
        lay.addWidget(c)
        right = QVBoxLayout()
        cs, vs = card('Spectrum, before and after the filters')
        self.psd = plot('Hz', 'PSD (dB)')
        vs.addWidget(self.psd, 1)
        right.addWidget(cs, 1)
        ct, vt = card('Trace, around the middle of the window analysed')
        self.trace = plot('s', None)
        vt.addWidget(self.trace, 1)
        right.addWidget(ct, 1)
        lay.addLayout(right, 1)
        self.source.currentIndexChanged.connect(self._changed)
        self.win.currentIndexChanged.connect(self._changed)
        for cb in self.axes_on:
            cb.toggled.connect(self._changed)
        self.stale = False
        self.applying = None  # the flights Apply is running on
        if filters_tab is not None:
            filters_tab.changed.connect(self._filters_changed)

    def _changed(self, *_):
        if self.flight is not None:
            self._run()

    def _filters_changed(self):
        """The Filters tab's chains changed: drawn now while this tab is shown, else once it is (hidden it took ~15 ms
        of every Filters field stepped, of the 50 a step may take)."""
        if self.isVisible():
            self._changed()
        else:
            self.stale = True

    def showEvent(self, ev):
        super().showEvent(ev)
        # once the window has given the tab what it is owed: shown comes first, and a flight picked while the tab
        # was hidden was run after the last one had been run again
        QTimer.singleShot(0, self._shown)

    def _shown(self):
        if self.stale and self.isVisible():
            self._changed()

    def forgotten(self):
        self.show_result(None)

    def _settings(self):
        return self.filters_tab.settings() if self.filters_tab is not None else None

    def job_args(self):
        return dict(s=self._settings(), src=filtersim.TEST_SOURCES[self.source.currentIndex()][0],
                    axes=[a for a, cb in enumerate(self.axes_on) if cb.isChecked()],
                    wsec=WINDOWS[self.win.currentIndex()][1])

    def _run(self, wait=False):
        self.stale = False
        if self.flight is None or self._settings() is None or self.filters_tab.base is None:
            self.token += 1  # nothing to run a signal through: an answer on its way is not drawn either
            self.show_result(None)
            return
        AnalysisTab._run(self, wait or self.pool is None)

    def compute(self, L, trim, s, src, axes, wsec):
        fs = L.lograte * 1000
        t = L.tta / 1e6
        mid = float(np.mean(trim)) if trim else float(np.mean(t[[0, -1]]))
        k = np.ones(len(t), bool) if wsec >= t[-1] - t[0] else np.abs(t - mid) <= wsec / 2
        fmax = min(fs / 2, 1000)
        out = []
        for a in axes:
            col = f'{src}_{a}_'
            if col not in L.T:
                continue
            raw = np.asarray(L.T[col], float)
            filtered = filtersim.test_chain(raw, s, src, fs, _throttle(L))
            spectra = []
            for y in (raw, filtered):
                f, p = psd(y, fs)
                m = (f > 0) & (f <= fmax)
                spectra.append((f[m], p[m]))
            out.append(dict(axis=a, psd=spectra, raw=raw[k], out=filtered[k]))
        return dict(axes=out, t=t[k], fmax=fmax)

    def show_result(self, res):
        if isinstance(res, Exception):
            say_failed([self.psd, self.trace], res)
            return
        for p in (self.psd, self.trace):
            p.clear()
        if res is None:
            return
        traced = []
        for ax in res['axes']:
            a = ax['axis']
            for (f, p), colour, w in zip(ax['psd'], (theme.RAW, theme.AXIS[a]), (1.0, 1.6)):
                self.psd.plot(f, p, pen=pg.mkPen(colour, width=w))
            self.trace.plot(res['t'], ax['raw'], pen=pg.mkPen(theme.RAW, width=1.0))
            self.trace.plot(res['t'], ax['out'], pen=pg.mkPen(theme.AXIS[a], width=1.6))
            traced += [ax['raw'], ax['out']]
        self.psd.setXRange(0, res['fmax'], padding=0)
        # a flat trace (sticks centred: the setpoint 0 and what the filters leave of it, down to 1e-323) gets +-1
        # around it: autoscaled, its axis had a tick spacing of 0 to divide by on every repaint
        y = np.concatenate(traced + [np.zeros(0)])
        if y.size and np.ptp(y) < 1e-3:  # none traced (no sample in the window): autoscaled, nothing to scale
            self.trace.setYRange(y.mean() - 1, y.mean() + 1, padding=0)
        else:
            self.trace.enableAutoRange(axis='y')

    def apply(self):
        """Every loaded flight's source signal through the filters, as testSignal_0..2_ (zeros where the flight has
        no such signal, as the window fills them)."""
        s = self._settings()
        if s is None or self.applying is not None:
            return
        src = filtersim.TEST_SOURCES[self.source.currentIndex()][0]
        flights = self.applying = list(self.flights())

        def run():
            return [[filtersim.test_chain(L.T[f'{src}_{a}_'], s, src, L.lograte * 1000, _throttle(L))
                     if f'{src}_{a}_' in L.T else np.zeros(len(L.tta)) for a in range(3)] for L in flights]

        self.apply_btn.setEnabled(False)
        self.status.setText('Applying...')
        job = Job(run)
        job.signals.done.connect(self._applied)
        if self.pool is None:
            job.run()
        else:
            self.pool.start(job)

    def _applied(self, _token, res):
        """The flights get their columns here, on the window's thread (the advisor's reads a flight's columns)."""
        flights, self.applying = self.applying or [], None
        self.apply_btn.setEnabled(True)
        if isinstance(res, Exception):
            self.status.setText(f'Could not apply: {type(res).__name__}: {res}')
            return
        for L, cols in zip(flights, res):
            for a, y in enumerate(cols):
                L.T[f'testSignal_{a}_'] = y
        n = len(flights)
        self.status.setText(f'Applied to {n} flight{"s" if n != 1 else ""}: "Test signal" is in the Log and Spectra '
                            f'tabs now.')
        self.applied.emit()
