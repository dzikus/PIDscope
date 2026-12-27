"""The Filters tab (the Octave app's Filter Simulation): the gyro and D-term filter chains as the log's header sets
them, editable, with their magnitude, group delay and phase, the RPM notches on a motor line, and the delay the
chain costs; beside them pidscope-ml's filter advisor on the flight, its result shown as the engine gives it."""
import html

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import (QEasingCurve, QLocale, QRectF, QRegularExpression, QSize, Qt, QThreadPool, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QRegularExpressionValidator
from PySide6.QtWidgets import (QAbstractButton, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QGraphicsItem, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import plant
from ..core import bf_names, filtersim
from . import theme
from .enlarge import Part
from .flight_tabs import card, plot
from .worker import Job

LPF_TYPES = ('off', 'PT1', 'biquad', 'PT2', 'PT3')
LEFT_AXIS_PX = 56  # one width for every left axis, so the plots share their x positions
ROW4 = ('step response', 'impulse response', 'signal generator')  # the window's fourth row, step by default
ROW4_MODES = ('step', 'impulse', 'chirp')
Y_DB, Y_LIN = (-40, 3), (0, 1.1)
LOG_FROM_HZ = 10  # the log frequency axis starts here, as the window's does
# the log's own chain behind one changed here: in that chain's colour, faint and wide (one grey for both left the
# gyro's and the D-term's apart only by their shape)
LOG_ALPHA, LOG_WIDTH = 0.35, 5
# the tab a note's button switches to, by the place the advisor names for it ("look")
LOOK_TAB = {'log': 'Log', 'spectrum': 'Spectra', 'throttle': 'Freq x Throttle', 'spectrogram': 'Spectrogram',
            'pid_error': 'PID error', 'step': 'Step response', 'motors': 'Motors', 'setup': 'Setup', 'chirp': 'Chirp'}
# the prop sizes the advice card offers (inches); "?" gives none; a whoop goes by its frame (65, 75, 85 mm), so one
# choice, given as 1.6-inch props
PROP_SIZES = ('?', 'whoop', '2', '2.5', '3', '3.5', '4', '5', '6', '7', '8', '10')
WHOOP_IN = 1.6


def log_faint(colour):
    """A chain's colour faint over the plot: LOG_ALPHA of it on the plot's background, opaque (a translucent wide
    line came out beaded where its segments overlap)."""
    a, b = pg.mkColor(colour), pg.mkColor(theme.PLOT_BG)
    return QColor(*(round(LOG_ALPHA * x + (1 - LOG_ALPHA) * y) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3]))).name()


def log_pen(colour, style=Qt.SolidLine):
    """The pen of the log's own chain (gyro or D-term colour) behind one changed here."""
    return pg.mkPen(log_faint(colour), width=LOG_WIDTH, style=style)


def is_apply(f):
    """An advice its Apply button takes: kind "apply" with values (an engine before 1.0.0 says no kind: values make it
    one); else a note, the tab to look at it in."""
    return f.get('kind', 'apply') == 'apply' and bool(f.get('set'))


def advice_title(f):
    """An advice's title for the side bar, the advisor's, cut at about 60 characters."""
    t = f.get('title') or f.get('propose') or f['check']
    return t if len(t) <= 60 else t[:57].rsplit(' ', 1)[0] + '...'


def motor_line(L):
    """(the motors' median frequency in the air, their low-throttle end: each motor's 5th percentile, the median of
    those) in whole Hz, from the log's eRPM or RPM_FILTER debug; (None, None) without them. The air as the filter
    advisor takes it: the motors' mean output over its floor (1st percentile) + 5 (with throttle over 10 % the low
    end of an aosmini log read 199 Hz, the advisor 143), and all of them over 10 Hz.
    Kept on the flight: the tab is given every flight picked, and took 0.18 s of the window's thread for a 4 min
    flight each time, a flight picked before too."""
    line = getattr(L, '_motor_line', None)
    if line is None:
        line = L._motor_line = _motor_line(L)
    return line


def _motor_line(L):
    from ..core import spectrum

    n = len(L.tta)
    mh = spectrum.motor_hz(L.T, np.ones(n, bool), L.setup_info, L.debug_mode, L.debug_idx)
    if mh is None or not n:
        return None, None
    air = (mh > 10).all(axis=1)
    mot = [np.asarray(L.T[f'motor_{i}_'], float) for i in range(8) if f'motor_{i}_' in L.T]
    if mot:
        mot = np.mean(mot, axis=0)
        air &= mot > np.percentile(mot, 1) + 5
    if not air.any():
        return None, None
    return float(round(np.median(mh[air]))), float(round(np.median(np.percentile(mh[air], 5, axis=0))))


class Layer:
    """One plot's curves and marker lines, kept from one drawing to the next: a drawing sets their data and pens in
    the order it draws them and removes what it no longer draws. Cleared and made anew, the plots took ~25 ms of a
    field change's ~40, over the 50 ms a change of a field may take to look smooth."""

    def __init__(self, plot):
        self.p = plot
        self.curves, self.lines = [], []
        self.nc = self.nl = 0

    def begin(self):
        self.nc = self.nl = 0

    def curve(self, x, y, pen):
        if self.nc < len(self.curves):
            item = self.curves[self.nc]
            item.setData(x, y)
            item.setPen(pen)
        else:
            item = self.p.plot(x, y, pen=pen)
            self.curves.append(item)
        self.nc += 1
        return item

    def line(self, pen, x=None, y=None):
        """A marker line, vertical at x or horizontal at y, over the curves."""
        if self.nl < len(self.lines):
            item = self.lines[self.nl]
            item.setAngle(90 if x is not None else 0)
            item.setPen(pen)
            item.setValue(x if x is not None else y)
        else:
            item = self.p.addLine(x=x, y=y, pen=pen)
            item.setZValue(1)
            self.lines.append(item)
        self.nl += 1

    def end(self):
        for item in self.curves[self.nc:] + self.lines[self.nl:]:
            self.p.removeItem(item)
        del self.curves[self.nc:], self.lines[self.nl:]


class Switch(QAbstractButton):
    """An ON/OFF switch for a setting of two states (a drop-down list for it showed half its second item): a rounded
    track, blue when on, a knob that slides over in 0.15 s; the border yellow while the 'changed' property is set (a
    value off the log's), the whole dim when disabled (a release without the setting)."""
    W, H = 36, 18

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._pos = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._moved)
        self.toggled.connect(lambda on: self._slide(on, True))

    def _moved(self, v):
        self._pos = float(v)
        self.update()

    def _slide(self, on, animate):
        self._anim.stop()
        if animate and self.isVisible():
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(1.0 if on else 0.0)
            self._anim.start()
        else:
            self._moved(1.0 if on else 0.0)

    def set_on(self, on, animate=False):
        """Set without the toggled signal (a log loaded, a slider turned off by a lowpass changed)."""
        self.blockSignals(True)
        self.setChecked(bool(on))
        self.blockSignals(False)
        self._slide(bool(on), animate)

    def sizeHint(self):
        return QSize(self.W + 4, self.H + 6)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = (self.height() - self.H) / 2
        track = QRectF(1, y, self.W, self.H)
        on = QColor(theme.ACCENT_FILL)
        off = QColor(theme.PANEL_HI)
        fill = QColor(*(int(a + (b - a) * self._pos) for a, b in zip(off.getRgb()[:3], on.getRgb()[:3])))
        changed = bool(self.property('changed'))
        p.setOpacity(1.0 if self.isEnabled() else 0.4)
        p.setPen(QPen(QColor(theme.CHANGED if changed else theme.BORDER), 2 if changed else 1))
        p.setBrush(fill)
        p.drawRoundedRect(track.adjusted(0.5, 0.5, -0.5, -0.5), self.H / 2, self.H / 2)
        d = self.H - 6
        x = track.left() + 3 + self._pos * (self.W - 6 - d)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.TEXT))
        p.drawEllipse(QRectF(x, y + 3, d, d))
        p.end()


class CheckList(QComboBox):
    """Several names on or off in one field (the fields the blackbox leaves out): a drop-down list with a tick each,
    open while they are clicked (an item that cannot be selected does not close it); the box shows the ticked ones
    ("none" without). toggled: one clicked by hand."""
    toggled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtGui import QStandardItemModel

        self.setModel(QStandardItemModel(self))
        self.view().pressed.connect(self._click)

    def set_items(self, names, on):
        """The names offered, those in on ticked; no signal."""
        from PySide6.QtGui import QStandardItem

        m = self.model()
        m.clear()
        for n in names or ():
            it = QStandardItem(n)
            it.setFlags(Qt.ItemIsEnabled)
            it.setData(Qt.Checked if n in (on or ()) else Qt.Unchecked, Qt.CheckStateRole)
            m.appendRow(it)
        self.update()

    def ticked(self):
        m = self.model()
        return tuple(m.item(i).text() for i in range(m.rowCount()) if m.item(i).checkState() == Qt.Checked)

    def _click(self, index):
        it = self.model().itemFromIndex(index)
        it.setCheckState(Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)
        self.update()
        self.toggled.emit()

    def text(self):
        return ', '.join(self.ticked()) or 'none'

    def paintEvent(self, _ev):
        from PySide6.QtWidgets import QStyle, QStyleOptionComboBox, QStylePainter

        p = QStylePainter(self)
        o = QStyleOptionComboBox()
        self.initStyleOption(o)
        r = self.style().subControlRect(QStyle.CC_ComboBox, o, QStyle.SC_ComboBoxEditField, self)
        o.currentText = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, r.width())
        p.drawComplexControl(QStyle.CC_ComboBox, o)
        p.drawControl(QStyle.CE_ComboBoxLabel, o)


_ARROWS = {}


def _arrow_files():
    """{'up', 'down'}: small triangles as PNG files (a style sheet takes an image, not a shape) for the Filters
    fields' flat arrows, drawn once a run into the temp folder at twice the size shown (sharp on a 2x screen)."""
    if not _ARROWS:
        import os
        import tempfile
        from pathlib import Path

        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF

        d = os.path.join(tempfile.gettempdir(), 'pidscope_arrows')
        os.makedirs(d, exist_ok=True)
        for name, pts in (('up', ((1, 9), (8, 1), (15, 9))), ('down', ((1, 1), (8, 9), (15, 1)))):
            img = QImage(16, 10, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.TEXT_DIM))
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
            p.end()
            path = os.path.join(d, f'{name}.png')
            img.save(path)
            _ARROWS[name] = Path(path).as_posix()
    return _ARROWS


def _hz():
    w = QSpinBox()
    w.setRange(0, 4000)
    w.setSuffix(' Hz')
    return w


COLUMNS = {'lpf': 'Lowpass filters', 'notch': 'Notches'}


class FiltersTab(QWidget):
    changed = Signal()  # the filters as set here changed (the Test signal tab follows them)
    show_tab = Signal(str)  # an advice's button: the tab (its title) where it is checked
    advice_shown = Signal()  # the advice card's text changed (its height with it: the side bar shares its room)

    def __init__(self, pool=None):
        super().__init__()
        self.flight = self.trim = None
        self.advice_res = None  # the advisor's last result for the flight shown, None while there is none
        self.base = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        c, v = card('Filters')
        # the rows close together, the fields 4 px lower: the advice under them gets the room (the rows were
        # squeezed by a long advice before, and moved when one wrapped a line longer)
        # a field off the log's value in another colour: what an Apply changed shows
        # (the arrows flat, small triangles inside the border: the style's own buttons, over the border, cut the yellow
        # outline's right side and corners, and moved in, their dark bevels still broke it; the outline 2 px, its
        # padding 1 px less so the text stays put: at 1 px its rounded corners read dark). A drop-down list keeps its
        # 1 px above and below: Qt takes its list's top and bottom margin from it, at 0 the list came out 2 px short
        # of its items, a scroll arrow over the last; its height is fixed instead (below)
        arrow = _arrow_files()
        spin = ('QSpinBox', 'QDoubleSpinBox')
        sub = lambda part: ', '.join(f'{w}::{part}' for w in spin)  # noqa: E731
        changed = ', '.join(f'{w}[changed="true"]' for w in (*spin, 'QComboBox', 'QLineEdit'))
        c.setStyleSheet('QSpinBox, QDoubleSpinBox, QComboBox, QLineEdit { padding-top: 1px; padding-bottom: 1px; }\n'
                        f'{sub("up-button")}, {sub("down-button")}, QComboBox::drop-down {{ subcontrol-origin: '
                        'padding; border: none; background: transparent; width: 16px; }\n'
                        f'{sub("up-button")} {{ subcontrol-position: top right; }}\n'
                        f'{sub("down-button")} {{ subcontrol-position: bottom right; }}\n'
                        'QComboBox::drop-down { subcontrol-position: center right; }\n'
                        f'{sub("up-button:hover")}, {sub("down-button:hover")}, QComboBox::drop-down:hover '
                        f'{{ background: {theme.BORDER}; border-radius: 3px; }}\n'
                        f'{sub("up-arrow")} {{ image: url({arrow["up"]}); width: 8px; height: 5px; }}\n'
                        f'{sub("down-arrow")}, QComboBox::down-arrow {{ image: url({arrow["down"]}); width: 8px; '
                        'height: 5px; }\n'
                        f'{changed} {{ color: {theme.CHANGED}; border: 2px solid {theme.CHANGED}; '
                        'padding: 0px 5px; }\n'
                        'QLineEdit[changed="true"] { padding: 0px 7px; }\n'
                        'QComboBox[changed="true"] { padding: 1px 5px; }')
        form = QFormLayout()
        form.setVerticalSpacing(2)
        pairs = []

        def pair(a, text, b):
            """Two fields in a row, a dim label between them (none between a lowpass's type and Hz); every such row
            set in the same columns once all are made, below."""
            mid = QLabel(text, objectName='dim')
            row = QHBoxLayout()
            for x in (a, mid, b):
                row.addWidget(x)
            pairs.append((row, a, mid, b))
            return row

        self.w = {}
        self.fs = QSpinBox()
        self.fs.setRange(500, 32000)
        self.fs.setSuffix(' Hz')
        # pid_process_denom: the D-term filters run in the PID loop, the gyro rate / it
        self.pid_denom = QSpinBox()
        self.pid_denom.setRange(1, 16)
        self.pid_denom.setToolTip('pid_process_denom: the PID loop, and with it the D-term filters, at the gyro rate / '
                                  'this')
        form.addRow('Gyro loop', pair(self.fs, 'PID /', self.pid_denom))
        self.lpf_max = {}
        for key, label in (('gyro_lpf1', 'Gyro LPF 1'), ('gyro_lpf2', 'Gyro LPF 2'), ('dterm_lpf1', 'D-term LPF 1'),
                           ('dterm_lpf2', 'D-term LPF 2')):
            t = QComboBox()
            t.addItems(LPF_TYPES)
            hz = _hz()
            form.addRow(label, pair(t, '', hz))
            if key.endswith('lpf1'):
                # Betaflight's dynamic lowpass (4.1+): the cutoff runs with the throttle from the Hz above, at no
                # throttle, to this one; a row of its own (beside them it squeezed the type to "biqu")
                mx = _hz()
                mx.setToolTip('dynamic lowpass: the cutoff at full throttle, the one above at no throttle; '
                              '0 for a static filter')
                form.addRow(QLabel('   full throttle', objectName='dim'), mx)
                self.lpf_max[key] = mx
            self.w[key] = (t, hz)
        for key, label in (('gyro_notch1', 'Gyro notch 1'), ('gyro_notch2', 'Gyro notch 2'),
                           ('dterm_notch', 'D-term notch')):
            ctr, cut = _hz(), _hz()
            form.addRow(label, pair(ctr, 'cut', cut))
            self.w[key] = (ctr, cut)
        self.rpm_base = QDoubleSpinBox(decimals=0)
        self.rpm_base.setRange(0, 2000)
        self.rpm_base.setSuffix(' Hz')
        # the motor line again at low throttle (0: none), where an RPM minimum or the dynamic notch's range acts
        self.rpm_low = QDoubleSpinBox(decimals=0)
        self.rpm_low.setRange(0, 2000)
        self.rpm_low.setSuffix(' Hz')
        self.rpm_low.setToolTip('the motor line at low throttle (the log\'s low end): the notches drawn again there, '
                                'dashed, and their delay beside the hover\'s; 0 for none')
        self.rpm_harm = QSpinBox()
        self.rpm_harm.setRange(0, 7)
        self.rpm_q = QSpinBox()
        self.rpm_q.setRange(1, 10000)
        # rpm_filter_min_hz: under it (and faded over the fade range above it) a harmonic has no notch
        self.rpm_min = _hz()
        self.rpm_min.setToolTip('rpm_filter_min_hz: a harmonic under it has no notch, faded in over the fade range '
                                'above it')
        # rpm_filter_fade_range_hz: the notch full only from minimum + fade (an advice may set it with the minimum)
        self.rpm_fade = _hz()
        self.rpm_fade.setToolTip('rpm_filter_fade_range_hz: a harmonic between the minimum and minimum + fade gets the '
                                 'notch in part; full from minimum + fade')
        self.motors = QSpinBox()
        self.motors.setRange(1, 8)
        # rpm_filter_weights: each harmonic's notch in % (4.3 on), simulated; dshot_bidir: without the motors'
        # telemetry the RPM filter does nothing (the simulator leaves its notches out)
        self.rpm_weights = QLineEdit()
        self.rpm_weights.setValidator(QRegularExpressionValidator(QRegularExpression(r'\d{1,3},\d{1,3},\d{1,3}')))
        self.rpm_weights.setToolTip('rpm_filter_weights: the notch of harmonic 1, 2, 3 in % (100 full, 0 none)')
        self.dshot_bidir = Switch()
        self.dshot_bidir.setToolTip('dshot_bidir: bidirectional DShot, the motors\' RPM for the RPM filter; OFF, the '
                                    'RPM filter does nothing (ON needs ESCs with it: BLHeli_32, AM32, Bluejay)')
        form.addRow('RPM motor line', pair(self.rpm_base, 'low', self.rpm_low))
        form.addRow('RPM min', pair(self.rpm_min, 'fade', self.rpm_fade))
        # the weights a row of their own: "100,100,100" in yellow did not fit half a row
        form.addRow('RPM harmonics', pair(self.rpm_harm, 'bidir', self.dshot_bidir))
        form.addRow('RPM weights', self.rpm_weights)
        form.addRow('RPM Q (x100)', self.rpm_q)
        # what an advice may set besides the filters: a field each, yellow once off the log's, as Copy CLI writes it
        # (no simulation): the motor poles, the blackbox rate and high resolution, the configurator's filter sliders
        self.poles = QSpinBox()
        self.poles.setRange(2, 40)
        self.poles.setToolTip('motor_poles')
        form.addRow('Motors', pair(self.motors, 'poles', self.poles))
        self.bb_rate = QComboBox()
        self.bb_rate.setEditable(True)  # 1/N from 4.3, a blackbox_p_ratio number before it
        self.bb_rate.addItems(['1/1', '1/2', '1/4', '1/8', '1/16'])
        self.bb_hires = Switch()
        self.bb_hires.setToolTip('blackbox_high_resolution (4.4 on)')
        form.addRow('Blackbox', pair(self.bb_rate, 'high res', self.bb_hires))
        # blackbox_disable_*: the fields the blackbox leaves out (a smaller frame where the flash drops them), the
        # release's own list from the header's fields_disabled_mask
        self.bb_off = CheckList()
        self.bb_off.setSizePolicy(QSizePolicy.Expanding, self.bb_off.sizePolicy().verticalPolicy())
        self.bb_off.setToolTip('blackbox_disable_*: the fields left out of the log (ticked); the advisor and the '
                               'plant model need the gyro, the PID terms, the setpoint, the motors and RPM')
        form.addRow('Blackbox off', self.bb_off)
        # the configurator's filter sliders, switched here as an advice switches them: ON sets the chain's lowpasses
        # as the slider does (filtersim.slider_on), a lowpass changed turns it OFF (left on, it would compute them
        # again and undo the change)
        self.slider_gyro, self.slider_dterm = Switch(), Switch()
        for w, k in ((self.slider_gyro, 'gyro'), (self.slider_dterm, 'dterm')):
            w.setToolTip(f'simplified_{k}_filter: ON, the lowpasses as the slider sets them (Betaflight\'s defaults x '
                         'its multiplier); a lowpass changed here turns it OFF')
            w.toggled.connect(lambda _on, k=k: self._slider_set(k))
        form.addRow('Sliders', pair(self.slider_gyro, 'D-term', self.slider_dterm))
        # simplified_master_multiplier: the PID sliders' master (4.3 on), as the configurator shows it (1.00 = 100);
        # it moves the PIDs only with simplified_pids_mode RP or RPY (Copy CLI adds simplified_tuning apply)
        self.master = QDoubleSpinBox(decimals=2)
        self.master.setLocale(QLocale.c())  # 1.20 as Betaflight writes it, not a desktop's 1,20
        self.master.setRange(0, 2)
        self.master.setSingleStep(0.05)
        form.addRow('PID master', self.master)
        self.cli_fields = (self.poles, self.bb_rate, self.bb_hires, self.slider_gyro, self.slider_dterm, self.bb_off,
                           self.master)
        # the dynamic notch: count and Q, its range below; it sits on the motor line held in the range
        self.dyn_count, self.dyn_q = QSpinBox(), QSpinBox()
        self.dyn_count.setRange(0, 5)
        self.dyn_q.setRange(1, 10000)
        self.dyn_min, self.dyn_max = _hz(), _hz()
        tip = ('dynamic notch: dyn_notch_count notches of Q dyn_notch_q / 100, here on the motor line held in '
               'dyn_notch_min_hz..max_hz (the quad\'s follow the gyro\'s peaks)')
        for w in (self.dyn_count, self.dyn_q, self.dyn_min, self.dyn_max):
            w.setToolTip(tip)
        form.addRow('Dyn notch', pair(self.dyn_count, 'Q', self.dyn_q))
        form.addRow(QLabel('   range', objectName='dim'), pair(self.dyn_min, 'to', self.dyn_max))
        self.sim_fields = (self.fs, self.pid_denom, self.rpm_base, self.rpm_low, self.rpm_min, self.rpm_fade,
                           self.rpm_harm, self.rpm_q, self.motors, self.dyn_count, self.dyn_q, self.dyn_min,
                           self.dyn_max)
        self.sim_more = (self.rpm_weights, self.dshot_bidir)  # simulated, no valueChanged
        for w in self._fields():
            w.setProperty('no_save', True)  # read from the log's header
        # every row of two fields (pair) in the same columns: the first field, its middle label (right-aligned, as wide
        # as the widest), the second field, the two of one width (each as wide as its text needed, the second fields
        # started anywhere); a row keeps the style's 6 px gap (it took the form's 2). The widgets as pair kept them:
        # read back through the layout (itemAt().widget()), the tab hung on being laid out
        wide = 0
        for _, _, mid, _ in pairs:
            mid.ensurePolished()
            wide = max(wide, mid.fontMetrics().horizontalAdvance(mid.text()) + 2)
        for row, a, mid, b in pairs:
            row.setSpacing(6)
            mid.setFixedWidth(wide)
            mid.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for x in (a, b):
                x.setSizePolicy(QSizePolicy.Ignored, x.sizePolicy().verticalPolicy())
            row.setStretch(0, 1)
            row.setStretch(2, 1)
        v.addLayout(form)
        for x in (*(self.w[k][0] for k in ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2')), self.bb_rate,
                  self.bb_off):
            x.ensurePolished()
            x.setFixedHeight(x.sizeHint().height())  # yellow, its outline 1 px wider each side: the row stays put
        buttons = QHBoxLayout()
        self.reset_btn = QPushButton('Reset to log')
        self.reset_btn.clicked.connect(self._reset)
        self.copy_cli = QPushButton('Copy CLI')  # the fields off the log's (yellow), as Betaflight CLI
        self.copy_cli.clicked.connect(self._copy_cli)
        buttons.addWidget(self.reset_btn)
        buttons.addWidget(self.copy_cli)
        v.addLayout(buttons)
        left = QVBoxLayout()
        left.addWidget(c)
        left.addStretch(1)
        # the advisor's card: the main window puts it in the side bar, under the flights, so it shows in every tab
        # (each advice a short title, the whole of it on a hover, its button under it: Apply, or the tab to see it in)
        # the craft's prop size beside the title: no log has it, the advisor needs it (what suits a 5-inch does not
        # a 10-inch); asked once a craft, kept by its name (prop_store, the main window's settings)
        props = QWidget()
        pl = QHBoxLayout(props)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(QLabel('props', objectName='dim'))
        self.props = QComboBox()
        self.props.addItems([p if p in PROP_SIZES[:2] else f'{p}"' for p in PROP_SIZES])
        self.props.setToolTip('the prop size in inches (no log has it); "whoop" for a 65, 75 or 85 mm whoop. Kept for '
                              'the craft by its name')
        self.props.currentTextChanged.connect(self._props_set)
        pl.addWidget(self.props)
        self.prop_store = {}  # the main window gives its QSettings
        ac, box = card('Advice', right=props)
        self.advice_card = ac
        # in a scroll area: a list longer than the card (or a line longer once "Applied") squeezed the rows above
        body = QWidget(objectName='adviceBody')
        self.advice_box = QVBoxLayout(body)
        self.advice_box.setContentsMargins(0, 0, 0, 0)
        scroll = self.advice_scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        box.addWidget(scroll, 1)
        self.advice_head = theme.words(QLabel('', objectName='dim'))
        self.advice_head.setWordWrap(True)
        self.advice_box.addWidget(self.advice_head)
        self.advice_items, self.advice_rows, self.apply_buttons = [], [], []
        # the log's settings as the fields hold them, and what an applied advice sets that no field holds
        self.base_settings, self.extra = None, {}
        self.advice_box.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(360)  # two fields a row in even columns: at 330 "8000 Hz" and "biquad" were cut
        left.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(lw)
        self.pool, self.token = pool, 0
        # the advisor on a thread of its own: up to 48 s a flight on the unfiltered gyro, on the window's two analysis
        # threads it held up every other tab (five flights' step responses, 1.7 s, waited behind it)
        self.advice_pool = QThreadPool()
        self.advice_pool.setMaxThreadCount(1)
        for wl in list(self.w.values()):
            for x in wl:
                (x.currentIndexChanged if isinstance(x, QComboBox) else x.valueChanged).connect(self._update)
        for x in (*self.sim_fields, *self.lpf_max.values(), self.poles, self.master):
            x.valueChanged.connect(self._update)
        self.bb_rate.currentTextChanged.connect(self._update)
        for x in (self.bb_hires, self.dshot_bidir, self.bb_off):
            x.toggled.connect(self._update)
        self.rpm_weights.textEdited.connect(self._update)

        right = QVBoxLayout()
        # the delays a line each (the gyro's, at low throttle, the D-term's), the legend to their right in the space
        # they leave: none wrapped (in one wrapped line with the legend they broke mid-word, under them the legend
        # took a row of its own); the delays too long, cut rather than widen the window
        self.delay = QLabel('', objectName='title')
        self.delay.setTextFormat(Qt.RichText)
        self.delay.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        # one legend for all six plots: a legend inside a plot covers a curve whichever corner it takes
        self.key = QLabel('', objectName='dim')
        head = QHBoxLayout()
        head.addWidget(self.delay, 1)
        head.addWidget(self.key, 0, Qt.AlignRight | Qt.AlignTop)
        right.addLayout(head)
        # how the plots show it (the Octave window's tick boxes) and what the fourth row feeds the filters
        view = QHBoxLayout()
        self.db = QCheckBox('magnitude in dB')
        self.db.setChecked(True)
        self.logf = QCheckBox('log frequency')
        self.each = QCheckBox('each lowpass')
        self.row4 = QComboBox()
        self.row4.addItems(ROW4)
        self.noise = QCheckBox('add noise')
        self.chirp = []
        for label, v0, hi in (('chirp', 0, 4000), ('to', 1000, 4000), ('over', 1, 10)):
            sp = QDoubleSpinBox(decimals=1 if label == 'over' else 0)
            sp.setRange(0.1 if label == 'over' else 0, hi)
            sp.setValue(v0)
            sp.setSuffix(' s' if label == 'over' else ' Hz')
            self.chirp.append((QLabel(label, objectName='dim'), sp))
        for w in (self.db, self.logf, self.each):
            view.addWidget(w)
        view.addSpacing(16)
        view.addWidget(QLabel('fourth row', objectName='dim'))
        view.addWidget(self.row4)
        view.addWidget(self.noise)
        view.addStretch(1)
        right.addLayout(view)
        # the test chirp's band and length, a row of its own shown only for the signal generator (one row of all
        # of it is wider than the window)
        self.chirp_row = QWidget()
        cr = QHBoxLayout(self.chirp_row)
        cr.setContentsMargins(0, 0, 0, 0)
        for lab, sp in self.chirp:
            cr.addWidget(lab)
            cr.addWidget(sp)
        cr.addStretch(1)
        self.chirp_row.setVisible(False)
        right.addWidget(self.chirp_row)
        grid = QHBoxLayout()
        self.plots = {}
        for col, title in COLUMNS.items():
            cc, vv = card(title)
            for row, ylab in (('mag', 'dB'), ('pd', 'delay (ms)'), ('ph', 'phase (deg)'), ('tr', '')):
                p = plot('Hz' if row == 'ph' else ('ms' if row == 'tr' else None), ylab)
                p.getAxis('left').setWidth(LEFT_AXIS_PX)
                for side in ('left', 'bottom'):  # drawn again when their range or label changes, not at every repaint
                    p.getAxis(side).setCacheMode(QGraphicsItem.DeviceCoordinateCache)
                vv.addWidget(p, 1)
                self.plots[(col, row)] = p
            grid.addWidget(cc, 1)
        self.layers = {k: Layer(p) for k, p in self.plots.items()}
        right.addLayout(grid, 1)
        lay.addLayout(right, 1)
        for w in (self.db, self.logf, self.each, self.noise):
            w.toggled.connect(self._update)
        self.row4.currentIndexChanged.connect(self._update)
        for _, sp in self.chirp:
            sp.valueChanged.connect(self._update)
        self._loading = False

    def enlarge(self, pi):
        col, row = next(k for k, p in self.plots.items() if p.getPlotItem() is pi)
        return Part([self.plots[(col, row)]], COLUMNS[col], self.key.text(),
                    labels={(pi, 'bottom'): 'ms' if row == 'tr' else 'Hz'})

    def set_flight(self, L, trim):
        self.flight, self.trim = L, trim
        self.base = filtersim.settings_from_header(L.setup_info)
        line, low = motor_line(L)  # where this quad's motors run, not 200 Hz for every log
        if line:
            self.base.update(rpm_base=line, rpm_low=low)
        self._reset()
        self._advise()

    def clear_flight(self):
        """Every flight removed from the list: the advice card empty, an advice still on its way dropped."""
        self.token += 1
        self.advice_pool.clear()
        self.flight, self.base, self.advice_res = None, None, None
        self._set_advice('', [])

    def set_trim(self, t0, t1):
        self.trim = (t0, t1)  # the filters come from the header, the advisor finds its own hover: not the window

    def _run(self, wait=False):
        self._update()
        self._advise(wait)

    # --- the advisor -------------------------------------------------------------------------------------------
    def _advise(self, wait=False):
        if self.flight is None:
            return
        self.token += 1
        ok, why = plant.advice_available()
        if not ok:
            self._show_advice(self.token, RuntimeError(why))
            return
        L, k = self.flight, getattr(self.flight, 'index', 1)
        prop = self._craft_props()
        # advised before with these props: a flight's advice does not change
        if getattr(L, '_advice', None) is not None and getattr(L, '_advice_props', None) == prop:
            self._show_advice(self.token, L._advice)
            return
        self.advice_res = None  # the last flight's no longer
        self._set_advice('checking the flight...', [])

        def advise():
            # kept even when another flight is shown by the time it is done
            L._advice, L._advice_props = plant.advise(L, k=k, prop_in=prop), prop
            return L._advice

        job = Job(advise, self.token)
        job.signals.done.connect(self._show_advice)
        if wait or self.pool is None:
            job.run()
        else:
            self.advice_pool.clear()  # an advice queued for a flight left meanwhile: not wanted any more
            self.advice_pool.start(job)

    def _craft(self):
        """The craft's name from the log's header ('' without one), the key its prop size is kept under."""
        hdr = dict(self.flight.setup_info) if self.flight is not None else {}
        return hdr.get('Craft name', '').strip().replace('/', '_').replace('\\', '_')

    def _craft_props(self):
        """The prop size kept for this flight's craft (inches), shown in the field; None: not given ('?')."""
        craft = self._craft()
        v = self.prop_store.value(f'props/{craft}', '') if craft and hasattr(self.prop_store, 'value') else \
            self.prop_store.get(craft, '') if craft else ''
        v = str(v or '')
        v = 'whoop' if v == '1.6' else v  # kept as 1.6 inches before the list had a whoop
        self.props.blockSignals(True)
        self.props.setCurrentText(v if v == 'whoop' else f'{v}"' if v in PROP_SIZES else '?')
        self.props.blockSignals(False)
        return WHOOP_IN if v == 'whoop' else float(v) if v in PROP_SIZES[2:] else None

    def _props_set(self, text):
        """The prop size picked: kept for the craft (inches, no mark), the advice asked again with it."""
        craft = self._craft()
        if craft:
            v = '' if text == '?' else text.rstrip('"')
            if hasattr(self.prop_store, 'setValue'):
                self.prop_store.setValue(f'props/{craft}', v)
            else:
                self.prop_store[craft] = v
        if self.flight is not None:
            self._advise()

    def _set_advice(self, head, items):
        self.advice_head.setText(head)
        for w in self.advice_rows:
            self.advice_box.removeWidget(w)
            w.deleteLater()
        self.advice_items, self.advice_rows, self.apply_buttons = [], [], []
        # the changes first, the notes after them under a heading of their own (counted with the changes, three notes
        # read as three changes to try)
        items = [f for f in items if is_apply(f)] + [f for f in items if not is_apply(f)]
        for f in items:
            if not is_apply(f) and not any(isinstance(r, QLabel) for r in self.advice_rows):
                notes = QLabel('Notes', objectName='dim')
                notes.setToolTip('nothing to apply: what the advisor saw, and the tab to look at it in')
                self.advice_box.insertWidget(1 + len(self.advice_rows), notes)
                self.advice_rows.append(notes)
            # in the side bar: the advisor's short title, its detail on a hover; its button under it, on the right
            lab = QLabel(f'<b>{html.escape(advice_title(f))}</b>')
            lab.setWordWrap(True)
            lab.setToolTip(theme.tooltip(f.get('detail', '')))
            row = QWidget()
            h = QVBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(2)
            h.addWidget(lab)
            b = None
            if f.get('held'):
                # held until another advice is done: what it waits for, in grey; a tab of its own showed nothing
                wait = theme.words(QLabel(f.get('held_text') or 'on hold', objectName='dim'))
                wait.setWordWrap(True)
                h.addWidget(wait)
            elif not is_apply(f) and f.get('look') in LOOK_TAB:  # a note: the tab to see it in
                tab = LOOK_TAB[f['look']]
                b = QPushButton(f'{tab} ›')
                b.setToolTip(f'nothing to change here: see it in {tab}')
                b.clicked.connect(lambda _=False, tab=tab: self.show_tab.emit(tab))
            elif is_apply(f):  # the advisor's CLI values: into the Filters tab's fields, which turn yellow
                b = QPushButton('Apply')
                b.setProperty('label', b.text())
                b.setToolTip('into the Filters tab: its fields change (yellow), the log\'s own filters faint behind; '
                             'Copy CLI writes them')
                b.clicked.connect(lambda _=False, f=f, b=b: self._apply(f, b))
                b.setProperty('advice', f)
                self.apply_buttons.append(b)
            if b is not None:
                h.addWidget(b, 0, Qt.AlignRight)
            self.advice_box.insertWidget(1 + len(self.advice_rows), row)  # after the head line
            self.advice_items.append(lab)
            self.advice_rows.append(row)
        self._show_applied()
        self.advice_shown.emit()

    def _applied(self, f):
        """Whether an advice's values are what the fields hold (and Copy CLI's other values carry): applied, by its
        button or by hand, whatever advice run it came from."""
        if self.base is None or not f.get('set'):
            return False
        s = self.settings()
        s2, rest = filtersim.apply_set(s, f['set'], self.base_settings)
        return s2 == s and all(self.extra.get(k) == v for k, v in rest.items())

    def _show_applied(self):
        """Each Apply as the fields stand: "Applied" while its values are in them (the advice asked again with other
        props came back as "Apply" over values already in), "Apply" again once one is changed."""
        for b in self.apply_buttons:
            on = self._applied(b.property('advice'))
            b.setEnabled(not on)
            b.setText('Applied' if on else b.property('label'))

    def advice_height(self):
        """The advice card's height with every advice shown, none scrolled (at the card's present width)."""
        lay = self.advice_card.layout()
        m = lay.contentsMargins()
        chrome = m.top() + m.bottom() + lay.itemAt(0).sizeHint().height() + lay.spacing()
        body = self.advice_box
        w = self.advice_scroll.viewport().width()
        inner = body.totalHeightForWidth(w) if w > 0 and body.hasHeightForWidth() else body.totalSizeHint().height()
        return chrome + inner + 12  # the width a scroll bar takes rewraps a line: no bar for want of a few px

    def _apply(self, f, button):
        """An advice into the simulator: the fields it names set, the rest kept for Copy CLI; the Filters tab shown
        (an Apply from the side bar in another tab). The motor line stays: moved with an RPM minimum, the grey chain
        was the log at a line never shown."""
        s, rest = filtersim.apply_set(self.settings(), f['set'], self.base_settings)
        self.extra.update(rest)
        self._load(s)
        self._update()  # its button "Applied" with the others (_show_applied)
        self.show_tab.emit('Filters')

    def _show_advice(self, token, res):
        if token != self.token:
            return  # a newer flight is on its way
        if isinstance(res, Exception):
            self.advice_res = None
            self._set_advice(f'No advice: {res}', [])
            return
        self.advice_res = res  # for the tabs that show more of it (PID error: prop wash; Log: the chirps)
        found = res.get('findings') or []
        changes = sum(map(is_apply, found))
        facts = res.get('facts') or []
        if res.get('skip') and not found:
            head = f'No advice: {res["skip"]}'
        elif not found:
            head = 'The filters fit this flight: nothing to change'
        else:
            notes = len(found) - changes
            head = (f'{changes} change{"s" if changes > 1 else ""} to try, one at a time' if changes else
                    f'No change to try: {notes} note{"s" if notes > 1 else ""} to check')
            if res.get('skip'):  # found in the header alone: the flight's own checks did not run
                head += f' (from the header; the flight itself not checked: {res["skip"]})'
        # the Betaflight chirp sweeps, left out of the hover and the higher-throttle and prop-wash windows: listed
        # when one or two, counted when more (a full chirp flight's six wrapped over three lines of the side bar)
        spans = res.get('chirps') or []
        if len(spans) > 2:
            chirps = (f'{len(spans)} chirp sweeps left out ({", ".join(dict.fromkeys(a for a, _, _ in spans))}), '
                      'shaded on the Log tab')
        elif spans:
            chirps = ('chirps left out: ' + ', '.join(f'{a} {t0:.1f}-{t1:.1f} s' for a, t0, t1 in spans) +
                      ' (shaded on the Log tab)')
        else:
            chirps = ''
        held = [h['text'] for h in (res.get('unfilt') or {}).get('held_back', []) if h.get('text')]
        self._set_advice('\n'.join([head] + (['  ·  '.join(facts)] if facts else []) +
                                   ([chirps] if chirps else []) + held),
                         found)

    def advice_text(self):
        """What the advice card says, as plain text (for tests)."""
        import re
        parts = [self.advice_head.text()] + [re.sub('<[^>]+>', ' ', w.text()) + '\n' + w.toolTip()
                                             for w in self.advice_items]
        return '\n'.join(html.unescape(p) for p in parts)

    def _reset(self):
        if self.base is None:
            return
        self.extra = {}
        self._load(self.base)
        self.base_settings = self.settings()
        self.log_values = [self._value(w) for w in self._fields()]
        self._update()

    def _fields(self):
        """Every field of the simulator, in one order."""
        return [*self.sim_fields, *self.sim_more, *self.cli_fields, *self.lpf_max.values(),
                *(x for pair in self.w.values() for x in pair)]

    @staticmethod
    def _value(w):
        """A field's value as Copy CLI writes it; a switch 'ON'/'OFF', a tick list its ticked names, None where the
        release has no such setting."""
        if isinstance(w, Switch):
            return ('ON' if w.isChecked() else 'OFF') if w.isEnabled() else None
        if isinstance(w, CheckList):
            return w.ticked() if w.isEnabled() else None
        if isinstance(w, QComboBox):
            return w.currentText()
        return w.text() if isinstance(w, QLineEdit) else w.value()

    def _mark_changed(self):
        """A field off the log's value marked ('changed', coloured by the card's style sheet, a switch by itself)."""
        for w, v in zip(self._fields(), getattr(self, 'log_values', [])):
            changed = self._value(w) != v
            if bool(w.property('changed')) != changed:
                w.setProperty('changed', changed)
                w.style().unpolish(w)
                w.style().polish(w)
                w.update()

    def _load(self, s):
        """The fields set to settings s, nothing drawn."""
        self._loading = True
        self.fs.setValue(int(s['fs']))
        for key in ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2'):
            t, hz = self.w[key]
            t.setCurrentIndex(int(s[key][0]))
            hz.setValue(int(round(s[key][1])))
        for key, mx in self.lpf_max.items():
            mx.setValue(int(round(s.get(key + '_max', 0))))
        for key in ('gyro_notch1', 'gyro_notch2', 'dterm_notch'):
            ctr, cut = self.w[key]
            ctr.setValue(int(s[key][0]))
            cut.setValue(int(s[key][1]))
        self.rpm_base.setValue(s['rpm_base'])
        self.rpm_low.setValue(s['rpm_low'])
        self.rpm_min.setValue(int(round(s['rpm_min'])))
        self.rpm_fade.setValue(int(round(s.get('rpm_fade', 50))))
        self.rpm_harm.setValue(int(s['rpm_harmonics']))
        self.rpm_q.setValue(int(s['rpm_q']))
        self.motors.setValue(int(s['motors']))
        self.pid_denom.setValue(int(s['pid_denom']))
        self.dyn_count.setValue(int(s['dyn_count']))
        for w, key in ((self.dyn_q, 'dyn_q'), (self.dyn_min, 'dyn_min'), (self.dyn_max, 'dyn_max')):
            w.setValue(int(round(s[key])))
        self.poles.setValue(int(s.get('motor_poles', 14)))
        self.bb_rate.setCurrentText(str(s.get('bb_rate', '')))
        # high resolution 4.4 on, the sliders, the weights, the blackbox's fields and the PID master 4.3 on: disabled
        # for a release (or a header) without them
        for w, key in ((self.bb_hires, 'bb_hires'), (self.slider_gyro, 'slider_gyro'),
                       (self.slider_dterm, 'slider_dterm'), (self.dshot_bidir, 'dshot_bidir')):
            w.setEnabled(s.get(key) is not None)
            w.set_on(s.get(key) == 'ON', animate=self.isVisible())
        self.rpm_weights.setText(','.join(str(int(round(x))) for x in s.get('rpm_weights') or (100, 100, 100)))
        self.rpm_weights.setEnabled(bool(s.get('has_weights')))
        self.bb_off.set_items(s.get('bb_flags'), s.get('bb_off'))
        self.bb_off.setEnabled(s.get('bb_off') is not None)
        self.master.setValue((100 if s.get('master') is None else s['master']) / 100)
        self.master.setEnabled(s.get('master') is not None)
        mode = s.get('pids_mode')
        self.master.setToolTip('simplified_master_multiplier: the PID sliders\' master, every P, I, D and F with it'
                               + ('' if mode is None else f'; it moves them only with simplified_pids_mode RP or RPY '
                                  f'(the log: {("OFF", "RP", "RPY")[mode] if mode in (0, 1, 2) else mode})'))
        self._loading = False

    def _slider_set(self, k):
        """A slider switched here: ON sets chain k's lowpasses as the slider does, OFF leaves them."""
        if self._loading or self.base is None:
            return
        if self._value(getattr(self, f'slider_{k}')) == 'ON':
            self._load(filtersim.slider_on(self.settings(), self.base_settings, k))
        self._update()

    def settings(self):
        s = dict(fs=self.fs.value(), rpm_base=self.rpm_base.value(), rpm_low=self.rpm_low.value(),
                 rpm_harmonics=self.rpm_harm.value(),
                 rpm_q=self.rpm_q.value(), rpm_min=self.rpm_min.value(), rpm_fade=self.rpm_fade.value(),
                 motors=self.motors.value(), pid_denom=self.pid_denom.value(), dyn_count=self.dyn_count.value(),
                 dyn_q=self.dyn_q.value(), dyn_min=self.dyn_min.value(), dyn_max=self.dyn_max.value())
        if self.base is not None:  # the firmware's bug and what the header says of it as the log has them, no field
            s.update(dyn_bug=self.base.get('dyn_bug', False), bb_rate_name=self.base.get('bb_rate_name'),
                     slider_gyro_mult=self.base.get('slider_gyro_mult'),
                     slider_dterm_mult=self.base.get('slider_dterm_mult'),
                     **{k: self.base.get(k) for k in ('bb_flags', 'pids_mode', 'has_weights')})
            w = self.rpm_weights.text().split(',')  # one being typed (not three numbers yet): the log's
            s['rpm_weights'] = (tuple(float(x) for x in w) if self.rpm_weights.hasAcceptableInput() else
                                self.base['rpm_weights'])
        s.update(motor_poles=self.poles.value(), bb_rate=self.bb_rate.currentText().strip(),
                 bb_hires=self._value(self.bb_hires), slider_gyro=self._value(self.slider_gyro),
                 slider_dterm=self._value(self.slider_dterm), dshot_bidir=self._value(self.dshot_bidir),
                 bb_off=self._value(self.bb_off),
                 master=int(round(self.master.value() * 100)) if self.master.isEnabled() else None)
        for key in ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2'):
            t, hz = self.w[key]
            s[key] = (t.currentIndex(), hz.value())
        for key, mx in self.lpf_max.items():
            s[key + '_max'] = mx.value()
        for key in ('gyro_notch1', 'gyro_notch2', 'dterm_notch'):
            ctr, cut = self.w[key]
            s[key] = (ctr.value(), cut.value())
        return s

    def _log_settings(self, s):
        """The log's filters where the motors run as set here (the motor line and their count: no filter setting, the
        grey chain follows them), or None when that is what is set here: a line moved alone drew the log at the old
        one beside the new."""
        if self.base_settings is None:
            return None
        # nor what only the CLI carries (motor poles, blackbox, a slider switched alone, the PID master): the same
        # filters, no grey chain
        b = dict(self.base_settings, rpm_base=s['rpm_base'], rpm_low=s['rpm_low'], motors=s['motors'],
                 **{k: s.get(k) for k in ('motor_poles', 'bb_rate', 'bb_hires', 'slider_gyro', 'slider_dterm',
                                          'bb_off', 'master')})
        return None if b == s else b

    def _log_header(self):
        """The log's settings and its Betaflight release (the CLI names: 4.3's to a 4.2 quad set nothing)."""
        hdr = dict(self.flight.setup_info) if getattr(self, 'flight', None) is not None else {}
        return hdr, (bf_names.release(hdr.get('Firmware revision')) if hdr else None)

    def _copy_cli(self):
        if self.base is None:
            return
        hdr, rel = self._log_header()
        QGuiApplication.clipboard().setText(filtersim.cli(self.settings(), base=self.base_settings, extra=self.extra,
                                                          release=rel, header=hdr))
        self.copy_cli.setText('Copied')
        QTimer.singleShot(1500, lambda: self.copy_cli.setText('Copy CLI'))

    def _magnitude(self, H):
        return 20 * np.log10(np.abs(H) + 1e-12) if self.db.isChecked() else np.abs(H)

    def _update(self, *_):
        if self._loading or self.base is None:
            return
        s = self.settings()
        for k in ('gyro', 'dterm'):  # a lowpass changed under an ON slider: it goes OFF (ON would undo the change)
            if s[f'slider_{k}'] == 'ON' and filtersim.lowpasses(s, k) != filtersim.lowpasses(
                    filtersim.slider_on(s, self.base_settings, k), k):
                getattr(self, f'slider_{k}').set_on(False, animate=True)
                s[f'slider_{k}'] = 'OFF'
        self._mark_changed()
        self._show_applied()
        c = filtersim.chain(s)
        f = c['f']
        fmax = min(s['fs'] / 2, 1000)
        logf = self.logf.isChecked()
        m = (f <= fmax) & ((f >= LOG_FROM_HZ) if logf else True)
        dot = pg.QtCore.Qt.DotLine
        lay = self.layers
        for layer in lay.values():
            layer.begin()
        for (col, row), p in self.plots.items():
            if row != 'tr':
                p.setLogMode(x=logf)
        # the log's own chain, faint behind a chain changed here (an applied advice, a field typed): what it was
        b = self._log_settings(s)
        cb = filtersim.chain(b) if b is not None else None
        # the notches at the low-throttle line, dashed and dim: in full colour they doubled every notch and the column
        # read four lines a curve
        lows = c['gyro_notch_lo'] is not None
        dim = lambda colour: pg.mkColor(colour).darker(250)  # noqa: E731
        for col, (g, d) in (('lpf', ('gyro_lpf', 'dterm_lpf')), ('notch', ('gyro_notch', 'dterm_notch'))):
            if cb is not None and not (col == 'lpf' and self.each.isChecked()):
                fb = cb['f']
                mb = (fb <= fmax) & ((fb >= LOG_FROM_HZ) if logf else True)
                low = ('gyro_notch_lo',) if col == 'notch' and lows else ()
                for k in (g, d) + low:
                    if len(cb[k]) == len(c[k]) and np.allclose(cb[k], c[k], equal_nan=True):
                        continue
                    pen = log_pen(theme.DTERM if k.startswith('dterm') else theme.GYRO,
                                  Qt.DashLine if k in low else Qt.SolidLine)
                    lay[(col, 'mag')].curve(fb[mb], self._magnitude(cb[k])[mb], pen)
                    lay[(col, 'pd')].curve(fb[mb], cb[k + '_pd'][mb], pen)
                    lay[(col, 'ph')].curve(fb[mb], cb[k + '_ph'][mb], pen)
            curves = [(c[g], c[g + '_pd'], c[g + '_ph'], theme.GYRO, Qt.SolidLine),
                      (c[d], c[d + '_pd'], c[d + '_ph'], theme.DTERM, Qt.SolidLine)]
            if col == 'lpf':
                # a dynamic lowpass twice: at no throttle (its minimum, solid) and full throttle (dashed)
                curves += [(c[k + '_hi'], c[k + '_hi_pd'], c[k + '_hi_ph'], colour, Qt.DashLine)
                           for k, colour in ((g, theme.GYRO), (d, theme.DTERM)) if c[k + '_hi'] is not None]
            if col == 'lpf' and self.each.isChecked():
                curves = list(self._each_lowpass(s, f))
            if col == 'notch' and lows:  # the gyro's notches at low throttle, dashed and dim
                curves.append((c['gyro_notch_lo'], c['gyro_notch_lo_pd'], c['gyro_notch_lo_ph'], dim(theme.GYRO),
                               Qt.DashLine))
            for H, pd, ph, colour, style in curves:
                pen = pg.mkPen(colour, width=1.8, style=style)
                lay[(col, 'mag')].curve(f[m], self._magnitude(H)[m], pen)
                lay[(col, 'pd')].curve(f[m], pd[m], pen)
                lay[(col, 'ph')].curve(f[m], ph[m], pen)
            mag = self.plots[(col, 'mag')]
            mag.setLabel('left', 'dB' if self.db.isChecked() else 'gain')
            mag.setYRange(*(Y_DB if self.db.isChecked() else Y_LIN), padding=0)
            # the half-power line a lowpass' cutoff sits on
            lay[(col, 'mag')].line(pg.mkPen(theme.TEXT_DIM, width=1, style=dot), y=-3 if self.db.isChecked() else 0.707)
            for row in ('mag', 'pd', 'ph'):
                lo = np.log10(LOG_FROM_HZ) if logf else 0
                self.plots[(col, row)].setXRange(lo, np.log10(fmax) if logf else fmax, padding=0)
        xs = lambda hz: np.log10(hz) if logf else hz  # noqa: E731  (pyqtgraph places lines in log units)
        for key in ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2'):
            kind, hz = s[key]
            colour = theme.GYRO if key.startswith('gyro') else theme.DTERM
            for at in (hz, s[key + '_max'] if filtersim.dynamic(s, key) else 0):
                if kind and 0 < at < fmax:
                    lay[('lpf', 'mag')].line(pg.mkPen(colour, width=1, style=dot), x=xs(at))
        for fc, _ in filtersim.rpm_stages(s):  # the RPM notches there are (none under the minimum)
            if 0 < fc < fmax:
                for row in ('mag', 'pd', 'ph'):
                    lay[('notch', row)].line(pg.mkPen(theme.TEXT_DIM, width=1, style=dot), x=xs(fc))
        at = filtersim.dyn_notch_at(s)  # the dynamic notches, dashed
        if at is not None and at < fmax:
            for row in ('mag', 'pd', 'ph'):
                lay[('notch', row)].line(pg.mkPen(theme.TEXT_DIM, width=1, style=Qt.DashLine), x=xs(at))
        self._row4(s)
        for layer in lay.values():
            layer.end()
        self.changed.emit()
        num = lambda v: f'{round(v, 2) + 0.0:.2f}'  # noqa: E731  (+ 0.0: no "-0.00" from a residue)
        ms = lambda k: num(c[k])  # noqa: E731
        # a dynamic lowpass: the delay at no throttle, then at full
        full = lambda k: ('' if c[k + '_lpf_hi'] is None else  # noqa: E731
                          f', {num(c[k + "_lpf_hi_delay_ms"] + c[k + "_notch_delay_ms"])} at full throttle')
        # changed here: the log's delay beside it
        was = lambda k: '' if cb is None or num(cb[k]) == num(c[k]) else f' (log {num(cb[k])})'  # noqa: E731
        sep = '&nbsp;&nbsp;·&nbsp;&nbsp;'
        lines = [f'Gyro filters {ms("gyro_delay_ms")} ms{was("gyro_delay_ms")}{full("gyro")}{sep}lowpass '
                 f'{ms("gyro_lpf_delay_ms")}, notches {ms("gyro_notch_delay_ms")}']
        if c['gyro_delay_lo_ms'] is not None:  # with the motors at low throttle: where an RPM minimum acts
            lines.append(f'Gyro at low throttle ({s["rpm_low"]:.0f} Hz) {ms("gyro_delay_lo_ms")} ms'
                         f'{was("gyro_delay_lo_ms")}{sep}notches {ms("gyro_notch_lo_delay_ms")}')
        lines.append(f'D-term filters {ms("dterm_delay_ms")} ms{was("dterm_delay_ms")}{full("dterm")}{sep}lowpass '
                     f'{ms("dterm_lpf_delay_ms")}, notch {ms("dterm_notch_delay_ms")}')
        if s['dyn_count'] > 0 and filtersim.dyn_notch_dead(s):  # set and not running: why its notches are missing
            lines.append(f'<span style="color:{theme.TEXT_DIM}; font-weight:normal">the dynamic notch is not running: '
                         'Betaflight 2026.6.0-6.2 on a 2 kHz PID loop</span>')
        self.delay.setText('<br>'.join(lines))
        line = lambda colour, dash, name: (f'<span style="color:{colour}">'  # noqa: E731
                                           f'{theme.SWATCH["dash" if dash else "solid"]}</span>&nbsp;{name}')
        keys = [line(theme.GYRO, False, 'gyro'), line(theme.DTERM, False, 'D-term')]
        if c['gyro_lpf_hi'] is not None or c['dterm_lpf_hi'] is not None:
            keys.append(line(theme.TEXT_DIM, True, 'full throttle'))
        if lows:
            keys.append(line(dim(theme.GYRO).name(), True, 'notches at low throttle'))
        if cb is not None:
            keys.append(''.join(f'<span style="color:{log_faint(c)}">{theme.SWATCH["solid"]}</span>'
                                for c in (theme.GYRO, theme.DTERM)) + '&nbsp;the log')
        self.key.setText('&nbsp;&nbsp;&nbsp;'.join(keys))

    def _each_lowpass(self, s, f):
        """Each lowpass on its own (the window's "combine lpf" off): LPF1 solid, LPF2 dashed, a dynamic LPF1 at full
        throttle dotted; the D-term's at the PID loop's rate."""
        for key, colour, style in (('gyro_lpf1', theme.GYRO, Qt.SolidLine), ('gyro_lpf2', theme.GYRO, Qt.DashLine),
                                   ('dterm_lpf1', theme.DTERM, Qt.SolidLine), ('dterm_lpf2', theme.DTERM, Qt.DashLine)):
            if not s[key][0] or not s[key][1]:
                continue
            at = [(s[key], style)] + ([((s[key][0], s[key + '_max']), Qt.DotLine)] if filtersim.dynamic(s, key) else [])
            rate = s['fs'] / s['pid_denom'] if key.startswith('dterm') else s['fs']
            for kind_hz, st in at:
                H = filtersim.lowpass_on(f, *kind_hz, rate)
                ph = np.unwrap(np.angle(H)) * 180 / np.pi
                yield H, filtersim.phase_delay_ms(ph, f), ph, colour, st

    def _row4(self, s):
        mode = ROW4_MODES[self.row4.currentIndex()]
        self.chirp_row.setVisible(mode == 'chirp')
        lo, hi, dur = (sp.value() for _, sp in self.chirp)
        r = filtersim.time_rows(s, mode, chirp=(lo, hi, dur), noise=self.noise.isChecked(), seed=1)
        # the log's own, faint behind a chain changed here, as above
        b = self._log_settings(s)
        rb = filtersim.time_rows(b, mode, chirp=(lo, hi, dur), seed=1) if b is not None else None
        name = self.row4.currentText()
        for col in ('lpf', 'notch'):
            p, d, layer = self.plots[(col, 'tr')], r[col], self.layers[(col, 'tr')]
            p.setLabel('left', name)
            p.setLabel('bottom', 's' if mode == 'chirp' else 'ms')
            layer.curve(d['t'], d['input'], pg.mkPen(theme.TEXT_DIM, width=1.2))
            for key in ('gyro', 'dterm') if rb is not None else ():
                b = rb[col]
                if len(b[key]) != len(d[key]) or not np.allclose(b[key], d[key]):
                    layer.curve(b['t'], b[key], log_pen(theme.GYRO if key == 'gyro' else theme.DTERM))
            for key, colour in (('gyro', theme.GYRO), ('dterm', theme.DTERM)):
                if self.noise.isChecked():
                    faint = pg.mkColor(colour)
                    faint.setAlphaF(0.45)
                    layer.curve(d['t'], d['noisy_' + key], pg.mkPen(faint, width=1))
                layer.curve(d['t'], d[key], pg.mkPen(colour, width=1.8))
                if d.get(key + '_hi') is not None:  # a dynamic lowpass at full throttle, dashed as above
                    layer.curve(d['t'], d[key + '_hi'], pg.mkPen(colour, width=1.8, style=Qt.DashLine))
            p.enableAutoRange()

    def view_state(self):
        """What the plots draw now (for tests): curves per plot."""
        return {k: len(p.getPlotItem().listDataItems()) for k, p in self.plots.items()}
