"""The Log tab (the Octave app's log viewer): per axis the signals ticked in the panel on the right (gyro, gyro
before filters, setpoint, P, I, D before filters, D, F, PID sum, PID error, the debug channel), and below them the
motors, the throttle and the motors' RPM in Hz on a second axis; which axes, the Y range, the line smoothing and
width; a time cursor that reads the sticks (drawn as a radio's two), motors and gyro; the trim window (the part of
the flight every analysis uses) as a draggable band; the Period tool."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from ..core import spectrum
from ..core.smooth import smooth_lowess
from ..core.step import default_trim
from . import readout, theme
from .enlarge import Part
from .flight_tabs import card, keep_one_on, rate_text, set_up_view

AXES = ('Roll', 'Pitch', 'Yaw')
ZWSP = chr(0x200B)  # zero-width space: where a wrapping label may break a word
# the viewer's per-axis signals: key (column prefix), label, colour (None: the axis' own), dashed, on at start. No
# Debug, unlike Octave: it drew the raw debug channels on the axes' deg/s plots whatever the
# debug mode put in them (a chirp's phase x 5000 on roll); their uses are drawn elsewhere (Gyro prefilt, the
# Spectrogram's notches, RPM, the Chirp tab)
SIGNALS = (('gyroADC', 'Gyro', None, False, True), ('gyroPrefilt', 'Gyro prefilt', None, True, False),
           ('setpoint', 'Setpoint', None, True, True), ('axisP', 'P-term', theme.SIG_P, False, False),
           ('axisI', 'I-term', theme.SIG_I, False, False), ('axisDpf', 'D-term prefilt', theme.SIG_DPF, True, False),
           ('axisD', 'D-term', theme.SIG_D, False, False), ('axisF', 'F-term', theme.SIG_F, False, False),
           ('pidsum', 'PID sum', theme.SIG_SUM, False, False), ('piderr', 'PID error', theme.SIG_ERR, False, False),
           ('testSignal', 'Test signal', theme.SIG_TEST, True, False))  # once the Test signal tab applied it
SMOOTH = (('off', 1), ('low', 10), ('medium', 20), ('med-high', 40), ('high', 80))  # PSsmoothLV's loess spans
LEFT_AXIS_PX, RIGHT_AXIS_PX = 56, 52
NO_FLIGHT = 'Open a log to start'
WIDTHS = ('1', '2', '3', '4', '5')  # the window's line width; drawn at half (3, its default, is 1.5 px)


class StickBox(QWidget):
    """One stick's square, as on the radio: a dot where the stick is, x and y from -1 to 1."""

    def __init__(self, label):
        super().__init__()
        self.label, self.pos = label, None
        self.setFixedSize(80, 80)

    def set_pos(self, x, y):
        self.pos = (float(np.clip(x, -1, 1)), float(np.clip(y, -1, 1)))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor(theme.PLOT_BG))
        p.drawRoundedRect(r, 6, 6)
        c = r.center()
        p.setPen(QPen(QColor(theme.BORDER), 1, Qt.DotLine))
        p.drawLine(r.left() + 4, c.y(), r.right() - 4, c.y())
        p.drawLine(c.x(), r.top() + 4, c.x(), r.bottom() - 4)
        p.setPen(QColor(theme.TEXT_DIM))
        p.drawText(r.adjusted(6, 3, 0, 0), Qt.AlignLeft | Qt.AlignTop, self.label)
        if self.pos is not None:
            half = r.width() / 2 - 7
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(QPointF(c.x() + self.pos[0] * half, c.y() - self.pos[1] * half), 5, 5)
        p.end()


class LogTab(QWidget):
    trimChanged = Signal(float, float)

    def __init__(self):
        super().__init__()
        pg.setConfigOptions(antialias=True, background=theme.PLOT_BG, foreground=theme.TEXT_DIM)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        lay = QVBoxLayout()
        top = QHBoxLayout()
        self.title = theme.words(QLabel(NO_FLIGHT, objectName='title'))
        self.title.setWordWrap(True)  # a long log name on a large font wraps instead of widening the window
        top.addWidget(self.title, 1)
        top.addWidget(QLabel('Analyse from', objectName='dim'))
        self.t0 = QDoubleSpinBox(decimals=1, singleStep=0.5, suffix=' s')
        self.t1 = QDoubleSpinBox(decimals=1, singleStep=0.5, suffix=' s')
        for w in (self.t0, self.t1):
            w.setProperty('no_save', True)  # the flight's own range
            w.setRange(0, 1e5)
            w.editingFinished.connect(self._spin_changed)
        top.addWidget(self.t0)
        top.addWidget(QLabel('to', objectName='dim'))
        top.addWidget(self.t1)
        top.addSpacing(12)
        # an oscillation's period: two clicks on a trace (the time axis is in seconds)
        self.period_btn = QPushButton('Period')
        self.clear_btn = QPushButton('Clear marks')
        top.addWidget(self.period_btn)
        top.addWidget(self.clear_btn)
        lay.addLayout(top)
        self.readout = QLabel('', objectName='dim')
        self.readout.setWordWrap(True)
        lay.addWidget(self.readout)

        self.glw = pg.GraphicsLayoutWidget()
        lay.addWidget(self.glw, 1)
        self.chirps = (None, [])  # the advisor's chirp sweeps (show_chirps): the flight they are of, its spans
        self.chirp_items = []
        self.plots = []
        for i, name in enumerate(AXES + ('Motors',)):
            p = pg.PlotItem()
            p.showGrid(x=True, y=True, alpha=theme.GRID_ALPHA)
            p.setLabel('left', name + (' (deg/s)' if i < 3 else ' (%)'))
            # one width for both side axes on every plot (the motor plot's right one carries the RPM), so the
            # time axes line up
            p.showAxis('right')
            p.getAxis('left').setWidth(LEFT_AXIS_PX)
            p.getAxis('right').setWidth(RIGHT_AXIS_PX)
            if i < 3:
                p.getAxis('right').setStyle(showValues=False)
                p.getAxis('right').setPen(pg.mkPen(None))
            if self.plots:
                p.setXLink(self.plots[0])
            # the time is every plot's: zoomed in over one, the roll plot (the one the others follow) went no
            # further out than that zoom. The Y is the box's range: the plot under the mouse zoomed it, the others not
            set_up_view(p, wide=(True, False))
            p.setMouseEnabled(x=True, y=False)
            # in the layout for good: taken out and put back (to hide an axis), every plot collapsed into a corner
            self.glw.addItem(p, row=i, col=0)
            self.plots.append(p)
        # the motors' RPM in Hz: a second view on the motor plot's right axis
        mp = self.plots[3]
        self.rpm_vb = pg.ViewBox()
        mp.showAxis('right')
        mp.scene().addItem(self.rpm_vb)
        mp.getAxis('right').linkToView(self.rpm_vb)
        mp.getAxis('right').setLabel('RPM (Hz)')
        self.rpm_vb.setXLink(mp)
        set_up_view(self.rpm_vb)
        self.rpm_vb.setMouseEnabled(x=True, y=False)
        mp.vb.sigResized.connect(lambda *_: self.rpm_vb.setGeometry(mp.vb.sceneBoundingRect()))
        self._layout_plots()
        lay_w = QWidget()
        lay_w.setLayout(lay)
        lay.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(lay_w, 1)
        outer.addWidget(self._panel())

        self.period = readout.PeriodTool(self.plots, ms_per_unit=1000.0)
        self.period_btn.clicked.connect(self.period.start)
        self.clear_btn.clicked.connect(self.period.clear)
        self.cursor_lines = []
        self.region = []
        self.flight, self.hz = None, None
        self.smoothed, self.drawn = {}, set()  # the smoothed lines on show, by (column, span): _series
        self.sent = None  # the range last told to the tabs

    # --- the panel ---------------------------------------------------------------------------------------------
    def _panel(self):
        c, v = card('Show')
        g = QGridLayout()
        g.setVerticalSpacing(2)
        self.checks = {}
        r = 0
        for key, label, colour, dashed, on in SIGNALS:
            cb = QCheckBox(label)
            cb.setChecked(on)
            sw = QLabel(f'<span style="color:{colour or theme.TEXT_DIM}">'
                        f'{theme.SWATCH["dash" if dashed else "solid"]}</span>')
            g.addWidget(cb, r, 0)
            g.addWidget(sw, r, 1)
            self.checks[key] = cb
            r += 1
        self.all = QCheckBox('All')
        g.addWidget(self.all, r, 0)
        r += 1
        v.addLayout(g)
        v.addSpacing(6)
        # a box per motor in its colour, as Octave's Motor 1-4 (an octocopter's 5-8 go with 1-4, dashed)
        mgrid = QGridLayout()  # two by two: in a row the fourth ran out of the panel on a large font
        mgrid.setVerticalSpacing(2)
        self.motor_on = []
        for m in range(4):
            cb = QCheckBox(f'M{m + 1}')
            cb.setChecked(True)
            cb.setStyleSheet(f'color: {theme.MOTORS[m]}; font-weight: 600;')
            mgrid.addWidget(cb, m // 2, m % 2)
            self.motor_on.append(cb)
        v.addLayout(mgrid)
        g2 = QGridLayout()
        g2.setVerticalSpacing(2)
        self.checks['throttle'] = QCheckBox('Throttle')
        self.rpm = QCheckBox('RPM (Hz)')
        for i, (cb, on) in enumerate(((self.checks['throttle'], True), (self.rpm, False))):
            cb.setChecked(on)
            g2.addWidget(cb, i, 0)
        v.addLayout(g2)
        v.addSpacing(6)
        row = QHBoxLayout()
        self.axes_on = [QCheckBox(n[0]) for n in AXES]
        for cb in self.axes_on:
            cb.setChecked(True)
            row.addWidget(cb)
        keep_one_on(self.axes_on)
        v.addLayout(row)
        form = QGridLayout()
        self.ymax = QSpinBox()
        self.ymax.setRange(10, 5000)
        self.ymax.setSingleStep(50)
        self.ymax.setValue(500)  # the viewer's y scale
        self.ymax.setPrefix('± ')
        self.smooth = QComboBox()
        self.smooth.addItems([s[0] for s in SMOOTH])
        self.width = QComboBox()
        self.width.addItems(WIDTHS)
        self.width.setCurrentIndex(2)
        for i, (label, w) in enumerate((('Y', self.ymax), ('smoothing', self.smooth), ('line width', self.width))):
            form.addWidget(QLabel(label, objectName='dim'), i, 0)
            form.addWidget(w, i, 1)
        v.addLayout(form)
        self.cursor = QCheckBox('time cursor')
        v.addWidget(self.cursor)
        # the sticks at the cursor, as on a mode 2 radio: throttle and yaw left, roll and pitch right
        self.sticks = QWidget()
        sl = QHBoxLayout(self.sticks)
        sl.setContentsMargins(0, 4, 0, 0)
        sl.setSpacing(8)
        self.stick_ty, self.stick_rp = StickBox('T/Y'), StickBox('R/P')
        sl.addWidget(self.stick_ty)
        sl.addWidget(self.stick_rp)
        sl.addStretch(1)
        self.sticks.setVisible(False)
        v.addWidget(self.sticks)
        v.addStretch(1)
        c.setFixedWidth(200)
        for cb in list(self.checks.values()) + self.motor_on + [self.rpm]:
            cb.toggled.connect(self._draw)
        self.all.toggled.connect(self._all)
        for cb in self.axes_on:
            cb.toggled.connect(self._layout_plots)
        self.ymax.valueChanged.connect(self._y_range)
        self.smooth.currentIndexChanged.connect(self._draw)
        self.width.currentIndexChanged.connect(self._draw)
        self.cursor.toggled.connect(self._cursor_toggled)
        return c

    def _all(self, on):
        for key, *_ in SIGNALS:
            self.checks[key].blockSignals(True)
            self.checks[key].setChecked(on)
            self.checks[key].blockSignals(False)
        self._draw()

    def _layout_plots(self, *_):
        """The axes ticked and the motors; a hidden plot gives its height to the others. The time axis is the
        motors', at the bottom."""
        shown = [i for i in range(3) if not hasattr(self, 'axes_on') or self.axes_on[i].isChecked()] + [3]
        for i, p in enumerate(self.plots):
            p.setVisible(i in shown)
            p.getAxis('bottom').setStyle(showValues=i == 3)
            p.setLabel('bottom', 'time (s)' if i == 3 else None)

    def enlarge(self, pi):
        rest = [p for p in self.plots if p is not pi]
        if pi is not self.plots[3]:
            rest.append(self.rpm_vb)  # over the motor plot, not in the layout
        return Part([self.glw], hide=rest, labels={(pi, 'bottom'): 'time (s)'})

    # --- drawing -----------------------------------------------------------------------------------------------
    def set_flight(self, L, trim=None):
        """trim: the window last chosen for this flight (default: PSanalyze's default trim)."""
        self.flight = L
        self.smoothed = {}
        for p in self.plots:
            p.clear()
        self.region = []
        self.cursor_lines = []
        # the wrapping title may break a name of no spaces after each _ and . (one of 616 px made the window 1632 px
        # wide)
        name = L.name.replace('_', '_' + ZWSP).replace('.', '.' + ZWSP)
        self.title.setText(f'{name}   ·   {L.fw_type} {L.fw_major}.{L.fw_minor}   ·   {rate_text(L.lograte)}')
        self._signals_available()
        self.hz = spectrum.motor_hz(L.T, np.ones(len(L.tta), bool), L.setup_info, L.debug_mode, L.debug_idx)
        self.rpm.setEnabled(self.hz is not None)
        t0, t1 = trim or default_trim(L)
        for p in self.plots:
            r = pg.LinearRegionItem(values=(t0, t1), brush=pg.mkBrush(79, 140, 255, 22),
                                    pen=pg.mkPen(theme.ACCENT, width=1))
            r.sigRegionChangeFinished.connect(self._region_changed)
            p.addItem(r)
            self.region.append(r)
        self._set_spins(t0, t1)
        self.sent = self.trim()  # the window gives it to the tabs with the flight
        self.chirp_items = []  # gone with the plots' items
        self._shade_chirps()
        self._draw()
        t = L.tta / 1e6
        self.plots[0].setXRange(t[0], t[-1], padding=0.01)
        if self.cursor.isChecked():
            self._cursor_toggled(True)

    def clear(self):
        """No flight left: the last one's lines and name go. They stayed under the note that takes the tabs' place,
        and its columns with them."""
        self.flight, self.hz, self.chirps = None, None, (None, [])
        self.smoothed = {}
        for p in self.plots:
            p.clear()
        self.rpm_vb.clear()
        self.region, self.cursor_lines, self.chirp_items = [], [], []
        self.title.setText(NO_FLIGHT)
        self.readout.setText('')

    def show_chirps(self, L, spans):
        """The Betaflight chirp sweeps the filter advisor left out of its hover, [[axis, from_s, to_s], ...] of
        flight L (None or [] for none), shaded grey on their axis' plot while L is shown."""
        self.chirps = (L, list(spans or ()))
        self._shade_chirps()

    def _shade_chirps(self):
        for p, item in self.chirp_items:
            p.removeItem(item)
        self.chirp_items = []
        L, spans = self.chirps
        if L is None or L is not self.flight:
            return
        names = [a.lower() for a in AXES]
        for axis, t0, t1 in spans:
            if axis in names:
                p = self.plots[names.index(axis)]
                r = pg.LinearRegionItem(values=(t0, t1), movable=False, brush=pg.mkBrush(139, 147, 161, 28),
                                        pen=pg.mkPen(None))
                r.setZValue(-20)  # under the traces and the trim window
                p.addItem(r, ignoreBounds=True)
                self.chirp_items.append((p, r))

    def _signals_available(self):
        for key in ('gyroPrefilt', 'testSignal'):
            self.checks[key].setEnabled(f'{key}_0_' in self.flight.T)

    def refresh_signals(self):
        """After a new signal joined the log (the Test signal tab's): offer it and draw again."""
        if self.flight is not None:
            self.smoothed = {}  # the signal may be another under the same name (the test signal applied again)
            self._signals_available()
            self._draw()

    def _series(self, col):
        """A column as it is drawn: smoothed as the box says. The smoothed lines on show are kept for the next
        drawing (a box ticked, the line width): each took 8 to 23 ms of a 4 min flight again, on this thread."""
        y = np.asarray(self.flight.T[col], float)
        span = SMOOTH[self.smooth.currentIndex()][1]
        if span <= 1:
            return y
        key = (col, span)
        if key not in self.smoothed:
            self.smoothed[key] = smooth_lowess(y, span, 2)
        self.drawn.add(key)
        return self.smoothed[key]

    def _draw(self, *_):
        L = self.flight
        if L is None:
            return
        for p in self.plots:
            for item in p.listDataItems():
                p.removeItem(item)
            if hasattr(p, 'readout'):
                p.readout.clear()  # its dot is one of the lines taken off: the label goes with it
        self.rpm_vb.clear()
        self.drawn = set()
        t = L.tta / 1e6
        w = (self.width.currentIndex() + 1) / 2
        for a in range(3):
            for key, label, colour, dashed, _ in SIGNALS:
                col = f'{key}_{a}_'
                if not self.checks[key].isChecked() or col not in L.T or key.startswith('axisD') and a == 2:
                    continue  # the viewer draws no D-term on yaw
                c = pg.mkColor(colour or theme.AXIS[a])
                if key in ('setpoint', 'gyroPrefilt'):
                    c.setAlphaF(theme.SETPOINT_ALPHA)
                pen = pg.mkPen(c, width=w, style=Qt.DashLine if dashed else Qt.SolidLine)
                self.plots[a].plot(t, self._series(col), pen=pen, name=key, antialias=not dashed)
        mp = self.plots[3]
        for m in range(8):
            col = f'motor_{m}_'
            if col in L.T and self.motor_on[m % 4].isChecked():
                mp.plot(t, self._series(col), name=col, antialias=m < 4, pen=pg.mkPen(
                    theme.MOTORS[m % 4], width=w, style=Qt.DashLine if m >= 4 else Qt.SolidLine))
        if self.checks['throttle'].isChecked():
            mp.plot(t, np.asarray(L.T['setpoint_3_'], float) / 10, pen=pg.mkPen(theme.THROTTLE, width=w * 1.2),
                    name='throttle')
        if self.rpm.isChecked() and self.hz is not None:
            for m in range(self.hz.shape[1]):
                self.rpm_vb.addItem(pg.PlotDataItem(t, self.hz[:, m], pen=pg.mkPen(
                    theme.MOTORS[m % 4], width=1, style=Qt.DotLine)))
            self.rpm_vb.enableAutoRange(axis='y')
        self.smoothed = {k: v for k, v in self.smoothed.items() if k in self.drawn}  # the lines on show alone
        self._y_range()

    def _y_range(self, *_):
        y = self.ymax.value()
        for p in self.plots[:3]:
            p.setYRange(-y, y, padding=0)

    # --- the time cursor ---------------------------------------------------------------------------------------
    def _cursor_toggled(self, on):
        for p, line in zip(self.plots, self.cursor_lines):
            p.removeItem(line)
        self.cursor_lines = []
        self.readout.setText('')
        self.sticks.setVisible(bool(on))
        if not on or self.flight is None:
            return
        t = self.flight.tta / 1e6
        x0 = float(np.mean(self.trim()))
        for p in self.plots:
            line = pg.InfiniteLine(pos=x0, angle=90, movable=True, pen=pg.mkPen(theme.TEXT, width=1))
            line.sigPositionChanged.connect(self._cursor_moved)
            p.addItem(line, ignoreBounds=True)
            self.cursor_lines.append(line)
        self.set_cursor(min(max(x0, t[0]), t[-1]))

    def _cursor_moved(self, line):
        self.set_cursor(line.value())

    def set_cursor(self, x):
        """The cursor at time x (s): every plot's line there, and what the log reads there."""
        L = self.flight
        if L is None or not self.cursor_lines:
            return
        for line in self.cursor_lines:
            if abs(line.value() - x) > 1e-9:
                line.blockSignals(True)
                line.setValue(x)
                line.blockSignals(False)
        # on the time as logged: dividing the whole column by a million at every move of the cursor cost 150
        # times the search
        k = int(np.clip(np.searchsorted(L.tta, x * 1e6), 0, len(L.tta) - 1))
        T = L.T
        stick = 'rcCommand' if 'rcCommand_0_' in T else 'setpoint'
        sticks = '/'.join(f'{T[f"{stick}_{a}_"][k]:.0f}' for a in range(3))
        gyro = '/'.join(f'{T[f"gyroADC_{a}_"][k]:.0f}' for a in range(3))
        motors = '/'.join(f'{T[f"motor_{m}_"][k]:.0f}' for m in range(8) if f'motor_{m}_' in T)
        self.readout.setText(f't {L.tta[k] / 1e6:.2f} s  ·  {"sticks" if stick == "rcCommand" else "setpoint"} '
                             f'R/P/Y {sticks}  ·  throttle {T["setpoint_3_"][k] / 10:.0f} %  ·  gyro R/P/Y {gyro} '
                             f'deg/s' + (f'  ·  motors {motors} %' if motors else ''))
        # the stick boxes, as PSslider1Actions: rcCommand's -500..500, its yaw against the stick, throttle 1000..2000
        # (Rotorflight's collective -500..500); setpoint's deg/s on the same scale when there is no rcCommand
        if 'rcCommand_3_' in T:
            thr = (T['rcCommand_3_'][k] + (500 if L.fw_type.lower() == 'rotorflight' else -1000)) / 10
        else:
            thr = T['setpoint_3_'][k] / 10
        self.stick_rp.set_pos(T[f'{stick}_0_'][k] / 500, T[f'{stick}_1_'][k] / 500)
        self.stick_ty.set_pos(-T[f'{stick}_2_'][k] / 500, thr / 50 - 1)

    # --- the trim window ---------------------------------------------------------------------------------------
    def trim(self):
        return float(self.t0.value()), float(self.t1.value())

    def _set_spins(self, t0, t1):
        self.t0.blockSignals(True)
        self.t1.blockSignals(True)
        self.t0.setValue(t0)
        self.t1.setValue(t1)
        self.t0.blockSignals(False)
        self.t1.blockSignals(False)

    def _region_changed(self, r):
        t0, t1 = r.getRegion()
        for other in self.region:
            if other is not r:
                other.blockSignals(True)
                other.setRegion((t0, t1))
                other.blockSignals(False)
        self._set_spins(round(t0, 1), round(t1, 1))
        self._tell()

    def _spin_changed(self):
        t0, t1 = self.trim()
        for r in self.region:
            r.blockSignals(True)
            r.setRegion((t0, t1))
            r.blockSignals(False)
        self._tell()

    def _tell(self):
        """The range to the tabs, when it is another: a box left as it was says "editing finished" too, and every
        tab computed again for the same range."""
        t = self.trim()
        if t != self.sent:
            self.sent = t
            self.trimChanged.emit(*t)
