"""The Freq x Throttle tab (the Octave app's Frequency x Throttle window): four columns, each one signal of one of
the compared flights (the highlighted one is A, the ticked ones B, C, D) as a map of frequency against throttle for
roll, pitch and yaw; presets that fill the columns; per column a <100 Hz zoom with the mean and peak of a band and
its colour limit; the smoothing, PSD or amplitude, the colour map; the motor lines, the dynamic notches and the
motor lines estimated from the map; the TPA hint on roll and pitch."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QRectF, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QSpinBox,
                               QVBoxLayout, QWidget)

from ..core import delays, spectrum
from ..io import header
from ..octave import str2double
from . import theme
from .enlarge import Part
from .flight_tabs import (MOTORS_WHY, NOTCHES_OFF, NOTCHES_ON, NOTCHES_WHY, card, failed_text, map_line,
                          set_up_view)
from .worker import AnalysisTab

AXES = ('Roll', 'Pitch', 'Yaw')
COLUMNS = 4
MAP_AXIS_PX = 56  # every map's Hz axis, the first column's with the axis names
LETTERS = 'ABCD'
SIG = [s[0] for s in spectrum.THR_SIGNALS]
# Octave's presets: (signal, log letter) for the four columns
PRESETS = (
    ('1. Gyro prefilt | Gyro | D-term prefilt | D-term', (('gyroPrefilt', 0), ('gyroADC', 0), ('axisDpf', 0),
                                                         ('axisD', 0))),
    ('2. Gyro prefilt | Gyro | P-term | D-term', (('gyroPrefilt', 0), ('gyroADC', 0), ('axisP', 0), ('axisD', 0))),
    ('3. Gyro | D-term | Setpoint | PID error', (('gyroADC', 0), ('axisD', 0), ('setpoint', 0), ('piderr', 0))),
    ('4. A|A|B|B Gyro prefilt | Gyro', (('gyroPrefilt', 0), ('gyroADC', 0), ('gyroPrefilt', 1), ('gyroADC', 1))),
    ('5. A|A|B|B D-term prefilt | D-term', (('axisDpf', 0), ('axisD', 0), ('axisDpf', 1), ('axisD', 1))),
    ('6. A|B|C|D Gyro prefilt', tuple(('gyroPrefilt', i) for i in range(4))),
    ('7. A|B|C|D Gyro', tuple(('gyroADC', i) for i in range(4))),
    ('8. A|B|C|D D-term', tuple(('axisD', i) for i in range(4))),
    ('9. A|B|C|D PID error', tuple(('piderr', i) for i in range(4))),
)
SMOOTHING = ('low', 'low-med', 'medium', 'med-high', 'high')
SCALE = {False: 0.5, True: 10.0}  # the upper colour limit by default: amplitude, PSD (dB)
BASE = {False: 0.0, True: -40.0}  # the lower one
MOTOR_MODES = ('off', '1st harmonic', 'harmonics 1-3')
MOTOR_HARMONICS = (0, 1, 3)
TPA_SIGNALS = ('gyroADC', 'gyroPrefilt', 'piderr')


def _overlays(F, tr, fmax):
    """The lines a column of this flight can carry: the motors and the dynamic notches by throttle."""
    sel = (F.tta > tr[0] * 1e6) & (F.tta < tr[1] * 1e6)
    thr = np.asarray(F.T['setpoint_3_'], float)[sel] / 10
    hz = spectrum.motor_hz(F.T, sel, F.setup_info, F.debug_mode, F.debug_idx)
    od = delays.debug_overlays(F.T, sel, F.debug_mode, F.debug_idx, F.fw_major)
    nd = od['notch']
    return dict(motors=None if hz is None else spectrum.throttle_lines(hz, thr, fmax),
                notches=None if nd is None else spectrum.per_axis(
                    nd, lambda n: spectrum.throttle_lines(n, thr, fmax, harmonics=(1,))),
                notches_off=od.get('notch_off', False))


class ColumnHead(QWidget):
    def __init__(self, k):
        super().__init__()
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(6)
        self.signal = QComboBox()
        self.signal.addItems([s[1] for s in spectrum.THR_SIGNALS])
        self.log = QComboBox()
        self.log.setProperty('no_save', True)  # filled with the logs loaded
        for w in (self.signal, self.log):  # a long log name shrinks to the column, the list shows it whole
            w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            w.setMinimumContentsLength(6)
        self.sub = QCheckBox('<100 Hz')
        self.scale = QDoubleSpinBox(decimals=1)
        self.scale.setRange(-100, 200)
        self.scale.setSingleStep(0.5)
        g.addWidget(self.signal, 0, 0, 1, 2)
        g.addWidget(self.log, 0, 2)
        g.addWidget(self.sub, 1, 0)
        g.addWidget(QLabel('scale', objectName='dim'), 1, 1, Qt.AlignRight)
        g.addWidget(self.scale, 1, 2)


class ThrottleTab(QWidget, AnalysisTab):
    COMPARES = True
    USES_TRIM = False  # the whole flight (compute)

    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        bar = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.addItems(['Presets...'] + [p[0] for p in PRESETS])
        self.preset.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)  # the list shows them whole
        self.preset.setMinimumContentsLength(16)
        self.smooth = QComboBox()
        self.smooth.addItems(SMOOTHING)
        self.smooth.setCurrentIndex(2)
        self.psd = QCheckBox('PSD (dB)')  # off by default, as in the Octave window
        self.cmap = QComboBox()
        self.cmap.addItems([c[0] for c in theme.HEAT_MAPS])
        self.f_lo, self.f_hi = QSpinBox(), QSpinBox()
        for w, v in ((self.f_lo, 20), (self.f_hi, 60)):
            w.setRange(0, 100)
            w.setValue(v)
            w.setSuffix(' Hz')
        self.motor_mode = QComboBox()
        self.motor_mode.addItems(MOTOR_MODES)
        self.show_notches = QCheckBox('notches')
        self.show_est = QCheckBox('estimate')
        # two rows: in one, a desktop at 150 % needed 1960 px
        bar2 = QHBoxLayout()
        for row, items in ((bar, (('', self.preset), ('smoothing', self.smooth), ('', self.psd),
                                  ('colours', self.cmap))),
                           (bar2, (('band', self.f_lo), ('to', self.f_hi), ('motor lines', self.motor_mode),
                                   ('', self.show_notches), ('', self.show_est)))):
            for label, w in items:
                if label:
                    row.addWidget(QLabel(label, objectName='dim'))
                row.addWidget(w)
                row.addSpacing(4)
            row.addStretch(1)
            lay.addLayout(row)

        self.card, v = c, _ = card('Frequency by throttle')
        # each column's head placed over its map's plot area by _place_heads (an even share of the width sat off the
        # maps, whose axes take part of each column)
        self.head_row = QWidget()
        self.heads = [ColumnHead(k) for k in range(COLUMNS)]
        for h in self.heads:
            h.setParent(self.head_row)
        self.head_row.setFixedHeight(max(h.sizeHint().height() for h in self.heads))
        v.addWidget(self.head_row)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground(theme.PANEL)
        self.glw.ci.layout.setVerticalSpacing(14)  # a map's 0 Hz label ran into the 1000 Hz one of the map below
        self.maps = []  # [column][axis] -> (plot, image, overlay items)
        for k in range(COLUMNS):
            col = []
            for a in range(3):
                p = set_up_view(self.glw.addPlot(row=a, col=k))
                for side in ('left', 'bottom'):
                    p.getAxis(side).enableAutoSIPrefix(False)  # an empty plot read "throttle % (x0.001)"
                p.setLabel('left', f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span> Hz' if k == 0 else None)
                if a == 2:
                    p.setLabel('bottom', 'throttle %')
                else:
                    p.getAxis('bottom').setStyle(showValues=False)
                p.getAxis('left').setWidth(MAP_AXIS_PX)  # the same in every column, the first's with the names
                img = pg.ImageItem()
                p.addItem(img)
                col.append([p, img, []])
            self.maps.append(col)
        self.bars = []
        for k in range(COLUMNS):
            cb = pg.ColorBarItem(values=(0, 1), orientation='horizontal', interactive=False, width=10)
            cb.setImageItem([self.maps[k][a][1] for a in range(3)])
            cb.layout.setContentsMargins(MAP_AXIS_PX, 0, 0, 0)  # under the map, not under its axis
            self.glw.addItem(cb, row=3, col=k)
            self.bars.append(cb)
        v.addWidget(self.glw, 1)
        lay.addWidget(c, 1)
        for col in self.maps:
            for p, *_ in col:
                p.vb.sigResized.connect(self._place_heads)

        for k, h in enumerate(self.heads):
            h.signal.setCurrentIndex(SIG.index(('gyroPrefilt', 'gyroADC', 'axisDpf', 'axisD')[k]))
            h.scale.setValue(SCALE[False])
            h.signal.currentIndexChanged.connect(self._recompute)
            h.log.currentIndexChanged.connect(self._recompute)
            h.sub.toggled.connect(self._draw)
            h.scale.valueChanged.connect(self._draw)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        for w in (self.smooth,):
            w.currentIndexChanged.connect(self._recompute)
        self.psd.toggled.connect(self._psd_toggled)
        for w in (self.cmap, self.motor_mode):
            w.currentIndexChanged.connect(self._draw)
        for w in (self.f_lo, self.f_hi):
            w.valueChanged.connect(self._draw)
        for w in (self.show_notches, self.show_est):
            w.toggled.connect(self._draw)

    def enlarge(self, pi):
        k, a = next((k, a) for k in range(COLUMNS) for a in range(3) if self.maps[k][a][0] is pi)
        rest = [self.maps[j][b][0] for j in range(COLUMNS) for b in range(3) if (j, b) != (k, a)]
        rest += [w for j in range(COLUMNS) if j != k for w in (self.bars[j], self.heads[j])]
        return Part([self.card], hide=rest, labels={
            (pi, 'bottom'): 'throttle %', (pi, 'left'): f'<span style="color:{theme.AXIS[a]}">{AXES[a]}</span> Hz'})

    def _place_heads(self, *_):
        """Each head over its map's plot area, wherever the layout put the map."""
        win = self.window()
        for h, col in zip(self.heads, self.maps):
            p = next((p for p, *_ in col if p.isVisible()), None)
            if p is None:  # another column's map is shown large
                continue
            r = p.vb.sceneBoundingRect()
            x0, x1 = (self.head_row.mapFrom(win, self.glw.viewport().mapTo(win, self.glw.mapFromScene(p))).x()
                      for p in (r.topLeft(), r.topRight()))
            h.setGeometry(x0, 0, max(x1 - x0, 1), self.head_row.height())

    # --- the flights the columns can take -------------------------------------------------------------------------
    def _logs(self):
        return self.compare_flights() if self.flight is not None else []

    def _refresh_logs(self):
        logs = self._logs()
        for h in self.heads:
            k = h.log.currentIndex()
            h.log.blockSignals(True)
            h.log.clear()
            h.log.addItems([f'{LETTERS[i]}  {lg[1]}' if i < len(LETTERS) else lg[1] for i, lg in enumerate(logs)])
            h.log.setCurrentIndex(min(max(k, 0), len(logs) - 1))
            h.log.blockSignals(False)

    def set_flight(self, L, trim):
        self._new_flight = self._new_flight or L is not self.flight
        self.flight, self.trim = L, trim
        self._refresh_logs()
        self._run()

    def set_compare(self, flights, run=True):
        self.compare = list(flights)
        if self.flight is not None:
            self._refresh_logs()
        AnalysisTab.set_compare(self, flights, run)

    def _apply_preset(self, i):
        if i <= 0:
            return
        n = max(len(self._logs()), 1)
        for h, (sig, log) in zip(self.heads, PRESETS[i - 1][1]):
            for w, v in ((h.signal, SIG.index(sig)), (h.log, min(log, n - 1))):
                w.blockSignals(True)
                w.setCurrentIndex(v)
                w.blockSignals(False)
        self._recompute()

    def _psd_toggled(self, on):
        for h in self.heads:
            h.scale.blockSignals(True)
            h.scale.setValue(SCALE[on])
            h.scale.blockSignals(False)
        self._recompute()

    def _recompute(self, *_):
        if self.flight is not None:
            self._run()

    # --- computing ---------------------------------------------------------------------------------------------
    def job_args(self):
        logs = self._logs()
        cols = [(SIG[h.signal.currentIndex()], max(h.log.currentIndex(), 0)) for h in self.heads]
        return dict(logs=logs, cols=cols, smoothing=self.smooth.currentIndex() + 1, psd=self.psd.isChecked())

    def compute(self, L, trim, logs, cols, smoothing, psd):
        over, cut = {}, {}  # per flight: its overlays, and its throttle cut into segments, for all of its columns
        out = []
        for sig, li in cols:
            li = min(li, len(logs) - 1)
            colour, label, F, _ = logs[li]
            # the whole flight, not the piece cut out in the Log tab (unlike Octave): a piece flown
            # at a steady throttle mapped to a strip
            tr = (F.tta[0] / 1e6 - 1, F.tta[-1] / 1e6 + 1)
            fmax = F.lograte * 500
            if li not in over:
                over[li] = _overlays(F, tr, fmax)
            tpa_rate = str2double(dict(F.setup_info).get('tpa_rate', ''))
            debug = header.mode_name(F.debug_idx, F.debug_mode) or f'{F.debug_mode:g}'
            out.append(dict(signal=sig, log=li, label=label, colour=colour, fmax=fmax, overlays=over[li], debug=debug,
                            axes=spectrum.throttle_map(F, tr, sig, smoothing, psd, cut.setdefault(li, {})),
                            tpa_rate=0 if tpa_rate != tpa_rate else tpa_rate))
        return dict(cols=out, psd=psd)

    def show_result(self, res):
        # a computation that raised: why, on the maps (dropped, the axes stayed empty or kept the last flight's maps)
        self.err = res if isinstance(res, Exception) else None
        self.res = None if self.err else res
        self._draw()

    # --- drawing -----------------------------------------------------------------------------------------------
    def _draw(self, *_):
        res = self.res
        cmap = pg.colormap.get(theme.HEAT_MAPS[self.cmap.currentIndex()][1])
        for k in range(COLUMNS):
            for p, img, items in self.maps[k]:
                img.clear()
                for it in items:
                    p.removeItem(it)
                items.clear()
            self.bars[k].setColorMap(cmap)
        if res is None:
            err = getattr(self, 'err', None)
            if err is not None:
                why = failed_text(err)
                for k in range(COLUMNS):
                    p, _, items = self.maps[k][1]
                    p.setXRange(0.5, 100.5, padding=0)
                    p.setYRange(0, 1, padding=0)
                    items.append(self._text(p, why, 50.5, 0.5, theme.TEXT_DIM, anchor=(0.5, 0.5)))
            return
        # what no column's log can draw is greyed, the reason on a hover (Qt shows a disabled widget's tooltip)
        has_m = any(c['overlays']['motors'] is not None for c in res['cols'])
        has_n = any(c['overlays']['notches'] is not None for c in res['cols'])
        self.motor_mode.setEnabled(has_m)
        self.motor_mode.setToolTip('' if has_m else MOTORS_WHY)
        self.show_notches.setEnabled(has_n)
        debugs = ', '.join(dict.fromkeys(c['debug'] for c in res['cols']))
        off = any(c['overlays'].get('notches_off') for c in res['cols'])
        self.show_notches.setToolTip(NOTCHES_ON if has_n else NOTCHES_OFF if off else NOTCHES_WHY.format(debugs))
        psd = res['psd']
        n_harm = MOTOR_HARMONICS[self.motor_mode.currentIndex()]
        f_lo, f_hi = self.f_lo.value(), self.f_hi.value()
        # the whole throttle range, as Octave, whatever was flown: every log and piece of one on the same axis (not
        # the band flown, which a steady throttle stretched into stripes); row i spans i+0.5 to i+1.5
        x_lo, x_top = 0.5, 100.5
        for k, col in enumerate(res['cols']):
            head = self.heads[k]
            lv = (BASE[psd], max(head.scale.value(), BASE[psd] + 0.1))
            self.bars[k].setLevels(lv)
            for a in range(3):
                p, img, items = self.maps[k][a]
                ax = col['axes'][a]
                top = 100 if head.sub.isChecked() else col['fmax']
                p.setXRange(x_lo, x_top, padding=0)
                p.setYRange(0, top, padding=0)
                if ax is None:
                    name = dict(spectrum.THR_SIGNALS)[col['signal']]
                    why = f'no {name} on yaw' if col['signal'].startswith('axisD') and a == 2 else f'no {name} here'
                    items.append(self._text(p, why, (x_lo + x_top) / 2, top / 2, theme.TEXT_DIM, anchor=(0.5, 0.5)))
                    continue
                f, m = ax['f'], ax['map']
                df = f[1] - f[0] if len(f) > 1 else 3.33
                # every throttle row drawn, as Octave: the ones never reached are its zeros, the map always 0-100 %
                img.setColorMap(cmap)
                img.setImage(m, autoLevels=False, levels=lv)
                img.setRect(QRectF(0.5, f[0] - df / 2, 100, df * len(f)))
                self._lines(p, items, col, a, n_harm, top)
                if head.sub.isChecked():
                    for fl in (f_lo, f_hi):
                        items.append(p.addLine(y=fl, pen=pg.mkPen(theme.BAND, width=1.5, style=Qt.DashLine)))
                    mean, peak = spectrum.band_stats(ax['map'], f_lo, f_hi, ax['flown'])
                    items.append(self._text(p, f'mean={mean:.3g}\npeak={peak:.3g}', x_top, top, anchor=(1, 0)))
                if a < 2 and col['signal'] in TPA_SIGNALS:
                    flag, onset, ratio = spectrum.tpa_detect(ax['raw'], f, psd, ax['flown'])
                    if flag:
                        txt = (f'TPA: +{ratio:.0f} dB >{onset}% thr' if not col['tpa_rate']
                               else f'TPA active, +{ratio:.0f} dB')
                        items.append(self._text(p, txt, x_lo, top * 0.88, theme.BAND))

    @staticmethod
    def _text(p, s, x, y, colour=theme.TEXT, anchor=(0, 0)):
        t = pg.TextItem(s, color=colour, anchor=anchor)
        t.setPos(x, y)
        p.addItem(t)
        return t

    def _lines(self, p, items, col, a, n_harm, top):
        bins = np.arange(1, 101)
        ov = col['overlays']
        # the colours of the map's own colour map; harmonics 1-3 solid, dashed, dotted
        c = theme.overlay(theme.HEAT_MAPS[self.cmap.currentIndex()][1])
        styles = (Qt.SolidLine, Qt.DashLine, Qt.DotLine)
        if ov['motors'] is not None and n_harm:
            M = ov['motors']
            for m in range(M.shape[1]):
                for h in range(min(n_harm, M.shape[2])):
                    items.append(map_line(p, bins, M[:, m, h], c['motors'][m % 4], 1.6, styles[h]))
        if ov['notches'] is not None and self.show_notches.isChecked():
            N = ov['notches'][a]
            for j in range(N.shape[1]):
                items.append(map_line(p, bins, N[:, j, 0], c['notches'], 2.2))
        if self.show_est.isChecked():
            ax = col['axes'][a]
            _, harm = spectrum.estimate_rpm(ax['f'], ax['raw'], 3)
            harm = spectrum.smooth_estimate(harm, 7)
            for h in range(min(max(n_harm, 1), harm.shape[1])):
                items.append(map_line(p, bins, harm[:, h], c['est'], 2.4, styles[h]))
