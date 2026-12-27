"""The Spectra tab (the Octave app's Spectral Analyzer): per axis the spectrum of one signal, or two (the second
dotted), over the whole band and below 100 Hz; any of the analyzer's ten signals, its smoothing, PSD or amplitude,
the Y range, which axes; the flights ticked in the side bar drawn with the highlighted one, and each flight's
filter and setpoint delays."""
import html

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout,
                               QWidget)

from ..core import delays, motor_noise, spectrum
from . import theme
from .enlarge import Part
from .flight_tabs import card, keep_one_on, plot, say_failed
from .worker import AnalysisTab, empty_range

AXES = ('Roll', 'Pitch', 'Yaw')
SMOOTHING = ('low', 'low-med', 'medium', 'med-high', 'high')  # 1..5, the window's 3 by default
Y_PSD, Y_AMP = (-50.0, 20.0), (0.0, 0.5)  # the window's Y limits
SUB_HZ = 100
LEFT_AXIS_PX = 52
RIGHT_COLUMN = ('below 100 Hz', 'motor noise', 'nothing')  # the window's right column, below 100 Hz by default


def _ms(v):
    return '-' if v is None or not np.isfinite(v) else f'{v:.1f}'


def delay_line(d):
    """One flight's delays as the analyzer's Delay menu offers them, all at once."""
    sp = '/'.join(_ms(x) for x in d['sp_gyro_ms'])
    return (f'gyro filters {_ms(d["gyro_filter_ms"])} ms  ·  D-term filters {_ms(d["dterm_filter_ms"])} ms  ·  '
            f'setpoint to gyro {sp} ms  ·  setpoint smoothing {_ms(d["sp_smoothing_ms"])} ms  ·  '
            f'phase gyro {d["gyro_phase_deg"]}°, D-term {d["dterm_phase_deg"]}°')


class SpectraTab(QWidget, AnalysisTab):
    COMPARES = True

    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.compare, self.res = None, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        bar = QHBoxLayout()
        names = [s[1] for s in spectrum.SIGNALS]
        self.sig1, self.sig2 = QComboBox(), QComboBox()
        self.sig1.addItems(names)
        self.sig2.addItems(['none'] + names)
        self.sig2.setCurrentIndex(2)  # gyro prefilt with gyro, the window's default pair
        self.smooth = QComboBox()
        self.smooth.addItems(SMOOTHING)
        self.smooth.setCurrentIndex(2)
        self.psd = QCheckBox('PSD (dB)')
        self.psd.setChecked(True)
        self.ylo, self.yhi = QDoubleSpinBox(decimals=1), QDoubleSpinBox(decimals=1)
        for w, v in ((self.ylo, Y_PSD[0]), (self.yhi, Y_PSD[1])):
            w.setRange(-200, 200)
            w.setValue(v)
        self.axes_on = [QCheckBox(n[0]) for n in AXES]
        for c in self.axes_on:
            c.setChecked(True)
        keep_one_on(self.axes_on)
        self.right = QComboBox()  # the window's right column: the spectrum below 100 Hz, or the motor noise
        self.right.addItems(RIGHT_COLUMN)
        for label, w in (('Signal', self.sig1), ('and', self.sig2), ('smoothing', self.smooth)):
            bar.addWidget(QLabel(label, objectName='dim'))
            bar.addWidget(w)
            bar.addSpacing(6)
        bar.addWidget(self.psd)
        bar.addSpacing(6)
        bar.addWidget(QLabel('Y', objectName='dim'))
        bar.addWidget(self.ylo)
        bar.addWidget(QLabel('to', objectName='dim'))
        bar.addWidget(self.yhi)
        bar.addStretch(1)
        lay.addLayout(bar)

        # what is shown, in the card's header (one row of everything is wider than the window)
        shown = QWidget()
        sl = QHBoxLayout(shown)
        sl.setContentsMargins(0, 0, 0, 0)
        for c in self.axes_on:
            sl.addWidget(c)
        sl.addSpacing(10)
        sl.addWidget(QLabel('right', objectName='dim'))
        sl.addWidget(self.right)
        c, v = card('Spectrum', right=shown)
        self.delays = QLabel('')
        self.delays.setTextFormat(Qt.RichText)
        self.delays.setWordWrap(True)
        v.addWidget(self.delays)
        self.grid = QGridLayout()
        self.full, self.low = [], []
        for a in range(3):
            pf = plot('Hz' if a == 2 else None, 'dB')
            pl = plot('Hz' if a == 2 else None, None)
            for p in (pf, pl):
                p.getAxis('left').setWidth(LEFT_AXIS_PX)
            pf.setTitle(f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span>')
            pl.setTitle(f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span>  below {SUB_HZ} Hz')
            pl.setYLink(pf)
            self.grid.addWidget(pf, a, 0)
            self.grid.addWidget(pl, a, 1)
            self.full.append(pf)
            self.low.append(pl)
        self.grid.setColumnStretch(0, 3)
        self.grid.setColumnStretch(1, 1)
        v.addLayout(self.grid, 1)
        lay.addWidget(c, 1)

        for w in (self.sig1, self.sig2, self.smooth):
            w.currentIndexChanged.connect(self._recompute)
        self.psd.toggled.connect(self._psd_toggled)
        for w in (self.ylo, self.yhi):
            w.valueChanged.connect(self._draw)
        for w in self.axes_on:
            w.toggled.connect(self._draw)
        self.right.currentIndexChanged.connect(self._draw)

    # --- what to compute (set_compare and compare_flights come with AnalysisTab) ---------------------------------
    def enlarge(self, pi):
        """An axis' spectrum with the plot right of it."""
        a = next(a for a in range(3) if pi in (self.full[a].getPlotItem(), self.low[a].getPlotItem()))
        shown = [(p, s) for p, s in ((self.full[a], 3), (self.low[a], 1)) if p.isVisible()]
        return Part(shown, 'Spectrum', self.delays.text(),
                    labels={(p.getPlotItem(), 'bottom'): p.getAxis('bottom').labelText or 'Hz' for p, _ in shown})

    def job_args(self):
        s2 = self.sig2.currentIndex()
        return dict(flights=self.compare_flights(), s1=spectrum.SIGNALS[self.sig1.currentIndex()][0],
                    s2=spectrum.SIGNALS[s2 - 1][0] if s2 else None, smoothing=self.smooth.currentIndex() + 1,
                    psd=self.psd.isChecked())

    def compute(self, L, trim, flights, s1, s2, smoothing, psd):
        out = []
        for colour, label, F, tr in flights:
            sel = (F.tta > tr[0] * 1e6) & (F.tta < tr[1] * 1e6)
            out.append(dict(colour=colour, label=label, s1=spectrum.spec_signal(F, tr, s1, smoothing, psd),
                            s2=spectrum.spec_signal(F, tr, s2, smoothing, psd) if s2 else None,
                            delays=delays.filter_delays(F.T, sel, F.lograte, F.debug_mode, F.debug_idx, F.fw_major),
                            motors=motor_noise.harmonics(F.T, sel, F.setup_info, F.lograte * 1000),
                            nyquist=F.lograte * 500, why=empty_range(F, tr)))
        return dict(logs=out, s1=s1, psd=psd)

    def _recompute(self, *_):
        if self.flight is not None:
            self._run()

    def _psd_toggled(self, on):
        lo, hi = Y_PSD if on else Y_AMP
        for w, v in ((self.ylo, lo), (self.yhi, hi)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self._recompute()

    # --- drawing -----------------------------------------------------------------------------------------------
    def show_result(self, res):
        if isinstance(res, Exception):  # the last flight's curves cleared, why on the plots
            self.delays.setText('')
            self.res = None
            say_failed([p for p in self.full + self.low if p.isVisibleTo(self)], res)
            return
        self.res = res
        self._draw()

    def _draw(self, *_):
        for p in self.full + self.low:
            p.clear()
        res = self.res
        if res is None:
            return
        multi = len(res['logs']) > 1
        on = [c.isChecked() for c in self.axes_on]
        mode = RIGHT_COLUMN[self.right.currentIndex()]
        # with nothing on the right the spectra take its quarter too (its stretch kept the column empty)
        self.grid.setColumnStretch(1, 0 if mode == 'nothing' else 1)
        for a in range(3):
            # the axes shown share the height evenly (without a stretch an axis switched back on came back a sliver)
            self.grid.setRowStretch(a, 1 if on[a] else 0)
            self.full[a].setVisible(on[a])
            self.low[a].setVisible(on[a] and mode != 'nothing')
            # below 100 Hz the right plot shares the left one's Y; the motor noise has its own
            self.low[a].setYLink(self.full[a] if mode == 'below 100 Hz' else None)
        top = max(lg['nyquist'] for lg in res['logs'])
        rows = []
        for lg in res['logs']:
            info = str(lg['why']) if lg['why'] else delay_line(lg['delays'])  # a compared flight with none in range
            if mode == 'motor noise' and not lg['why']:  # the flight's RPM filter beside its noise at the harmonics
                mn = lg['motors']
                info += ('  ·  RPM filter: no RPM data in this log' if mn is None else
                         f'  ·  RPM filter: weights {mn["weights"] or "-"}, Q {mn["q"] or "-"}')
            rows.append(f'<span style="color:{lg["colour"]}">&#9679;</span>&nbsp; {html.escape(lg["label"])} &nbsp;'
                        f'<span style="color:{theme.TEXT_DIM}">{html.escape(info)}</span>')
            for a in range(3):
                colour = lg['colour'] if multi else theme.AXIS[a]
                for key, style, width in (('s1', Qt.SolidLine, 1.6), ('s2', Qt.DotLine, 1.1)):
                    s = (lg[key] or [None] * 3)[a]
                    if s is None:
                        continue
                    ok = np.isfinite(s['amp'])
                    pen = pg.mkPen(colour, width=width, style=style)
                    aa = style == Qt.SolidLine  # a dotted path antialiased is slow to stroke
                    self.full[a].plot(s['f'][ok], s['amp'][ok], pen=pen, antialias=aa)
                    if mode == 'below 100 Hz':
                        low = ok & (s['f'] <= SUB_HZ * 1.05)
                        self.low[a].plot(s['f'][low], s['amp'][low], pen=pen, antialias=aa)
        if mode == 'motor noise':
            self._motor_noise(res, multi)
        for a in range(3):
            self.full[a].setXRange(0, top, padding=0)
            if mode == 'below 100 Hz':
                self.low[a].setTitle(f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span>  below {SUB_HZ} Hz')
                self.low[a].setXRange(0, SUB_HZ, padding=0)
                self.low[a].getAxis('bottom').setTicks(None)
            self.full[a].setLabel('left', 'dB' if res['psd'] else 'amplitude')
            if res['s1'] == 'motorAvg':
                self.full[a].enableAutoRange(axis='y')  # the window leaves the motors' Y free
            else:
                self.full[a].setYRange(self.ylo.value(), self.yhi.value(), padding=0)
        names = dict(spectrum.SIGNALS)
        s2 = self.sig2.currentIndex()
        key = f'{theme.SWATCH["solid"]} {names[res["s1"]]}' + (
            f'&nbsp;&nbsp; {theme.SWATCH["dot"]} {self.sig2.currentText()}' if s2 else '')
        self.delays.setText(f'<span style="color:{theme.TEXT_DIM}">{key}</span><br>' + '<br>'.join(rows))

    def _motor_noise(self, res, multi):
        """The window's Motor Noise column: per axis the gyro's noise at the motors' 1st, 2nd and 3rd harmonic,
        mean and s.d. over the flight, after the filters (filled) and before (hollow, dotted), per flight (the RPM
        filter's weights and Q go in each flight's line above the plots)."""
        x = np.arange(1, motor_noise.HARMONICS + 1)
        for a in range(3):
            p = self.low[a]
            p.setTitle(f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span>  motor noise (dB)')
            p.getAxis('bottom').setTicks([[(1, '1st'), (2, '2nd'), (3, '3rd')]])
            p.setXRange(0.5, 3.5, padding=0)
            ys = []
            for lg in res['logs']:
                mn = lg['motors']
                d = None if mn is None else mn['axes'][a]
                if d is None:
                    continue
                colour = lg['colour'] if multi else theme.AXIS[a]
                for avg, sd, filled, style in ((d['avg_pre'], d['sd_pre'], False, Qt.DotLine),
                                               (d['avg'], d['sd'], True, Qt.SolidLine)):
                    if avg is None:
                        continue
                    # the line over all three, the dots where there is a value (a NaN harmonic in the dots made
                    # pyqtgraph warn on every repaint)
                    p.plot(x, avg, pen=pg.mkPen(colour, width=1.6, style=style), connect='finite')
                    ok = np.isfinite(avg)
                    p.plot(np.asarray(x)[ok], avg[ok], pen=None, symbol='o', symbolSize=8,
                           symbolPen=pg.mkPen(colour, width=1.5), symbolBrush=pg.mkBrush(colour) if filled else None)
                    p.addItem(pg.ErrorBarItem(x=x, y=np.nan_to_num(avg), height=2 * np.nan_to_num(sd),
                                              pen=pg.mkPen(colour, width=1)))
                    ys += list(avg - sd) + list(avg + sd)
            ys = [v for v in ys if np.isfinite(v)]
            lo, hi = (-60, 20) if not ys else (min(ys) - max(3, (max(ys) - min(ys)) * 0.15),
                                               max(ys) + max(3, (max(ys) - min(ys)) * 0.15))
            p.setYRange(lo, hi, padding=0)
