"""The PID error, Stats and Motors tabs."""
import textwrap

import numpy as np
import pyqtgraph as pg
import shiboken6
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout,
                               QWidget)

from ..core import motor_noise, piderr, stats
from ..core.smooth import smooth_lowess
from . import theme
from .enlarge import Part
from .worker import NO_SAMPLE, AnalysisTab, NothingInRange, empty_range

AXES = ('Roll', 'Pitch', 'Yaw')
# the motor lines' controls greyed for a log without the motors' RPM say why on a hover
MOTORS_WHY = "needs the motors' RPM in the log: bidirectional DShot (eRPM) or debug_mode RPM_FILTER"
NOTCHES_ON = 'the dynamic notch centres (debug_mode FFT_FREQ, or INAV 6+ gyro peaks)'
NOTCHES_WHY = "needs the dynamic notch centres in the log: debug_mode FFT_FREQ, or INAV 6+'s gyro peaks (this log: {})"
NOTCHES_OFF = ('FFT_FREQ in the log, but every centre 0: the dynamic notch did not run (Betaflight 2026.6.0-6.2 '
               'switch it off on a 2 kHz PID loop)')
# what an empty step response or PID error says of a log without a setpoint (KISS logs no rates)
NO_SETPOINT = 'no setpoint: the log has no rates'


def _segments_when_solid(curve, pen):
    """Every solid line stroked as short segments, antialiased or not: Qt strokes one antialiased path over 1 px wide
    about 8x slower (0.8 s a paint for a whole log in the Log tab, 4 s for the Motors tab's eight curves, the window
    frozen meanwhile), and pyqtgraph segments only lines drawn without antialiasing. A dash pattern restarts on every
    segment, so a dashed or dotted line keeps its path."""
    mode = curve.opts['segmentedLineMode']
    if mode != 'auto':
        return mode == 'on'
    return pen.style() == Qt.SolidLine and pen.isSolid()


pg.PlotCurveItem._shouldUseDrawLineSegments = _segments_when_solid


def card(title, colour=None, right=None):
    c = QFrame(objectName='card')
    v = QVBoxLayout(c)
    v.setContentsMargins(14, 12, 14, 12)
    h = QHBoxLayout()
    t = QLabel(title, objectName='title')
    t.setWordWrap(True)  # a long title on a wide font wraps; unwrapped, three cards in a row outgrew the screen
    if colour:
        t.setStyleSheet(f'color: {colour};')
    h.addWidget(t, 1)
    if right is not None:
        h.addWidget(right)
    v.addLayout(h)
    return c, v


def plot(xlabel=None, ylabel=None):
    p = pg.PlotWidget()
    p.showGrid(x=True, y=True, alpha=theme.GRID_ALPHA)
    for side in ('left', 'bottom'):
        p.getAxis(side).enableAutoSIPrefix(False)  # values as they are, not "(x0.001)" next to the unit
    if xlabel:
        p.setLabel('bottom', xlabel)
    if ylabel:
        p.setLabel('left', ylabel)
    set_up_view(p.getPlotItem())
    return p


def failed_text(err):
    """What a tab says when its computation raised, wrapped to a plot's width; a range of no sample said as it is."""
    return textwrap.fill(str(err) if isinstance(err, NothingInRange) else
                         f'could not compute: {type(err).__name__}: {err}', 40)


def say_failed(plots, err):
    """A computation that raised: every plot emptied (the last flight's curves were left standing, or the axes empty
    with no word) and why on the first."""
    for p in plots:
        p.clear()
    if plots:
        x, y = (sum(r) / 2 for r in plots[0].getPlotItem().vb.viewRange())
        t = pg.TextItem(failed_text(err), color=theme.TEXT_DIM, anchor=(0.5, 0.5))
        t.setPos(x, y)
        plots[0].addItem(t, ignoreBounds=True)


def _sel(L, trim):
    t0, t1 = trim
    return (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)


def _dot(colour):
    return f'<span style="color:{colour}">&#9679;</span>'


def map_line(p, x, y, colour, width, style=Qt.SolidLine):
    """A line over a heat map, broken where it has no value; its colour (theme.overlay) stays apart from every colour
    of the map, so it needs no outline."""
    return p.plot(x, y, pen=pg.mkPen(colour, width=width, style=style), connect='finite')


def dot_icon(colour, size=10):
    """A filled circle in a colour, as an icon: a flight's in the side bar, a preset's on its copy button."""
    from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(colour))
    p.setPen(Qt.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QIcon(pix)


def rate_text(khz):
    """A log rate as people read it: under 1 kHz in Hz (an INAV log at 31 Hz read "0 kHz"), else kHz."""
    if not np.isfinite(khz):
        return '- kHz'
    return f'{khz * 1000:.0f} Hz' if khz < 1 else f'{khz:.3g} kHz'


def keep_one_on(boxes):
    """Tick boxes of which one stays on (R/P/Y): the last one on is greyed, it cannot be cleared."""
    def lock(*_):
        on = [b for b in boxes if b.isChecked()]
        for b in boxes:
            b.setEnabled(not (len(on) == 1 and b is on[0]))

    for b in boxes:
        b.toggled.connect(lock)
    lock()


def _within(lo, hi, h0, h1):
    w = min(hi - lo, h1 - h0)
    lo = min(max(lo, h0), h1 - w)
    return lo, lo + w


THIN_FOR_S = 0.25  # after the last move of the mouse, the lines are drawn at their own width again


def _thin_while_moving(vb):
    """The lines of the view's whole scene (the Log tab's four plots move together) drawn 1 px wide while the mouse
    moves a view: Qt strokes a wider line about 3x slower (132 ms a repaint of the Log tab at 1.5 px, 47 ms at 1 px).
    Their own width comes back THIN_FOR_S after the last move."""
    scene = vb.scene()
    if scene is None:
        return
    st = getattr(scene, '_thin', None)
    if st is None:
        timer = QTimer()
        timer.setSingleShot(True)
        timer.setInterval(int(THIN_FOR_S * 1000))
        st = scene._thin = dict(timer=timer, pens={})

        def back():
            for item, pen in st['pens'].items():
                if shiboken6.isValid(item) and item.scene() is scene:  # not taken off by a redraw meanwhile
                    item.setPen(pen)
            st['pens'].clear()

        timer.timeout.connect(back)
    if not st['pens']:
        for item in scene.items():
            if isinstance(item, pg.PlotDataItem) and item.opts['pen'] is not None:
                pen = pg.mkPen(item.opts['pen'])
                if pen.widthF() > 1:
                    st['pens'][item] = item.opts['pen']
                    pen.setWidthF(1.0)
                    item.setPen(pen)
    st['timer'].start()


def _data_span(vb, ax):
    """The lines' whole span on one axis: from their data, since a plot clipped to its view bounds them by the part
    in view (zoomed in, the Log tab's time went out no further than the trim window)."""
    lo, hi = np.inf, -np.inf
    for item in vb.addedItems:
        if isinstance(item, pg.PlotDataItem) and item.xData is not None:
            d = np.asarray(item.xData if ax == 0 else item.yData, float)
            if item.opts['logMode'][ax]:
                with np.errstate(divide='ignore', invalid='ignore'):
                    d = np.log10(d)
            d = d[np.isfinite(d)]
            if d.size:
                lo, hi = min(lo, d.min()), max(hi, d.max())
    if lo <= hi:
        return lo, hi
    b = vb.childrenBounds()[ax]
    return b if b is not None and np.all(np.isfinite(b)) else None


def set_up_view(view, wide=(False, False)):
    """Every plot's rules (a plot item or a bare view box):
    - a line draws no more points than the pixels can show, each pixel column's highest and lowest kept, and only
      the part in view (the Motors tab's spectra had 118 000 points each on 1300 px: 1.3 s a paint);
    - the mouse zooms in and moves about, but no further than the view drawn: wheeled out or dragged, a plot slid
      off the screen or shrank to a dot. An axis linked to another plot's, or one other plots link to (wide: the
      Log tab's time), may be zoomed in from another plot, so it may go as wide as its data;
    - while the mouse moves it, the lines are drawn thin (_thin_while_moving)."""
    if isinstance(view, pg.PlotItem):
        view.setDownsampling(auto=True, mode='peak')
        view.setClipToView(True)
    vb = getattr(view, 'vb', view)
    # per axis: the range the mouse left, and the one drawn (no further out than it). An axis whose range changed
    # otherwise was drawn anew: its own home only. With one home for both, the Log tab's time moved on another plot
    # (a linked axis) took the roll plot's zoomed-in Y for its home, and it could not be zoomed out again
    left = [None, None]
    home = [None, None]
    fits = [True, True]  # whether the tab left the axis to fit its data, when its home was taken

    def kept(handler):
        def run(ev, axis=None):
            before = [list(r) for r in vb.viewRange()]
            for ax in (0, 1):
                if home[ax] is None or left[ax] is None or not np.allclose(before[ax], left[ax]):
                    home[ax] = list(before[ax])
                    fits[ax] = bool(vb.state['autoRange'][ax])
                    data = _data_span(vb, ax) if vb.linkedView(ax) is not None or wide[ax] else None
                    if data is not None:
                        home[ax] = [min(before[ax][0], data[0]), max(before[ax][1], data[1])]
            _thin_while_moving(vb)
            handler(ev, axis=axis)
            (x0, x1), (y0, y1) = vb.viewRange()
            vb.setRange(xRange=_within(x0, x1, *home[0]), yRange=_within(y0, y1, *home[1]), padding=0)
            left[0], left[1] = (list(r) for r in vb.viewRange())
        return run

    def reset():
        """The view the tab drew, not where the mouse left it: an axis left to fit its data fits what is drawn next,
        one the tab had set takes that range again. Nothing for a view the mouse did not move, or one the tab has
        set since."""
        now = vb.viewRange()
        for ax in (0, 1):
            if left[ax] is None or home[ax] is None or vb.linkedView(ax) is not None:
                continue
            if np.allclose(now[ax], left[ax]):
                if fits[ax]:
                    vb.enableAutoRange(axis=ax)
                else:
                    vb.setRange(**{('xRange', 'yRange')[ax]: home[ax]}, padding=0)
            left[ax] = None

    def keep_zoom():
        """The view as it is, for zoom_back."""
        return [list(r) for r in vb.viewRange()], list(vb.state['autoRange']), list(left), list(home), list(fits)

    def zoom_back(kept_):
        """The view kept, on each axis the mouse has moved since (one the tab has drawn anew stays as drawn)."""
        was, auto, *own = kept_
        now = vb.viewRange()
        for ax in (0, 1):
            if left[ax] is not None and np.allclose(now[ax], left[ax]) and not np.allclose(now[ax], was[ax]):
                vb.setRange(**{('xRange', 'yRange')[ax]: was[ax]}, padding=0)
                if auto[ax]:
                    vb.enableAutoRange(axis=ax)
            left[ax], home[ax], fits[ax] = (x[ax] for x in own)

    # on the view itself: the wheel and drags over its axes come to the same two
    vb.wheelEvent = kept(vb.wheelEvent)
    vb.mouseDragEvent = kept(vb.mouseDragEvent)
    vb.reset_zoom = reset
    vb.keep_zoom, vb.zoom_back = keep_zoom, zoom_back
    return view


def reset_views(widget):
    """Every plot of a tab back in the view the tab draws, before another flight is drawn in it: zoomed in on the
    last flight, the next came out in that view (a corner of it, or nothing where its range lay elsewhere), and the
    wheel went no further out than the last one's range."""
    plots = [pw.getPlotItem() for pw in widget.findChildren(pg.PlotWidget)]
    for glw in widget.findChildren(pg.GraphicsLayoutWidget):
        plots += [it for it in glw.ci.items if isinstance(it, pg.PlotItem)]
    for pi in plots:
        reset = getattr(pi.vb, 'reset_zoom', None)
        if reset is not None:
            reset()


class PidErrorTab(QWidget, AnalysisTab):
    """The PID Error window: per axis the error's distribution (samples where every axis' setpoint and error stay
    under the stick limit, which leaves snap moves out) and the mean |error| by stick deflection; the flights ticked
    in the side bar drawn with the highlighted one, with each one's s.d. and the KS test against it."""
    COMPARES = True

    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        bar = QHBoxLayout()
        bar.addWidget(QLabel('Leave out samples where a stick or the error passes', objectName='dim'))
        self.max_stick = QSpinBox()
        self.max_stick.setRange(5, 2000)
        self.max_stick.setValue(100)  # the window's default
        self.max_stick.setSuffix(' deg/s')
        self.rerun_on_edit(self.max_stick)
        bar.addWidget(self.max_stick)
        bar.addStretch(1)
        lay.addLayout(bar)
        # the advisor's prop wash line (show_propwash; hidden while the advisor has none)
        self.propwash = theme.words(QLabel('', objectName='dim'))
        self.propwash.setWordWrap(True)
        self.propwash.setVisible(False)
        lay.addWidget(self.propwash)
        row = QHBoxLayout()
        self.hist = []
        for i, n in enumerate(AXES):
            sd = QLabel('', objectName='dim')
            c, v = card(f'{n}  ·  PID error', theme.AXIS[i], sd)
            p = plot('deg/s', 'share of peak')
            p.setXRange(-40, 40)
            v.addWidget(p, 1)
            row.addWidget(c, 1)
            self.hist.append((p, sd))
        lay.addLayout(row, 1)
        row = QHBoxLayout()
        self.bars = []
        for i, n in enumerate(AXES):
            c, v = card(f'{n}  ·  mean |error| by stick deflection', theme.AXIS[i])
            p = plot('stick (% of the largest in the window)', '|error| (deg/s)')
            v.addWidget(p, 1)
            row.addWidget(c, 1)
            self.bars.append(p)
        lay.addLayout(row, 1)

    def show_propwash(self, res):
        """The advisor's prop wash line for the flight shown, as it writes it (None, or none in it: hidden)."""
        text = ((res or {}).get('propwash') or {}).get('text', '')
        self.propwash.setText(text)
        self.propwash.setVisible(bool(text))

    def job_args(self):
        return dict(flights=self.compare_flights(), max_stick=self.max_stick.value())

    def compute(self, L, trim, flights, max_stick):
        out = []
        for colour, label, F, tr in flights:
            s = _sel(F, tr)
            out.append(dict(colour=colour, label=label, dist=piderr.distribution(F.T, s, max_stick),
                            stick=piderr.error_vs_stick(F.T, s), no_setpoint=F.setpoint_missing,
                            why=empty_range(F, tr)))
        return out

    def show_result(self, res):
        if isinstance(res, Exception):
            self.res = None
            for _, sd in self.hist:
                sd.setText('')
            say_failed([p for p, _ in self.hist] + self.bars, res)
            return
        self.res = res
        multi = len(res) > 1
        for a, (p, sd) in enumerate(self.hist):
            p.clear()
            notes = []
            for i, lg in enumerate(res):
                d = lg['dist'][a]
                ok = np.isfinite(d['y'])
                p.plot(d['x'][ok], d['y'][ok], pen=pg.mkPen(lg['colour'] if multi else theme.AXIS[a], width=2))
                txt = NO_SAMPLE if lg['why'] else f'{d["sd"]:.1f}' if np.isfinite(d['sd']) else '-'
                if i and np.isfinite(d['y']).any() and np.isfinite(res[0]['dist'][a]['y']).any():
                    # the window's test, on the normalised distributions; * where it tells them apart
                    pv = piderr.kstest2(res[0]['dist'][a]['y'], d['y'])[1]
                    txt += f' p={pv:.3g}{" *" if pv <= 0.05 else ""}'
                notes.append(f'{_dot(lg["colour"])} {txt}' if multi else txt)
            sd.setText(NO_SETPOINT if res[0].get('no_setpoint') else
                       's.d. ' + ('  '.join(notes)) + (' deg/s' if not multi else ''))
        x = np.arange(1, 11) * 10
        n = len(res)
        w = 8.0 / n
        for a, p in enumerate(self.bars):
            p.clear()
            for i, lg in enumerate(res):
                m, se = lg['stick']
                xs = x + (i - (n - 1) / 2) * w
                col = pg.mkColor(lg['colour'] if multi else theme.AXIS[a])
                p.addItem(pg.BarGraphItem(x=xs, height=np.nan_to_num(m[a]), width=w * 0.9, brush=col, pen=None))
                p.addItem(pg.ErrorBarItem(x=xs, y=np.nan_to_num(m[a]), height=2 * np.nan_to_num(se[a]),
                                          pen=pg.mkPen(theme.TEXT_DIM)))


class StatsTab(QWidget, AnalysisTab):
    """The Flight Stats window: where the sticks were, and the mean and s.d. of each signal group; the flights
    ticked in the side bar side by side with the highlighted one."""
    COMPARES = True

    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        self.note = QLabel('', objectName='dim')  # a flight compared with others, none in its range
        c, v = card('Where the sticks were', right=self.note)
        self.hists = []
        for i, n in enumerate(('roll', 'pitch', 'yaw', 'throttle')):
            p = plot('%' if i == 3 else None, n)
            p.setXRange(0, 100)
            v.addWidget(p, 1)
            self.hists.append(p)
        lay.addWidget(c, 2)
        c, v = card('Mean and s.d. of each signal')
        g = QGridLayout()
        self.groups = []
        # without Octave's |Debug|: the mean of whatever the debug mode logs, without a unit, as
        # the Log tab's Debug lines were; the last group alone on its row takes its width
        shown = [grp for grp in stats.GROUPS if grp[0] != 'debug_']
        for i, (_, n, label, _) in enumerate(shown):
            p = plot(None, label)
            g.addWidget(p, i // 2, i % 2, 1, 2 if i == len(shown) - 1 and i % 2 == 0 else 1)
            self.groups.append((label, p))
            g.setRowStretch(i // 2, 1)  # even, whatever size each plot had before (one back from the whole window)
            g.setColumnStretch(i % 2, 1)
        v.addLayout(g, 1)
        lay.addWidget(c, 3)

    def enlarge(self, pi):
        for p in self.hists:
            if p.getPlotItem() is pi:
                return Part([p], 'Where the sticks were', self.note.text(), labels={(pi, 'bottom'): '%'})
        return Part([p for _, p in self.groups if p.getPlotItem() is pi], 'Mean and s.d.')

    def job_args(self):
        return dict(flights=self.compare_flights())

    def compute(self, L, trim, flights):
        out = []
        for colour, label, F, tr in flights:
            s = _sel(F, tr)
            out.append(dict(colour=colour, label=label, hist=stats.stick_histograms(F.T, s),
                            groups=stats.mean_sd(F.T, s), why=empty_range(F, tr)))
        return out

    def show_result(self, res):
        if isinstance(res, Exception):
            self.res = None
            self.note.setText('')
            say_failed(self.hists + [p for _, p in self.groups], res)
            return
        self.res = res
        self.note.setText('  '.join(f'{_dot(lg["colour"])} {NO_SAMPLE}' for lg in res if lg['why']))
        multi = len(res) > 1
        cols = list(theme.AXIS) + [theme.THROTTLE]
        for k, (p, col) in enumerate(zip(self.hists, cols)):
            p.clear()
            for lg in res:
                h = lg['hist'][k]
                if h['y'] is None:
                    continue
                if multi:  # one outline per flight, so they show through each other
                    p.plot(h['x'], h['y'] * 100, pen=pg.mkPen(lg['colour'], width=1.6), stepMode=None)
                else:
                    p.addItem(pg.BarGraphItem(x=h['x'], height=h['y'] * 100, width=1, brush=pg.mkColor(col),
                                              pen=None))
        n = len(res)
        w = 0.8 / n
        for label, p in self.groups:
            p.clear()
            for i, lg in enumerate(res):
                m, sd = lg['groups'][label]['mean'], lg['groups'][label]['sd']
                x = np.arange(len(m))
                xs = x + (i - (n - 1) / 2) * w
                if multi:
                    brushes = [pg.mkColor(lg['colour'])] * len(m)
                else:
                    if label == 'Motors':
                        c = list(theme.MOTORS)
                    elif label == '% RPYT':
                        c = list(theme.AXIS) + [theme.THROTTLE]
                    else:
                        c = list(theme.AXIS) + [theme.TEXT_DIM]
                    brushes = [pg.mkColor(v) for v in c[:len(m)]]
                p.addItem(pg.BarGraphItem(x=xs, height=np.nan_to_num(m), width=w * 0.9, brushes=brushes, pen=None))
                p.addItem(pg.ErrorBarItem(x=xs, y=np.nan_to_num(m), height=2 * np.nan_to_num(sd),
                                          pen=pg.mkPen(theme.TEXT_DIM)))
                names = ['1', '2', '3', '4'] if label == 'Motors' else ['R', 'P', 'Y', 'T']
                p.getAxis('bottom').setTicks([list(zip(x, names[:len(m)]))])


class MotorsTab(QWidget, AnalysisTab):
    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.res = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        self.summary = theme.words(QLabel('', objectName='title'))
        self.summary.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.summary, 1)
        # a box per motor of the log, in its colour: each motor on or off on every plot (Octave's M1-M4)
        self.motor_row = QHBoxLayout()
        self.motor_on = []
        top.addLayout(self.motor_row)
        lay.addLayout(top)
        c, v = card('Motor command noise')
        self.psd = plot('Hz', 'PSD (dB)')
        v.addWidget(self.psd, 1)
        lay.addWidget(c, 1)
        self.axis = QComboBox()
        self.axis.addItems(AXES)
        self.axis.currentIndexChanged.connect(lambda _: self._coh())
        c, v = card('Motor to gyro coherence', right=self.axis)
        self.coh = plot('Hz', 'coherence')
        self.coh.setYRange(0, 1)
        v.addWidget(self.coh, 1)
        lay.addWidget(c, 1)

    def compute(self, L, trim):
        return motor_noise.analyse(L.T, _sel(L, trim), 1000 * L.lograte)

    def show_result(self, res):
        self.psd.clear()
        self.coh.clear()
        if isinstance(res, Exception):
            self.summary.setText(str(res))
            self.res = None
            return
        self.res = res
        r = res
        self.summary.setText(f'Noisiest: motor {r["noisiest"] + 1} ({r["rms_db"][r["noisiest"]]:.0f} dB)    '
                             f'Quietest: motor {r["quietest"] + 1} ({r["rms_db"][r["quietest"]]:.0f} dB)    '
                             f'Spread {r["spread"]:.1f} dB')
        if len(self.motor_on) != r['nMotors']:  # a log with another number of motors: its boxes, all on
            for b in self.motor_on:
                self.motor_row.removeWidget(b)
                b.deleteLater()
            self.motor_on = []
            for m in range(r['nMotors']):
                b = QCheckBox(f'M{m + 1}')
                b.setChecked(True)
                b.setStyleSheet(f'color: {theme.MOTORS[m % len(theme.MOTORS)]}; font-weight: 600;')
                b.setProperty('no_save', True)  # as many as the log has motors
                b.toggled.connect(self._draw)
                self.motor_row.addWidget(b)
                self.motor_on.append(b)
        self._draw()

    def _shown(self, m):
        return m < len(self.motor_on) and self.motor_on[m].isChecked()

    def _draw(self, *_):
        self.psd.clear()
        r = self.res
        if r is None:
            return
        for m, (f, s) in enumerate(r['motor_spec']):
            if f is not None and self._shown(m):
                # drawn smoothed as the Spectra tab draws its PSD; the levels above come from the raw spectrum
                s = smooth_lowess(s, np.log10(len(s)) * 27)
                ok = np.isfinite(s) & (f <= r['fMax'])
                self.psd.plot(f[ok], s[ok], pen=pg.mkPen(theme.MOTORS[m % len(theme.MOTORS)], width=1.5),
                              name=f'motor {m + 1}')
        self._coh()

    def _coh(self):
        if self.res is None:
            return
        self.coh.clear()
        c = self.res['coherence'][self.axis.currentIndex()]
        f = c['f']
        keep = f <= self.res['fMax']
        for m, C in enumerate(c['Cxy']):
            if self._shown(m):
                self.coh.plot(f[keep], C[keep], pen=pg.mkPen(theme.MOTORS[m % len(theme.MOTORS)], width=1.2))
