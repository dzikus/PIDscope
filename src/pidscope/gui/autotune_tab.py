"""The Autotune tab: the headline, and a card per axis with what was measured, the gains as flown, CALM, NORMAL and
EXPERT side by side, a CUSTOM column to type or step gains into, the phase margin, crossover, Ms and overshoot of
each, and their steps; a button per column copies its Betaflight CLI text."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QSpinBox, QVBoxLayout, QWidget)

from .. import plant
from ..autotune import presets, report
from ..core import bode, sliders
from . import theme
from .flight_tabs import dot_icon, set_up_view
from .worker import Job, drop

GAINS = ('P', 'I', 'D', 'FF')
METRICS = ('PM', 'Crossover', 'Ms', 'Overshoot')
COLS = ('flown',) + presets.ORDER + ('CUSTOM',)
PM_MIN, MS_MAX = 30, 2.5  # the custom line turns red past these, as in the Octave window
T_SHOW = 250  # ms, the same on every axis so the three compare
ROW_TIPS = {'PM': 'phase margin', 'Ms': 'peak sensitivity: how much the loop amplifies a disturbance at its worst '
                                        'frequency (over 2.5 it rings)'}


def _int(v):
    return int(np.sign(v) * np.floor(abs(v) + 0.5))


def _gain(g, k):
    return _int(g['F' if k == 'FF' else k])


def _colour(col):
    return theme.PRESET_COLOURS.get(col, theme.CUSTOM)


def _tint(v, was):
    """A gain against the flown one: the colour says the direction, so a row reads as a change."""
    return f'color: {theme.LOWER};' if v < was else f'color: {theme.HIGHER};' if v > was else ''


class AxisCard(QFrame):
    def __init__(self, name, colour):
        super().__init__(objectName='card')
        self.name, self.id_, self.curve = name, None, None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        t = QLabel(name, objectName='title')
        t.setStyleSheet(f'color: {colour};')
        head.addWidget(t)
        head.addStretch(1)
        self.band = QLabel('', objectName='dim')
        head.addWidget(self.band)
        lay.addLayout(head)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(2)
        self.cells, self.custom, self.targets = {}, {}, {}
        # the colour key where the coloured numbers are, in the table's empty corner
        self.key = QLabel(f'<span style="color:{theme.HIGHER}">&#9632; higher</span><br>'
                          f'<span style="color:{theme.LOWER}">&#9632; lower</span>', objectName='dim')
        self.key.setToolTip('a gain under or over the flown one')
        g.addWidget(self.key, 0, 0, 2, 1, Qt.AlignLeft | Qt.AlignBottom)
        for c, col in enumerate(COLS, 1):
            h = QLabel(col, objectName='dim' if col == 'flown' else '')
            if col != 'flown':
                h.setStyleSheet(f'color: {_colour(col)}; font-weight: 600;')
            g.addWidget(h, 0, c, Qt.AlignRight)
            self.targets[col] = QLabel('type' if col == 'CUSTOM' else '', objectName='dim')
            g.addWidget(self.targets[col], 1, c, Qt.AlignRight)
        for r, key in enumerate(GAINS + METRICS, 2):
            # the gains' rows in the text colour, bold as Octave's: "I" is one thin stroke, which in the dim colour
            # read 3.28 against the card
            lbl = QLabel(key, objectName='' if key in GAINS else 'dim')
            if key in GAINS:
                lbl.setStyleSheet('font-weight: 600;')
            lbl.setToolTip(ROW_TIPS.get(key, ''))
            g.addWidget(lbl, r, 0)
            for c, col in enumerate(COLS, 1):
                if col == 'CUSTOM' and key in GAINS:
                    sb = QSpinBox()
                    sb.setRange(0, 1000 if key == 'FF' else 250)
                    sb.setAlignment(Qt.AlignRight)
                    sb.setProperty('no_save', True)  # the log's gains
                    sb.valueChanged.connect(self._custom)
                    self.custom[key] = sb
                    g.addWidget(sb, r, c)
                else:
                    lab = QLabel('-')
                    lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                    self.cells[(key, col)] = lab
                    g.addWidget(lab, r, c)
        lay.addLayout(g)
        self.custom_info = QLabel('', objectName='dim')
        self.custom_info.setWordWrap(True)
        lay.addWidget(self.custom_info)
        self.note = theme.words(QLabel(''))
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.plot = pg.PlotWidget()
        set_up_view(self.plot.getPlotItem())
        self.plot.setMinimumHeight(170)
        self.plot.showGrid(x=True, y=True, alpha=theme.GRID_ALPHA)
        self.plot.setLabel('bottom', 'ms')
        self.plot.addLegend(offset=(-8, -8))
        lay.addWidget(self.plot, 1)
        self.clear()

    def clear(self):
        self.plot.clear()
        self.id_ = self.curve = None
        for k in self.cells.values():
            k.setText('-')
            k.setStyleSheet('')
        for col in presets.ORDER:
            self.targets[col].setText('')
        for sb in self.custom.values():
            sb.blockSignals(True)
            sb.setValue(0)
            sb.blockSignals(False)
            sb.setStyleSheet('')
            sb.setEnabled(False)
        for lbl in (self.band, self.note, self.custom_info):
            lbl.setText('')

    def _metrics(self, col, p):
        m = self.cells
        m[('PM', col)].setText(f'{p["pm"]:.0f}°' if np.isfinite(p['pm']) else '-')
        m[('Crossover', col)].setText(f'{p["wcp"]:.0f} Hz' if np.isfinite(p['wcp']) else '-')
        m[('Ms', col)].setText(f'{p["ms"]:.2f}' if np.isfinite(p['ms']) else '-')
        m[('Overshoot', col)].setText(f'{p["overshoot"]:.0f} %')

    def show_axis(self, by_preset, targets):
        """by_preset: this axis in each preset's report; targets: each preset's phase margin target."""
        self.clear()
        for col in presets.ORDER:
            self.targets[col].setText(f'PM {targets[col]:g}°')
        a = by_preset[presets.DEFAULT]
        pi = a.get('plantInfo')
        if not a['gateOk']:
            self.band.setText('not estimated' if pi else 'not measured')
            self.note.setText(a['msg'])
            self.note.setStyleSheet(f'color: {theme.BAD};')
            return
        if pi:
            lag = {'erpm': 'eRPM', 'population': 'typical motors'}.get(pi['lag_from'], pi['lag_from'])
            self.band.setText(f'estimated  ·  gain {pi["k_from"]}  ·  lag {lag}')
        else:
            self.band.setText(f'measured to {a["fTrust"]:.0f} Hz')
        id_ = self.id_ = a['id']
        g0 = id_.gains
        for k in GAINS:
            self.cells[(k, 'flown')].setText(str(_gain(g0, k)))
        self._metrics('flown', bode.predict(id_, dict(g0)))
        self.plot.addItem(pg.InfiniteLine(1, angle=0, pen=pg.mkPen(theme.FLOWN, style=Qt.DotLine)))
        if a['step_flown'] is not None:
            self.plot.plot(*a['step_flown'], pen=pg.mkPen(theme.FLOWN, width=1.4, style=Qt.DashLine), name='flown')
        # two presets can land on the same gains (on yaw Ms binds before the phase margin does): one curve, named
        # for both, or one would hide under the other
        drawn, failed = [], []
        for col in presets.ORDER:
            r = by_preset[col]['result']
            if r is None or not r.ok:
                self.cells[('P', col)].setText('n/a')
                failed.append(col)
                continue
            for k in GAINS[:3]:  # feedforward is left as flown: blank, not the flown number again
                self.cells[(k, col)].setText(str(_gain(r.gains, k)))
                self.cells[(k, col)].setStyleSheet(_tint(_gain(r.gains, k), _gain(g0, k)))
            p = bode.predict(id_, dict(r.gains, tpa=g0.get('tpa')))
            self._metrics(col, p)
            key = tuple(_gain(r.gains, k) for k in 'PID')
            same = next((d for d in drawn if d[0] == key), None)
            if same:
                same[1].append(col)
            else:
                drawn.append((key, [col], p))
        for _, names, p in drawn:
            self.plot.plot(p['t'], p['step'], pen=pg.mkPen(_colour(names[0]), width=1.6), name=' = '.join(names))
        for sb in self.custom.values():
            sb.setEnabled(True)
        self.set_custom(self.flown_gains())  # from what was flown, as the sliders start
        self.plot.setXRange(0, T_SHOW, padding=0)
        self.plot.setYRange(0, 1.6, padding=0)
        notes = list(a['verdictMsgs']) + ([a['warn']] if a['warn'] else [])
        if failed:
            notes.append(f'no tune reaches {" or ".join(failed)} on this axis')
        if pi and pi.get('on_chirp_logs'):
            notes.append(f'this kind of estimate on the chirp logs: {pi["on_chirp_logs"]}')
        self.note.setText('\n'.join(notes))
        self.note.setStyleSheet(f'color: {theme.WARN if notes and not pi else theme.TEXT_DIM};')

    def custom_gains(self):
        """The gains in the CUSTOM boxes (None on an axis with nothing to tune)."""
        if self.id_ is None:
            return None
        return {('F' if k == 'FF' else k): sb.value() for k, sb in self.custom.items()}

    def flown_gains(self):
        if self.id_ is None:
            return None
        return {('F' if k == 'FF' else k): _gain(self.id_.gains, k) for k in GAINS}

    def set_custom(self, g):
        """All four boxes at once, the prediction drawn once."""
        if self.id_ is None or g is None:
            return
        for k, sb in self.custom.items():
            sb.blockSignals(True)
            sb.setValue(_gain(g, k))
            sb.blockSignals(False)
        self._custom()

    def _custom(self, *_):
        id_ = self.id_
        if id_ is None:
            return
        g0 = id_.gains
        g = self.custom_gains()
        for k, sb in self.custom.items():
            sb.setStyleSheet(_tint(sb.value(), _gain(g0, k)))
        # feedforward never enters L = P (A + D): the margins answer for P, I and D only
        p = bode.predict(id_, dict(g, axis=g0.get('axis'), tpa=g0.get('tpa')))
        self._metrics('CUSTOM', p)
        if self.curve is None:
            self.curve = self.plot.plot(p['t'], p['step'], pen=pg.mkPen(theme.CUSTOM, width=1.8), name='custom')
        else:
            self.curve.setData(p['t'], p['step'])
        pm, ms = p['pm'], p['ms']
        why = ([f'phase margin under {PM_MIN}°'] if np.isfinite(pm) and pm < PM_MIN else []) + \
              ([f'Ms over {MS_MAX:g}'] if ms > MS_MAX else [])
        if not np.isfinite(pm):
            text = f'custom: no 0 dB crossing in the band measured, Ms {ms:.2f}'
        else:
            text = f'custom: PM {pm:.0f}°, Ms {ms:.2f}, overshoot {p["overshoot"]:.0f} %'
        if why:
            text += f'; {" and ".join(why)}: it will likely oscillate'
        bad = bool(why)
        self.custom_info.setText(text)
        self.custom_info.setStyleSheet(f'color: {theme.BAD};' if bad else '')


class AutotuneTab(QWidget):
    def __init__(self, pool):
        super().__init__()
        self.pool = pool
        self.flight = None
        self.trim = None
        self.rep, self.reps = None, {}  # the default preset's report; every preset's
        self.token, self._job, self._wait = 0, None, False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        top = QHBoxLayout()
        top.addWidget(QLabel('Plant from', objectName='dim'))
        self.sources = QButtonGroup(self)
        for name in ('chirp', 'ordinary flight'):
            b = QPushButton(name, checkable=True)
            b.setChecked(name == 'chirp')
            self.sources.addButton(b)
            top.addWidget(b)
        self.sources.buttonClicked.connect(self._source)
        # until the user picks one, a log whose chirp gives no axis (none flown, or none measurable) goes to the model;
        # why, said above the model's answer
        self.auto_source = True
        self.chirp_why = []
        self.model_ok, self.model_why = True, ''
        top.addSpacing(12)
        self.pm_lbl = QLabel('', objectName='dim')
        self.pm_lbl.setWordWrap(True)
        top.addWidget(self.pm_lbl, 1)
        # a column's gains straight to the clipboard: the text is the table's numbers, so it is not shown but in
        # the button's tooltip; the dot is the column's colour in the table and the plots
        top.addWidget(QLabel('Copy CLI', objectName='dim'))
        self.copy_btns = {}
        for col in presets.ORDER + ('CUSTOM',):
            b = QPushButton(dot_icon(_colour(col)), f' {col}')  # the style sheet leaves no gap after an icon
            b.clicked.connect(lambda _=False, c=col: self._copy(c))
            b.setEnabled(False)
            top.addWidget(b)
            self.copy_btns[col] = b
        lay.addLayout(top)
        self.headline = theme.words(QLabel('Load a chirp log', objectName='big'))
        lay.addWidget(self.headline)
        self.lines = theme.words(QLabel('', objectName='dim'))  # why no tune: what a failure quotes of the log too
        self.lines.setWordWrap(True)  # a long reason (the model's path) must not widen the window
        lay.addWidget(self.lines)
        # Betaflight's tuning sliders on the flown gains, into the CUSTOM column: the predicted step and margins
        # show what a move does
        strip = QHBoxLayout()
        strip.addWidget(QLabel('CUSTOM =  flown  ×', objectName='dim'))
        self.sliders, self.slider_val = {}, {}
        lo, hi = (int(round(x * 100)) for x in sliders.RANGE)
        for key, name, what in sliders.SLIDERS:
            strip.addSpacing(10)
            lbl = QLabel(name)
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setValue(100)
            s.setPageStep(5)
            for w in (lbl, s):
                w.setToolTip(f'{name}: {what}')
            val = QLabel('1.00', objectName='dim')
            val.setMinimumWidth(val.fontMetrics().horizontalAdvance('0.00') + 4)
            s.valueChanged.connect(self._slid)
            strip.addWidget(lbl)
            strip.addWidget(s, 1)
            strip.addWidget(val)
            self.sliders[key], self.slider_val[key] = s, val
        strip.addSpacing(10)
        self.reset_sliders = QPushButton('Reset')
        self.reset_sliders.clicked.connect(lambda: self._set_sliders(sliders.NEUTRAL, apply=True))
        strip.addWidget(self.reset_sliders)
        lay.addLayout(strip)
        cards = QHBoxLayout()
        self.cards = [AxisCard(n, theme.AXIS[i]) for i, n in enumerate(('Roll', 'Pitch', 'Yaw'))]
        for c in self.cards:
            cards.addWidget(c, 1)
            for sb in c.custom.values():
                sb.valueChanged.connect(self._refresh_copy)  # CUSTOM copies what is in the boxes
        lay.addLayout(cards, 1)
        self._show_pm()

    def source(self):
        return 'model' if self.sources.checkedButton().text() == 'ordinary flight' else 'chirp'

    def _set_source(self, src):
        for b in self.sources.buttons():
            b.setChecked((b.text() == 'ordinary flight') == (src == 'model'))

    def _show_pm(self):
        """The degrees a tune from the model aims above each preset, as its plants carry them (tune_pm_margin_deg),
        once they are in."""
        rep = self.rep if self.source() == 'model' and self.rep and self.rep.get('source') == 'model' else None
        m = sorted({a['spec'].get('tune_pm_margin_deg', 0) for a in (rep or {}).get('axes', []) if a.get('spec')})
        self.pm_lbl.setText(f'the targets include the estimate\'s {" / ".join(f"{x:g}°" for x in m)} over each preset'
                            if m else '')

    def _source(self, _btn):
        self.auto_source = False
        self.chirp_why = []
        self._show_pm()
        if self.flight is not None:
            self._run()

    def _check_model(self):
        """Whether the plant model can run here (pidscope-engine found beside the program or named by
        PIDSCOPE_ENGINE); without it the ordinary-flight source is off and says why."""
        self.model_ok, self.model_why = plant.available()
        for b in self.sources.buttons():
            if b.text() == 'ordinary flight':
                b.setEnabled(self.model_ok)
                b.setToolTip('' if self.model_ok else f'needs the plant model: {self.model_why}')

    def set_flight(self, flight, trim):
        self.flight, self.trim = flight, trim
        self._check_model()
        self.chirp_why = []
        if self.auto_source:
            self._set_source('chirp')  # try the chirp first; a log without one moves on to the model
            self._show_pm()
        self._run()

    def forget(self, gone):
        """The flight shown was taken off the list: nothing of it kept, an answer on its way dropped."""
        if self.flight is not None and any(self.flight is L for L in gone):
            self.token += 1
            drop(self.pool, self._job)
            self._job, self.flight = None, None
            self.rep, self.reps = None, {}
            self._refresh_copy()

    def set_trim(self, t0, t1):
        same = self.trim is not None and tuple(self.trim) == (t0, t1)
        self.trim = (t0, t1)
        # the model's tune is of the whole flight: another range is nothing new to it (seconds of the engine again)
        if self.flight is not None and not same and self.source() != 'model':
            self._run()

    def _run(self, wait=False):
        self.token += 1
        drop(self.pool, self._job)  # one still waiting for a thread: its answer would be dropped
        self._job, self._wait = None, wait
        L = self.flight
        # nothing of the last flight to copy while this one is measured: a slider moved meanwhile switched Copy back
        # on with the last flight's gains
        self.rep, self.reps = None, {}
        self._refresh_copy()
        if self.source() == 'model':
            ok, why = plant.available()
            if not ok:
                self._emptied('THE MODEL IS NOT AVAILABLE', why)
                return
            self.headline.setText('Estimating the plant...')
            job = Job(lambda: report.all_presets(report.build_plant(L, presets.DEFAULT)), self.token)
        else:
            self.headline.setText('Measuring...')
            t0, t1 = self.trim
            sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
            job = Job(lambda: report.all_presets(report.build(L, sel, presets.DEFAULT)), self.token)
        # the tab's own method, not a lambda around it: the pool keeps every job it ran, and a lambda its answer
        # came through kept the tab, its flight and its results with it
        job.signals.done.connect(self._built)
        if wait:
            job.run()
        else:
            self._job = job
            self.pool.start(job)

    def _emptied(self, headline, why):
        """No answer for this flight: the last one's table goes, and why in its place."""
        self.rep, self.reps = None, {}
        for c in self.cards:
            c.clear()
        self._refresh_copy()
        self.headline.setText(headline)
        self.lines.setText(why)

    def _built(self, token, reps):
        if token != self.token:
            return  # a newer flight or trim is on its way
        if isinstance(reps, Exception):
            self._emptied('Could not analyse this log', str(reps))  # it stood over the last flight's table
            return
        rep = reps[presets.DEFAULT]
        # no axis from the chirp (none in the log, or one that could not be measured): either goes to the ordinary
        # flight at once (only "No chirp" on every axis did: a chirp of no length stayed on the chirp)
        no_chirp = rep['source'] == 'chirp' and not any(a['gateOk'] for a in rep['axes'])
        if no_chirp and self.auto_source and self.model_ok:
            # an ordinary flight: the model's plant instead of a chirp's
            self.chirp_why = list(dict.fromkeys(a['msg'] for a in rep['axes'] if a.get('msg')))
            self._set_source('model')
            self._show_pm()
            self._run(self._wait)
            return
        self.rep, self.reps = rep, reps
        self._show()
        if no_chirp and not self.model_ok:
            self.lines.setText(self.lines.text() + f'\nA tune from ordinary flight needs the plant model: '
                                                   f'{self.model_why}')

    def _show(self):
        rep = self.rep
        self._show_pm()
        self.headline.setText(rep['headline'])
        why = ([f'From the ordinary flight: the chirp gave no axis ({"; ".join(self.chirp_why)})']
               if rep['source'] == 'model' and self.chirp_why else [])
        self.lines.setText('\n'.join(why + rep['lines']))
        targets = {p: report.pm_target(p, rep['axes']) for p in presets.ORDER}
        for i, c in enumerate(self.cards):
            c.show_axis({p: self.reps[p]['axes'][i] for p in presets.ORDER}, targets)
        self._set_sliders(sliders.NEUTRAL, apply=False)  # the cards start at the flown gains
        self._refresh_copy()

    def _set_sliders(self, values, apply):
        for k, s in self.sliders.items():
            s.blockSignals(True)
            s.setValue(int(round(values[k] * 100)))
            s.blockSignals(False)
            self.slider_val[k].setText(f'{values[k]:.2f}')
        if apply:
            self._slid()

    def _slid(self, *_):
        s = {k: w.value() / 100 for k, w in self.sliders.items()}
        for k, v in s.items():
            self.slider_val[k].setText(f'{v:.2f}')
        for c, g in zip(self.cards, sliders.scale([c.flown_gains() for c in self.cards], s)):
            c.set_custom(g)
        self._refresh_copy()

    def _cli_text(self, col):
        """(whether there is anything to copy, the CLI text or why not) of a preset, or of the CUSTOM boxes."""
        if col == 'CUSTOM':
            gains = [c.custom_gains() for c in self.cards]
            if all(g is None for g in gains):
                return False, 'no axis was measured to type gains for'
            return True, report.custom_cli(self.rep['axes'], gains)
        if not any(a['result'] is not None and a['result'].ok for a in self.reps[col]['axes']):
            return False, f'no tune reaches {col} on any axis'
        return True, self.reps[col]['cli']

    def _refresh_copy(self, *_):
        """Each button's tooltip is the text it copies; one with nothing to copy is off and says why."""
        for col, b in self.copy_btns.items():
            ok, text = self._cli_text(col) if self.rep is not None else (False, '')
            b.setEnabled(ok)
            b.setToolTip(theme.tooltip(text))

    def _copy(self, col):
        ok, text = self._cli_text(col) if self.rep is not None else (False, '')
        if not ok:
            return
        QGuiApplication.clipboard().setText(text)
        b = self.copy_btns[col]
        b.setText(' ✓ Copied')
        QTimer.singleShot(1500, b, lambda: b.setText(f' {col}'))
