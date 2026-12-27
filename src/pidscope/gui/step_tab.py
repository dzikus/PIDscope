"""The Step response tab: per axis the deconvolved step (mean and its s.d. band) and its numbers, with the Step
Response window's settings (smoothing, Y correction, the stick-rate band, the latency method). Flights ticked in the
side bar are drawn with the highlighted one, each in its colour, and listed under the plot with their P, I, D,
D max and F and their step numbers (the Octave window's PID column)."""
import html

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import step
from . import readout, theme
from .flight_tabs import NO_SETPOINT, failed_text, set_up_view
from .worker import NO_SAMPLE, AnalysisTab, empty_range

AXES = ('Roll', 'Pitch', 'Yaw')
SMOOTH = ('none', 'low', 'medium', 'high')
RATE_MIN, RATE_MIN_ROTORFLIGHT = 40, 20  # where the stick-rate band starts (deg/s)


def pid_names(fw_type):
    """What the numbers of a flight's 'P,I,D,..' are, as the Octave window names them per firmware: INAV's fourth is
    its control derivative, Rotorflight logs no D max, KISS and the rest P, I, D alone."""
    fw = (fw_type or '').lower()
    if fw in ('betaflight', 'emuflight'):
        return 'P, I, D, D max, F'
    return {'inav': 'P, I, D, cD', 'rotorflight': 'P, I, D, F'}.get(fw, 'P, I, D')


def compute(L, trim, smooth=1, ycorr=False, rmin=40, rmax=500):
    t0, t1 = trim
    sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
    why = empty_range(L, trim)  # a flight compared with others, none in its range: its row says so
    out = []
    for a in range(3):
        H, G = L.T[f'setpoint_{a}_'][sel], L.T[f'gyroADC_{a}_'][sel]
        S, t = step.step_response(H, G, L.lograte, ycorr, smooth, step.step_subsample(len(H), L.lograte), rmin, rmax)
        m = step.step_metrics(S, t)
        out.append(dict(S=S, t=t[:S.shape[1]] if S.size else t, m=m, why=why,
                        xcorr=step.steps_xcorr_latency(S, H, G, L.lograte)))
    return out


class StepCard(QFrame):
    def __init__(self, name, colour):
        super().__init__(objectName='card')
        self.colour = colour
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        t = QLabel(name, objectName='title')
        t.setStyleSheet(f'color: {colour};')
        head.addWidget(t)
        head.addStretch(1)
        self.segs = QLabel('', objectName='dim')
        head.addWidget(self.segs)
        lay.addLayout(head)
        self.plot = pg.PlotWidget()
        set_up_view(self.plot.getPlotItem())
        self.plot.showGrid(x=True, y=True, alpha=theme.GRID_ALPHA)
        self.plot.setLabel('bottom', 'ms')
        self.plot.setXRange(0, 300)
        lay.addWidget(self.plot, 1)
        g = QGridLayout()
        g.setHorizontalSpacing(18)
        self.vals = {}
        for i, key in enumerate(('Latency', 'Peak', 'Peak at', 'Settles to')):
            g.addWidget(QLabel(key, objectName='dim'), 0, i)
            v = QLabel('-', objectName='title')
            g.addWidget(v, 1, i)
            self.vals[key] = v
        lay.addLayout(g)
        self.head = QLabel('', objectName='dim')
        self.head.setWordWrap(True)  # unwrapped, a wider font (Windows) made three cards wider than the screen
        self.set_pid_names(pid_names('Betaflight'))
        lay.addWidget(self.head)
        self.rows = QLabel('')
        self.rows.setTextFormat(pg.QtCore.Qt.RichText)
        self.rows.setWordWrap(True)  # a long log name wraps; unwrapped it widens the whole window
        lay.addWidget(self.rows)
        self._rows = []

    def set_pid_names(self, names):
        self.head.setText(f'{names}  ·  segments  ·  latency  ·  peak')

    def show_axis(self, results, use_xcorr, no_setpoint=False):
        """results: [(colour, label, 'P,I,D,Dm,F', the axis' result)], the highlighted flight first; no_setpoint:
        the highlighted flight has none to step from (KISS), which the empty plot says."""
        self.plot.clear()
        for v in self.vals.values():
            v.setText('-')
        multi = len(results) > 1
        html_rows, self._rows = [], []
        for i, (colour, label, pidf, r) in enumerate(results):
            m = r['m']
            n = r['S'].shape[0]
            why = r.get('why')
            if i == 0:
                self.segs.setText(f'{n} segments' if n else NO_SAMPLE if why else NO_SETPOINT if no_setpoint else
                                  'no steps in the band')
            lat = r['xcorr'] if use_xcorr else m['latency']
            ms = f'{lat:.1f} ms' if np.isfinite(lat) else 'no latency'
            nums = (f'{n} seg  ·  {ms}  ·  {m["peak"]:.2f} at {m["peakTime"]:.0f} ms'
                    if m['mean'] is not None else str(why) if why else f'{n} seg  ·  no step')
            # the dot is the flight (the side bar names it): a name here would wrap and shift the plots
            self._rows.append(f'{pidf}  ·  {nums}')
            html_rows.append(f'<span style="color:{colour}">&#9679;</span>&nbsp; {html.escape(pidf)} &nbsp;·&nbsp; '
                             f'{html.escape(nums)}')
            if m['mean'] is None:
                continue
            t = r['t']
            c = pg.mkColor(colour if multi else self.colour)
            if i == 0:
                band = pg.mkColor(c)
                band.setAlphaF(0.18)
                # the band's edges as curves: data items without a pen get no path in pyqtgraph 0.14 and the band
                # vanished
                hi = pg.PlotCurveItem(t, m['mean'] + m['sd'])
                lo = pg.PlotCurveItem(t, m['mean'] - m['sd'])
                self.plot.addItem(pg.FillBetweenItem(hi, lo, brush=band))
                self.vals['Latency'].setText(f'{lat:.1f} ms' if np.isfinite(lat) else '-')
                self.vals['Peak'].setText(f'{m["peak"]:.2f}')
                self.vals['Peak at'].setText(f'{m["peakTime"]:.0f} ms')
                self.vals['Settles to'].setText(f'{m["settleMin"]:.2f}..{m["settleMax"]:.2f}')
            self.plot.plot(t, m['mean'], pen=pg.mkPen(c, width=2 if i == 0 else 1.6))
            if np.isfinite(lat):  # the latency read (half height or xcorr) as a line where it was measured
                self.plot.addItem(pg.InfiniteLine(pos=lat, angle=90,
                                                  pen=pg.mkPen(c, width=1, style=pg.QtCore.Qt.DashLine)))
                label = pg.TextItem(f'{lat:.1f} ms', color=c, anchor=(0, 1))
                label.setPos(lat, 0.02 + 0.08 * i)  # one above the other when logs are compared
                self.plot.addItem(label, ignoreBounds=True)
        self.plot.addLine(y=1, pen=pg.mkPen(theme.TEXT_DIM, width=1, style=pg.QtCore.Qt.DashLine))
        self.rows.setText('<br>'.join(html_rows))

    def failed(self, err):
        """The computation raised: the last flight's step and numbers cleared, why under the plot."""
        self.plot.clear()
        for v in self.vals.values():
            v.setText('-')
        self.segs.setText('')
        self._rows = []
        self.rows.setText(html.escape(failed_text(err)).replace('\n', ' '))

    def rows_text(self):
        """The rows under the plot as plain text, one per flight (for tests)."""
        return list(self._rows)


class StepTab(QWidget, AnalysisTab):
    COMPARES = True

    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        top = QHBoxLayout()
        top.addWidget(QLabel('Smoothing', objectName='dim'))
        self.smooth = QComboBox()
        self.smooth.addItems(SMOOTH)
        top.addWidget(self.smooth)
        self.ycorr = QCheckBox('Y correction')
        top.addWidget(self.ycorr)
        top.addSpacing(12)
        top.addWidget(QLabel('Stick rate', objectName='dim'))
        self.rmin, self.rmax = QSpinBox(), QSpinBox()
        for w, v in ((self.rmin, RATE_MIN), (self.rmax, 500)):
            w.setRange(0, 2000)
            w.setValue(v)
            w.setSuffix(' deg/s')
            top.addWidget(w)
        # Rotorflight's band starts lower: while one is shown, and the box as it was left for the others
        self.rotorflight, self.rmin_others = False, RATE_MIN
        top.addSpacing(12)
        top.addWidget(QLabel('Latency', objectName='dim'))
        self.lat = QComboBox()
        # "xcorr" as the Octave window has it: "cross-correlation" put the bar 9 px over the screen at 150 %
        self.lat.addItems(('half height', 'xcorr'))
        self.lat.setToolTip('the time the step takes to half its height, or the lag of the largest cross-correlation '
                            'between setpoint and gyro')
        top.addWidget(self.lat)
        top.addStretch(1)
        # a ringing's period: two clicks on a step (PSstepPeriod), and clearing the marks (the window's Markup)
        self.period_btn = QPushButton('Period')
        self.clear_btn = QPushButton('Clear marks')
        top.addWidget(self.period_btn)
        top.addWidget(self.clear_btn)
        lay.addLayout(top)
        self.smooth.currentIndexChanged.connect(self._changed)
        self.ycorr.toggled.connect(self._changed)
        self.lat.currentIndexChanged.connect(self._draw)  # both latencies are in the result: drawn, not computed
        self.rerun_on_edit(self.rmin, self.rmax)
        row = QHBoxLayout()
        self.cards = [StepCard(n, theme.AXIS[i]) for i, n in enumerate(AXES)]
        for c in self.cards:
            row.addWidget(c, 1)
        lay.addLayout(row, 1)
        self.period = readout.PeriodTool([c.plot for c in self.cards], ms_per_unit=1.0)
        self.period_btn.clicked.connect(self.period.start)
        self.clear_btn.clicked.connect(self.period.clear)

    def set_flight(self, L, trim):
        rf = L.fw_type.lower() == 'rotorflight'
        if rf != self.rotorflight:
            # set for the Rotorflight flights alone: it stayed at 20 for a Betaflight flight shown after one, and a
            # value typed for a Rotorflight flight went back to 20 at the next one
            if rf:
                self.rmin_others = self.rmin.value()
            self.rmin.setValue(RATE_MIN_ROTORFLIGHT if rf else self.rmin_others)
            self.rotorflight = rf
        AnalysisTab.set_flight(self, L, trim)

    def _changed(self, *_):
        if self.flight is not None:
            self._run()

    def job_args(self):
        return dict(flights=self.compare_flights(), args=(self.smooth.currentIndex() + 1, self.ycorr.isChecked(),
                                                           self.rmin.value(), self.rmax.value()))

    def compute(self, L, trim, flights, args):
        return [dict(colour=c, label=lab, L=F, axes=compute(F, tr, *args)) for c, lab, F, tr in flights]

    def show_result(self, res):
        self.res = None if isinstance(res, Exception) else res
        if self.res is None:
            for card in self.cards:
                card.failed(res)
            return
        self._draw()

    def _draw(self, *_):
        res = self.res
        if res is None:
            return
        for a, card in enumerate(self.cards):
            card.set_pid_names(pid_names(res[0]['L'].fw_type))  # the highlighted flight's firmware
            card.show_axis([(d['colour'], d['label'], (d['L'].roll_pidf, d['L'].pitch_pidf, d['L'].yaw_pidf)[a],
                             d['axes'][a]) for d in res], self.lat.currentIndex() == 1,
                           no_setpoint=res[0]['L'].setpoint_missing)
