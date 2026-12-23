"""The Spectrogram tab (the Octave app's Freq x Time window): per axis the PSD of 300 ms segments along the flight,
with the motor lines (eRPM or the RPM_FILTER debug) and the dynamic notch centres (FFT_FREQ debug, INAV's gyro
peaks: each axis its own) drawn on it."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QWidget

from ..core import delays, spectrum
from ..io import header
from . import theme
from .enlarge import Part
from .flight_tabs import (MOTORS_WHY, NOTCHES_OFF, NOTCHES_ON, NOTCHES_WHY, card, failed_text, map_line,
                          set_up_view)
from .worker import AnalysisTab

AXES = ('Roll', 'Pitch', 'Yaw')
SIGNALS = (('gyroADC', 'Gyro'), ('gyroPrefilt', 'Gyro before filters'), ('axisD', 'D-term'),
           ('axisDpf', 'D-term before filters'), ('axisP', 'P-term'), ('piderr', 'PID error'),
           ('setpoint', 'Setpoint'), ('pidsum', 'PID sum'))
SMOOTH = ('off', 'low', 'medium', 'high')
FREQ_SMOOTH = (1, 5, 10, 20)  # the Octave window's factors; low is its default
TIME_SMOOTH = (1, 2, 5, 10)
RANGES = ((1000, '0 - 1000 Hz'), (100, '0 - 100 Hz'))
DB_LEVELS = (-30, 10)  # the Octave window's colour limits, kept when auto is off
AUTO_PCT = (5, 99.5)   # auto colours: these percentiles of the shown band
MOTOR_MODES = ('off', '1st harmonic', 'harmonics 1-3')  # off at start, as in the Octave window
MOTOR_HARMONICS = (0, 1, 3)
HARMONIC_STYLE = (Qt.SolidLine, Qt.DashLine, Qt.DotLine)


def spectrogram(L, trim, signal='gyroADC', freq_smooth=5, time_smooth=2):
    t0, t1 = trim
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    n = int(sel.sum())
    tt = L.tta[sel] / 1e6
    windows = spectrum.time_windows(n, L.lograte, time_smooth)
    out = dict(axes=[], motors=None, notches=None, x0=float(tt[0]) if n else 0.0,
               debug=header.mode_name(L.debug_idx, L.debug_mode) or f'{L.debug_mode:g}')
    for a in range(3):
        col = f'{signal}_{a}_'
        y = np.asarray(L.T[col], float)[sel] if col in L.T else None
        if y is None or not np.any(y):
            out['axes'].append(None)  # D-term on yaw, or a signal the log does not have
            continue
        Tm, f, S = spectrum.time_freq(y, L.lograte, freq_smooth, time_smooth)
        if not S.size:
            out['axes'].append(None)
            continue
        # the motor lines estimated from each window's peaks, for a log without RPM data (PSfreqTime's RPM est.:
        # PSestimateRPM on the map, a 7-window mean); S runs from the top frequency down
        _, harm = spectrum.estimate_rpm(f, np.flipud(S).T, 3)
        out['axes'].append(dict(Tm=Tm, f=f, S=S, est=spectrum.smooth_estimate(harm, 7)))
    first = next((x for x in out['axes'] if x is not None), None)
    if first is None:
        return out
    fmax = first['f'][-1]
    hz = spectrum.motor_hz(L.T, sel, L.setup_info, L.debug_mode, L.debug_idx)
    if hz is not None:
        out['motors'] = spectrum.time_lines(hz, windows, fmax)
    od = delays.debug_overlays(L.T, sel, L.debug_mode, L.debug_idx, L.fw_major)
    nd, out['notches_off'] = od['notch'], od.get('notch_off', False)
    if nd is not None:
        out['notches'] = spectrum.per_axis(nd, lambda n: spectrum.time_lines(n, windows, fmax, harmonics=(1,)))
    return out


class SpectrogramTab(QWidget, AnalysisTab):
    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        bar = QHBoxLayout()
        self.signal = QComboBox()
        self.signal.addItems([s[1] for s in SIGNALS])
        self.fsm, self.tsm = QComboBox(), QComboBox()
        for w in (self.fsm, self.tsm):
            w.addItems(SMOOTH)
            w.setCurrentIndex(1)
        self.range = QComboBox()
        self.range.addItems([r[1] for r in RANGES])
        self.lo, self.hi = QSpinBox(), QSpinBox()
        for w, v in ((self.lo, DB_LEVELS[0]), (self.hi, DB_LEVELS[1])):
            w.setRange(-120, 80)
            w.setSuffix(' dB')
            w.setValue(v)
        self.auto = QCheckBox('auto')  # colours from the data; editing a limit turns it off
        self.auto.setChecked(True)
        self._setting = False
        self.motor_mode = QComboBox()
        self.motor_mode.addItems(MOTOR_MODES)
        self.show_notches = QCheckBox('dynamic notches')  # off at start, as in the Octave window
        self.show_est = QCheckBox('RPM est.')
        self.show_est.setToolTip('motor lines estimated from the spectrum (harmonics 1 to 3), for a log without RPM '
                                 'data')
        # what is computed above the card, how it is drawn in the card's header (one row is wider than the window)
        for label, w in (('Signal', self.signal), ('smoothing: frequency', self.fsm), ('time', self.tsm),
                         ('range', self.range)):
            bar.addWidget(QLabel(label, objectName='dim'))
            bar.addWidget(w)
            bar.addSpacing(6)
        bar.addStretch(1)
        self.readout = QLabel('', objectName='dim')  # what lies under the mouse
        bar.addWidget(self.readout)
        lay.addLayout(bar)

        draw = QWidget()
        dl = QHBoxLayout(draw)
        dl.setContentsMargins(0, 0, 0, 0)
        for label, w in (('colours', self.lo), ('to', self.hi), (None, self.auto), ('motor lines', self.motor_mode),
                         (None, self.show_est), (None, self.show_notches)):
            if label:
                dl.addWidget(QLabel(label, objectName='dim'))
            dl.addWidget(w)
            dl.addSpacing(6)
        self.card, v = c, _ = card('Spectrogram', right=draw)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground(theme.PANEL)
        self.plots, self.imgs, self.lines = [], [], []
        cmap = pg.colormap.get(theme.HEAT_CMAP)
        for a in range(3):
            p = set_up_view(self.glw.addPlot(row=a, col=0))
            p.setLabel('left', f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span>  Hz')
            p.showGrid(x=False, y=True, alpha=theme.GRID_ALPHA)
            if a == 2:
                p.setLabel('bottom', 's')
            else:
                p.getAxis('bottom').setStyle(showValues=False)
            if a:
                p.setXLink(self.plots[0])
            img = pg.ImageItem()
            img.setColorMap(cmap)
            p.addItem(img)
            self.plots.append(p)
            self.imgs.append(img)
            self.lines.append([])
        self.cbar = pg.ColorBarItem(values=DB_LEVELS, colorMap=cmap, label='PSD (dB)', interactive=False)
        self.cbar.setImageItem(self.imgs)
        self.glw.addItem(self.cbar, row=0, col=1, rowspan=3)
        self.glw.scene().sigMouseMoved.connect(self._hover)
        v.addWidget(self.glw, 1)
        lay.addWidget(c, 1)

        for w in (self.signal, self.fsm, self.tsm):
            w.currentIndexChanged.connect(self._recompute)
        self.range.currentIndexChanged.connect(self._draw)
        for w in (self.lo, self.hi):
            w.valueChanged.connect(self._user_levels)
        self.auto.toggled.connect(self._draw)
        self.motor_mode.currentIndexChanged.connect(self._draw)
        self.show_notches.toggled.connect(self._draw)
        self.show_est.toggled.connect(self._draw)

    def compute(self, L, trim, **kw):
        return spectrogram(L, trim, **kw)

    def enlarge(self, pi):
        return Part([self.card], hide=[p for p in self.plots if p is not pi], labels={(pi, 'bottom'): 's'},
                    rows=(self.glw, [a for a in range(3) if self.plots[a] is not pi]))

    def job_args(self):
        return dict(signal=SIGNALS[self.signal.currentIndex()][0], freq_smooth=FREQ_SMOOTH[self.fsm.currentIndex()],
                    time_smooth=TIME_SMOOTH[self.tsm.currentIndex()])

    def _recompute(self, *_):
        if self.flight is not None:
            self._run()

    def show_result(self, res):
        err = res if isinstance(res, Exception) else None
        self.res = None if err else res
        self._draw()
        if err:  # why on the first plot, wrapped (in the readout above, unwrapped, it widened the window)
            self.readout.setText('')
            p = self.plots[0]
            x, y = (sum(r) / 2 for r in p.vb.viewRange())
            t = pg.TextItem(failed_text(err), color=theme.TEXT_DIM, anchor=(0.5, 0.5))
            t.setPos(x, y)
            p.addItem(t, ignoreBounds=True)
            self.lines[0].append(t)  # gone with the next draw

    def _user_levels(self, *_):
        if not self._setting:
            self.auto.setChecked(False)
        self._levels()

    def _levels(self, *_):
        lv = (self.lo.value(), max(self.hi.value(), self.lo.value() + 1))
        self.cbar.setLevels(lv)

    def _auto_levels(self, top):
        v = [ax['S'][ax['f'][::-1] <= top] for ax in self.res['axes'] if ax is not None]
        v = np.concatenate([x[np.isfinite(x)] for x in v]) if v else np.zeros(0)
        if not v.size:
            return
        self._setting = True
        self.lo.setValue(int(np.floor(np.percentile(v, AUTO_PCT[0]))))
        self.hi.setValue(int(np.ceil(np.percentile(v, AUTO_PCT[1]))))
        self._setting = False

    def _draw(self, *_):
        for p, img, lines in zip(self.plots, self.imgs, self.lines):
            img.clear()
            for it in lines:
                p.removeItem(it)
            lines.clear()
            p.setTitle(None)
        res = self.res
        if res is None:
            return
        self.motor_mode.setEnabled(res['motors'] is not None)
        self.motor_mode.setToolTip('' if res['motors'] is not None else MOTORS_WHY)
        n_harm = MOTOR_HARMONICS[self.motor_mode.currentIndex()]
        self.show_notches.setEnabled(res['notches'] is not None)
        # a greyed box says why when the mouse rests on it (Qt shows a disabled widget's tooltip)
        self.show_notches.setToolTip(NOTCHES_ON if res['notches'] is not None else
                                     NOTCHES_OFF if res.get('notches_off') else NOTCHES_WHY.format(res['debug']))
        sig = SIGNALS[self.signal.currentIndex()][1]
        c = theme.overlay(theme.HEAT_CMAP)
        top = None
        for a, ax in enumerate(res['axes']):
            p, img = self.plots[a], self.imgs[a]
            if ax is None:
                p.setTitle(f'<span style="color:{theme.TEXT_DIM}">{AXES[a]}: no {sig} in this log</span>')
                continue
            Tm, f, S = ax['Tm'], ax['f'], ax['S']
            dt = Tm[1] - Tm[0] if len(Tm) > 1 else 0.15
            df = f[1] - f[0]
            x = res['x0'] + Tm
            img.setImage(np.flipud(S).T, autoLevels=False)
            img.setRect(pg.QtCore.QRectF(x[0] - dt / 2, -df / 2, dt * len(Tm), df * len(f)))
            ax['x'], ax['dt'], ax['df'] = x, dt, df
            top = min(RANGES[self.range.currentIndex()][0], f[-1])
            p.setYRange(0, top, padding=0)
            p.setXRange(x[0], x[-1], padding=0)
            if res['motors'] is not None and n_harm:
                M = res['motors']
                for m in range(M.shape[1]):
                    for h in range(min(n_harm, M.shape[2])):
                        self.lines[a].append(map_line(p, x, M[:, m, h], c['motors'][m % 4], 1.6, HARMONIC_STYLE[h]))
            if self.show_est.isChecked():
                for h in range(ax['est'].shape[1]):
                    self.lines[a].append(map_line(p, x, ax['est'][:, h], c['est'], 2.4, HARMONIC_STYLE[h]))
            if res['notches'] is not None and self.show_notches.isChecked():
                N = res['notches'][a]
                for k in range(N.shape[1]):
                    self.lines[a].append(map_line(p, x, N[:, k, 0], c['notches'], 2.2))
        if self.auto.isChecked() and top is not None:
            self._auto_levels(top)
        self._levels()

    def _hover(self, pos):
        if self.res is None:
            return
        for a, p in enumerate(self.plots):
            ax = self.res['axes'][a]
            if ax is None or 'x' not in ax or not p.sceneBoundingRect().contains(pos):
                continue
            pt = p.vb.mapSceneToView(pos)
            c = int(round((pt.x() - ax['x'][0]) / ax['dt']))
            r = int(round(pt.y() / ax['df']))
            if 0 <= c < ax['S'].shape[1] and 0 <= r < ax['S'].shape[0]:
                db = ax['S'][-1 - r, c]
                self.readout.setText(f'{AXES[a]}   {ax["x"][c]:.2f} s   {ax["f"][r]:.0f} Hz   {db:.0f} dB')
            return
