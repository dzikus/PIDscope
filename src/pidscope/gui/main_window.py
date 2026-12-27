"""The main window: the loaded flights on the left, the tools in tabs."""
import datetime
import os

from PySide6.QtCore import (QEasingCurve, QEvent, QSettings, QStandardPaths, Qt, QThreadPool, QTimer, QUrl,
                            QVariantAnimation)
from PySide6.QtGui import QColor, QDesktopServices, QPalette
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMenu, QPushButton, QStackedWidget, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTabWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..core.step import default_trim
from ..io import load_log
from ..io.flight import NO_DATA, has_data
from . import readout, theme
from .enlarge import Enlarged
from .autotune_tab import AutotuneTab
from .chirp_tab import ChirpTab
from .filters_tab import FiltersTab, motor_line
from .flight_tabs import MotorsTab, PidErrorTab, StatsTab, dot_icon, rate_text
from .log_tab import LogTab
from .spectra_tab import SpectraTab
from .spectrogram_tab import SpectrogramTab
from .setup_tab import SetupTab
from .step_tab import StepTab
from .test_signal_tab import TestSignalTab
from .throttle_tab import ThrottleTab
from .worker import Job

LOG_FILTER = ('Blackbox logs (*.bbl *.bfl *.txt *.btfl *.log *.BBL *.BFL *.TXT *.LOG *.bin *.BIN *.json);;'
              'All files (*)')
SUPPORT_URL = 'https://buymeacoffee.com/dzikus'


def _preload():
    import pyarrow.compute  # noqa: F401
    import pyarrow.csv  # noqa: F401
    import scipy.io  # noqa: F401
    import scipy.signal  # noqa: F401

    from .. import plant
    if QThreadPool.globalInstance().activeThreadCount() <= 1:  # no log being opened: it would wait for the GIL
        plant.preload()


class _LockedTick(QStyledItemDelegate):
    """The highlighted flight's tick drawn greyed: it is always drawn, the box cannot be cleared."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        lw = self.parent()
        if index.row() != lw.currentRow():
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        r = lw.style().subElementRect(QStyle.SE_ItemViewItemCheckIndicator, opt, lw)
        tick = QStyleOptionViewItem(opt)
        tick.rect = r
        tick.state = (opt.state & ~QStyle.State_Enabled) | QStyle.State_On
        tick.palette.setCurrentColorGroup(QPalette.Disabled)  # the style takes the colours of the group set
        painter.fillRect(r.adjusted(-1, -1, 1, 1), QColor(theme.PANEL_HI))  # the highlighted row's background
        lw.style().drawPrimitive(QStyle.PE_IndicatorItemViewItemCheck, tick, painter, lw)


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle(f'PIDscope {__version__}')
        self.resize(1500, 950)
        # on the application, not the window: drop-down lists, menus and tooltips are windows of their own
        theme.apply(QApplication.instance())
        self.flights = {}  # k -> (path, Flight); k counts the flights loaded, so a flight keeps its colour
        self.next_k = 0
        self.pool = QThreadPool.globalInstance()
        # analyses are Python and hold the GIL: with a thread per core the GUI thread got too little of it and the
        # window stopped answering
        self.pool.setMaxThreadCount(2)
        # the analyses' heavy libraries, loaded once the window is up and waits for a log (imported on top they held
        # its start 1.5 s; loaded while the tabs were built, they slowed that by as much again)
        QTimer.singleShot(300, lambda: self.pool.start(Job(_preload)))
        self.pending = {}  # tab -> what it has not been given yet ('flight', 'trim', 'compare'): given when shown
        # what is remembered between runs: the last folder, the window's size, the settings saved by the button
        self.settings = settings if settings is not None else QSettings('PIDscope', 'pidscope-py')

        root = QWidget(objectName='root')
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QWidget(objectName='sidebar')
        side.setFixedWidth(250)
        sl = self.side_layout = QVBoxLayout(side)
        sl.setContentsMargins(12, 14, 12, 12)
        name = QHBoxLayout()
        name.addWidget(QLabel('PIDscope', objectName='big'))
        name.addStretch(1)
        # on every screenshot and saved picture (those have no title bar): which version a question is about
        name.addWidget(QLabel(__version__, objectName='dim'), 0, Qt.AlignBottom)
        sl.addLayout(name)
        self.open_btn = QPushButton('Open log...', objectName='open_log')  # a modal dialog: the smoke test skips it
        self.open_btn.clicked.connect(self.open_dialog)
        sl.addWidget(self.open_btn)
        sl.addSpacing(8)
        head = QHBoxLayout()
        head.addWidget(QLabel('FLIGHTS', objectName='dim'))
        head.addStretch(1)
        # off the list, the file left where it is; the whole log or every flight by a right click
        self.remove_btn = QPushButton('Remove', objectName='flat')
        self.remove_btn.setToolTip('remove the highlighted flight from the list (Delete); the file stays.\n'
                                   'Right-click a flight to remove its whole log or every flight')
        self.remove_btn.setEnabled(False)
        self.remove_btn.clicked.connect(lambda: self.remove_flights(self._current_flights('flight')))
        head.addWidget(self.remove_btn)
        sl.addLayout(head)
        hint = QLabel('the highlighted flight is always drawn; tick others to compare with it', objectName='dim')
        hint.setWordWrap(True)
        sl.addWidget(hint)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # a long name wraps, the bar never scrolls
        self.list.setWordWrap(True)
        self.list.setItemDelegate(_LockedTick(self.list))
        self.ticked = set()  # the flights the user ticked; the highlighted one is shown ticked besides
        self.list.currentRowChanged.connect(self._select)
        self.list.itemChanged.connect(self._compare_changed)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._flight_menu)
        self.list.installEventFilter(self)  # Delete or Backspace on the list removes the highlighted flight
        # the flights and the filter advisor share the room under them (_fit_side): the list as tall as its flights
        # (at most half when the advice needs the rest), the advisor the rest, each scrolling past that
        self.split = QWidget()
        split = QVBoxLayout(self.split)
        split.setContentsMargins(0, 0, 0, 0)
        split.addWidget(self.list)
        sl.addWidget(self.split, 1)
        self.trims = {}  # flight index -> the window analysed, as last set in the Log tab
        self.status = theme.words(QLabel('', objectName='dim'))  # a log's name, what its reading failed on
        self.status.setWordWrap(True)
        sl.addWidget(self.status)
        # the Octave window's Support PIDscope: a button of our own in Buy Me a Coffee's yellow, not their logo (their
        # terms license it to creators, non-sublicensable: it could not go out under the GPL)
        self.support_btn = QPushButton('Support PIDscope', objectName='support')
        self.support_btn.setToolTip(SUPPORT_URL)
        self.support_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(SUPPORT_URL)))
        sl.addWidget(self.support_btn)
        # the Octave window's Save Fig and Save Settings
        self.pic_btn = QPushButton('Save picture')
        self.pic_btn.clicked.connect(self.save_picture)
        self.set_btn = QPushButton('Save settings')
        self.set_btn.clicked.connect(self.save_settings)
        sl.addWidget(self.pic_btn)
        sl.addWidget(self.set_btn)
        lay.addWidget(side)

        self.tabs = QTabWidget()
        # every flight removed: this in the tabs' place (they would still show the last one) until a log is opened
        self.empty = QLabel('No flight open: Open log... to add one', objectName='dim', alignment=Qt.AlignCenter)
        self.log_tab = LogTab()
        self.autotune_tab = AutotuneTab(self.pool)
        self.step_tab = StepTab(self.pool)
        self.spectra_tab = SpectraTab(self.pool)
        self.throttle_tab = ThrottleTab(self.pool)
        self.spectrogram_tab = SpectrogramTab(self.pool)
        self.chirp_tab = ChirpTab(self.pool)
        self.piderr_tab = PidErrorTab(self.pool)
        self.stats_tab = StatsTab(self.pool)
        self.motors_tab = MotorsTab(self.pool)
        self.filters_tab = FiltersTab(self.pool)
        self.filters_tab.prop_store = self.settings  # each craft's prop size, kept between runs
        self.test_tab = TestSignalTab(self.pool, self.filters_tab, lambda: [L for _, L in self.flights.values()])
        self.test_tab.applied.connect(self._test_signal_applied)
        self.setup_tab = SetupTab()
        # every tab that follows the selected flight
        self.tools = [self.filters_tab, self.autotune_tab, self.chirp_tab, self.step_tab, self.spectra_tab,
                      self.throttle_tab, self.spectrogram_tab, self.piderr_tab, self.stats_tab, self.motors_tab,
                      self.test_tab, self.setup_tab]
        self.tabs.addTab(self.log_tab, 'Log')
        # filters before PIDs: the chirp's plant is measured on the filtered gyro, so a filter changed after the tune
        # changes the plant the tune was computed on
        self.tabs.addTab(self.filters_tab, 'Filters')
        self.tabs.addTab(self.autotune_tab, 'Autotune')
        self.tabs.addTab(self.chirp_tab, 'Chirp')
        self.tabs.addTab(self.step_tab, 'Step response')
        self.tabs.addTab(self.spectra_tab, 'Spectra')
        self.tabs.addTab(self.throttle_tab, 'Freq x Throttle')
        self.tabs.addTab(self.spectrogram_tab, 'Spectrogram')
        self.tabs.addTab(self.piderr_tab, 'PID error')
        self.tabs.addTab(self.stats_tab, 'Stats')
        self.tabs.addTab(self.motors_tab, 'Motors')
        self.tabs.addTab(self.test_tab, 'Test signal')
        self.tabs.addTab(self.setup_tab, 'Setup')
        # the filter advisor in the side bar under the flights, in every tab: its Apply opens the Filters tab, an advice
        # without values the tab where it shows
        self.split.layout().addWidget(self.filters_tab.advice_card, 1)
        self._side_anim = QVariantAnimation(self)  # the list's height eased to its new size: no jump
        self._side_anim.setDuration(220)
        self._side_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._side_anim.valueChanged.connect(lambda v: self.list.setFixedHeight(int(v)))
        later = lambda *_: QTimer.singleShot(0, self._fit_side)  # noqa: E731  (once the rows have their sizes)
        self.list.model().rowsInserted.connect(later)
        self.list.model().rowsRemoved.connect(later)
        self.filters_tab.advice_shown.connect(later)
        self.filters_tab.advice_shown.connect(self._advice_to_tabs)
        self.split.installEventFilter(self)
        self.filters_tab.show_tab.connect(
            lambda name: self.tabs.setCurrentIndex(next((i for i in range(self.tabs.count())
                                                         if self.tabs.tabText(i) == name), self.tabs.currentIndex())))
        self.log_tab.trimChanged.connect(self._trim_changed)
        self.tabs.currentChanged.connect(lambda i: self._give(self.tabs.widget(i)))
        self.stack = QStackedWidget()
        self.stack.addWidget(self.tabs)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)
        cover = QStackedWidget()
        cover.addWidget(root)
        self.setCentralWidget(cover)
        readout.install(self.tabs)  # a click on any plot reads its values (Octave's datatips)
        self.big = Enlarged(cover, self.tabs)  # a double click shows it alone over the whole window
        self.tabs.currentChanged.connect(lambda _: self.big.back())
        geo = self.settings.value('geometry')
        if geo is not None:
            self.restoreGeometry(geo)
        self.load_settings()

    def start_folder(self):
        """Where the Open dialog starts: the folder logs last came from (PSuigetfile's logfileDir)."""
        return str(self.settings.value('last_folder', os.path.expanduser('~')))

    def _controls(self, page):
        """The settings a tab keeps between runs: its drop-downs, tick boxes and number boxes, in a fixed order;
        not the ones a log fills in (marked no_save)."""
        return [w for w in page.findChildren(QWidget)
                if isinstance(w, (QComboBox, QCheckBox, QAbstractSpinBox)) and not w.property('no_save')]

    def save_settings(self):
        """Every tab's settings, read back at the next start (PSsaveSettings)."""
        s = self.settings
        for i in range(self.tabs.count()):
            ws = self._controls(self.tabs.widget(i))
            s.beginGroup(self.tabs.tabText(i))
            s.remove('')
            s.setValue('count', len(ws))
            for k, w in enumerate(ws):
                s.setValue(str(k), w.currentIndex() if isinstance(w, QComboBox) else
                           int(w.isChecked()) if isinstance(w, QCheckBox) else w.value())
            s.endGroup()
        s.sync()
        self.status.setText('settings saved; they come back at the next start')

    def load_settings(self):
        s = self.settings
        for i in range(self.tabs.count()):
            ws = self._controls(self.tabs.widget(i))
            s.beginGroup(self.tabs.tabText(i))
            try:
                same = int(s.value('count', -1)) == len(ws)  # the same controls as when saved, else nothing
            except (TypeError, ValueError):
                same = False
            for k, w in enumerate(ws if same else ()):
                self._restore(w, s.value(str(k)))
            s.endGroup()

    @staticmethod
    def _restore(w, v):
        """A saved value into its control. The values are kept by their place among a tab's controls, so one saved
        by another version may not fit (a number where a list is now, an entry the list no longer has): left as
        built then. Read while the window is built, it must not raise: the program would not start again."""
        if v is None:
            return
        try:
            if isinstance(w, QComboBox):
                if 0 <= int(v) < w.count():
                    w.setCurrentIndex(int(v))
            elif isinstance(w, QCheckBox):
                w.setChecked(bool(int(v)))
            else:
                w.setValue(type(w.value())(float(v)))
        except (TypeError, ValueError):
            pass

    def save_picture(self):
        """The window as a PNG in PS_FIGS_<date>/ beside the highlighted log, numbered on (PSsaveFig); in the
        settings folder when the log's folder cannot be written."""
        day = datetime.date.today().isoformat()
        cur = self._current()
        bases = [os.path.dirname(self.flights[cur][0])] if cur is not None else []
        bases.append(os.path.join(QStandardPaths.writableLocation(QStandardPaths.ConfigLocation), 'PIDscope'))
        for base in bases:
            folder = os.path.join(base, f'PS_FIGS_{day}')
            try:
                os.makedirs(folder, exist_ok=True)
                n = 1
                while os.path.exists(os.path.join(folder, f'PS_FIGS_{day}-{n}.png')):
                    n += 1
                path = os.path.join(folder, f'PS_FIGS_{day}-{n}.png')
                if self.grab().save(path):
                    self.status.setText(f'saved {path}')
                    return path
            except OSError:
                continue
        self.status.setText('the picture could not be saved: no folder to write to')
        return None

    def _test_signal_applied(self):
        """The logs carry testSignal now: the Log tab offers it, the Spectra tab draws it if chosen."""
        self.log_tab.refresh_signals()
        if self.spectra_tab.flight is not None:
            self.spectra_tab._run()

    def open_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Open blackbox logs', self.start_folder(), LOG_FILTER)
        for p in paths:
            self.open_path(p)

    def open_path(self, path, wait=False):
        # every section read, no question asked (the Octave window's chooser was not wanted)
        self.status.setText(f'Reading {os.path.basename(path)}...')

        def load():
            flights = load_log(path)
            for L in flights:
                if has_data(L):
                    motor_line(L)  # for the Filters tab, here and not on the window's thread when it is picked
            return flights

        job = Job(load, path)
        job.signals.done.connect(self._loaded)
        if wait:
            job.run()
        else:
            self.pool.start(job)

    def closeEvent(self, ev):
        """Out of sight at once. The window stood there, not answering, until every analysis was done, the ones
        still waiting for a thread too (30 s at most), and the advisor's own pool, where a flight takes up to 48 s,
        was not looked at. What has not started is dropped; what runs is let finish before the tabs go, the engine
        ended under it (its job then fails at once)."""
        self.big.back()
        self.settings.setValue('geometry', self.saveGeometry())
        self.settings.sync()
        self.hide()
        pools = (self.pool, self.filters_tab.advice_pool)
        for pool in pools:
            pool.clear()
        from .. import plant
        plant.close_engine()
        for pool in pools:
            pool.waitForDone(30000)
        super().closeEvent(ev)

    def _loaded(self, path, flights):
        if isinstance(flights, Exception):
            self.status.setText(f'{os.path.basename(path)}: {flights}')
            return
        if not flights:
            self.status.setText(f'{os.path.basename(path)}: no flight could be read')
            return
        empty = [L.name for L in flights if not has_data(L)]  # a header-only session: nothing to look at
        hung = getattr(flights, 'gave_up', [])  # sections of a damaged log the decoder hung on
        flights = [L for L in flights if has_data(L)]
        if not flights:
            self.status.setText(f'{os.path.basename(path)}: {NO_DATA} ({", ".join(empty)})')
            return
        self.list.blockSignals(True)  # a new row's tick box is not a comparison yet
        for L in flights:
            k = self.next_k
            self.next_k += 1
            self.flights[k] = (path, L)
            it = QListWidgetItem()
            it.setData(Qt.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            it.setIcon(dot_icon(self.colour(k)))
            self.list.addItem(it)
        self._label_rows()
        self.list.blockSignals(False)
        self.stack.setCurrentWidget(self.tabs)
        self.remove_btn.setEnabled(True)
        many = len(hung) > 1
        notes = ([f'{", ".join(empty)} left out, no data'] if empty else []) + (
            [f'section{"s" * many} {", ".join(map(str, hung))} left out: the decoder gave up on '
             f'{"them" if many else "it"}, the log looks damaged'] if hung else [])
        # ArduPilot's RATE at its default 10 Hz (ATTITUDE_FAST off): a spectrum of it ends at 5 Hz
        notes += [f'{L.name} logged at {rate_text(L.lograte)}: too slow for spectra and step responses (100 Hz or '
                  f'more{"; ArduPilot: LOG_BITMASK with ATTITUDE_FAST" if L.is_ardupilot else ""})'
                  for L in flights if 0 < L.lograte < 0.1]
        self.status.setText(f'{os.path.basename(path)}: {"; ".join(notes)}' if notes else '')
        self.settings.setValue('last_folder', os.path.dirname(os.path.abspath(path)))
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(0)

    def _label_rows(self):
        """Each row's text: a name shared by two loaded logs names the folders of all rows that have it (and no
        longer once one of them is removed)."""
        for r in range(self.list.count()):
            it = self.list.item(r)
            p, L = self.flights[it.data(Qt.UserRole)]
            dur = L.tta[-1] / 1e6  # to a tenth under 10 s: a 0.2 s section read "0 s"
            it.setText(f'{self.log_name(p)}\n{L.name}  ·  {dur:.{1 if dur < 9.95 else 0}f} s  ·  '
                       f'{rate_text(L.lograte)}')

    def _current_flights(self, what, row=None):
        """The flights a removal takes, from the highlighted row (or row): 'flight' its own, 'log' every flight of
        its log, 'all' every flight."""
        it = self.list.currentItem() if row is None else self.list.item(row)
        if it is None:
            return []
        k = it.data(Qt.UserRole)
        if what == 'all':
            return list(self.flights)
        if what == 'log':
            return [j for j, (p, _) in self.flights.items() if p == self.flights[k][0]]
        return [k]

    def _flight_menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        row = self.list.row(it)
        path, L = self.flights[it.data(Qt.UserRole)]
        log = self._current_flights('log', row)
        m = QMenu(self.list)
        m.addAction(f'Remove {L.name}' if len(log) > 1 else 'Remove this flight',
                    lambda: self.remove_flights([it.data(Qt.UserRole)]))
        if len(log) > 1:
            m.addAction(f'Remove {os.path.basename(path)} ({len(log)} flights)', lambda: self.remove_flights(log))
        if len(self.flights) > 1:
            m.addAction(f'Remove all {len(self.flights)} flights', lambda: self.remove_flights(list(self.flights)))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def remove_flights(self, ks):
        """Flights off the list (their files left alone): the highlighted one's place taken by the next; the others
        keep their colours; none left, the tabs give way to a note until a log is opened."""
        ks = [k for k in ks if k in self.flights]
        if not ks:
            return
        cur = self._current()
        rows = [r for r in range(self.list.count()) if self.list.item(r).data(Qt.UserRole) in ks]
        nxt = next((self.list.item(r).data(Qt.UserRole) for r in range(rows[-1] + 1, self.list.count())), None)
        if nxt is None:
            nxt = next((self.list.item(r).data(Qt.UserRole) for r in reversed(range(rows[0]))), None)
        self.list.blockSignals(True)
        for r in reversed(rows):
            self.list.takeItem(r)
        gone = [self.flights.pop(k)[1] for k in ks]
        for k in ks:
            self.ticked.discard(k)
            self.trims.pop(k, None)
        self._label_rows()
        self.list.blockSignals(False)
        # nothing of them kept: a tab not shown since held on to its flight and what it had computed from it
        for t in self.tools:
            if hasattr(t, 'forget'):
                t.forget(gone)
        del gone
        if not self.flights:
            self.list.setCurrentRow(-1)
            self.pending.clear()
            self.filters_tab.clear_flight()
            self.log_tab.clear()
            self.stack.setCurrentWidget(self.empty)
            self.remove_btn.setEnabled(False)
            self.status.setText('')
            return
        if cur in ks:
            row = next(r for r in range(self.list.count()) if self.list.item(r).data(Qt.UserRole) == nxt)
            self.list.blockSignals(True)  # the row Qt moved to on its own may be this one already: no signal then
            self.list.setCurrentRow(row)
            self.list.blockSignals(False)
            self._select(row)  # the new highlighted flight to every tab, once
        else:
            self._show_ticks()
            self._owe('compare')

    def log_name(self, path):
        """The log's file name, with its folder when another loaded log has the same name (btfl_001.bbl from two
        sessions)."""
        base = os.path.basename(path)
        same = {os.path.dirname(p) for p, _ in self.flights.values() if os.path.basename(p) == base}
        return base if len(same) < 2 else f'{os.path.basename(os.path.dirname(path))}/{base}'

    @staticmethod
    def colour(k):
        """A flight's colour when compared: by the order it was loaded, so it never changes."""
        return theme.LOGS[k % len(theme.LOGS)]

    def _current(self):
        it = self.list.currentItem()
        return None if it is None else it.data(Qt.UserRole)

    def compare_set(self):
        """[(colour, label, Flight, trim)]: the highlighted flight first, then the ticked ones in list order."""
        cur = self._current()
        if cur is None:
            return []
        order = [cur] + [self.list.item(r).data(Qt.UserRole) for r in range(self.list.count())
                         if self.list.item(r).checkState() == Qt.Checked
                         and self.list.item(r).data(Qt.UserRole) != cur]
        out = []
        for k in order:
            path, L = self.flights[k]
            trim = self.log_tab.trim() if k == cur else self.trims.get(k) or default_trim(L)
            out.append((self.colour(k), f'{os.path.splitext(self.log_name(path))[0]} #{L.index}', L, trim))
        return out

    def _show_ticks(self):
        """The highlighted flight ticked for good (every comparison draws it), the others as the user left them: as
        many ticks as flights drawn."""
        cur = self._current()
        self.list.blockSignals(True)
        for r in range(self.list.count()):
            it = self.list.item(r)
            k = it.data(Qt.UserRole)
            if k == cur:
                it.setFlags(it.flags() & ~Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked)
            else:
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if k in self.ticked else Qt.Unchecked)
        self.list.blockSignals(False)
        self.list.viewport().update()

    def _compare_changed(self, item=None):
        if item is not None:
            k = item.data(Qt.UserRole)
            if k == self._current():  # the highlighted one stays ticked
                self._show_ticks()
                return
            (self.ticked.add if item.checkState() == Qt.Checked else self.ticked.discard)(k)
        if self._current() is not None:
            self._owe('compare')

    def _trim_changed(self, t0, t1):
        cur = self._current()
        if cur is not None:
            self.trims[cur] = (t0, t1)
            self._owe('trim')

    def _advice_to_tabs(self):
        """What the advisor found beyond its advice, where it is looked at: its prop wash numbers in the PID error tab,
        the chirp sweeps it left out shaded in the Log tab (both cleared while the flight shown has no result)."""
        res = self.filters_tab.advice_res
        self.piderr_tab.show_propwash(res)
        self.log_tab.show_chirps(self.filters_tab.flight, (res or {}).get('chirps'))

    def eventFilter(self, obj, ev):
        if obj is self.split and ev.type() == QEvent.Resize:
            self._fit_side(animate=False)  # the window resized: follow at once
        if obj is self.list and ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove_flights(self._current_flights('flight'))
            return True
        return super().eventFilter(obj, ev)

    def _fit_side(self, animate=True):
        """The flights list as tall as its flights, the filter advisor the rest of the room under them. When both
        need more, the list gets at most half (its rows scroll), less when the advice is short, so neither scrolls
        while the other has room to spare. Eased over 0.2 s."""
        room = self.split.height() - self.split.layout().spacing()
        if room <= 0:
            return
        # the rows as laid out (a name wrapped to three lines: sizeHintForRow gave one line's height)
        self.list.doItemsLayout()
        rows = sum(self.list.visualItemRect(self.list.item(i)).height() for i in range(self.list.count()))
        need = max(rows, 40) + 2 * self.list.frameWidth() + 4
        advice = self.filters_tab.advice_height()
        h = need if need + advice <= room else min(need, max(room // 2, room - advice))
        h = int(max(min(h, room - 60), 40))  # the advisor keeps its title in sight
        self._side_anim.stop()
        if animate and abs(h - self.list.height()) > 2 and self.isVisible():
            self._side_anim.setStartValue(self.list.height())
            self._side_anim.setEndValue(h)
            self._side_anim.start()
        else:
            self.list.setFixedHeight(h)

    def _select(self, row):
        if row < 0:
            return
        self.big.back()
        k = self.list.item(row).data(Qt.UserRole)
        _, L = self.flights[k]
        self._show_ticks()
        self.log_tab.set_flight(L, self.trims.get(k))
        self._owe('flight')

    def _owe(self, what):
        """Every tab is owed the change; the one shown gets it now, the others when they are shown."""
        for t in self.tools:
            self.pending.setdefault(t, set()).add(what)
        self._give(self.tabs.currentWidget())
        if what == 'flight':  # the advisor in the side bar follows the flight whatever tab is shown
            self._give(self.filters_tab)

    def _give(self, t):
        owed = self.pending.pop(t, None)
        cur = self._current()
        if not owed or cur is None:
            return
        if t is self.test_tab:
            self._give(self.filters_tab)  # the test signal runs the Filters tab's chain
        cs = self.compare_set()
        if 'flight' in owed:
            if hasattr(t, 'set_compare'):
                t.set_compare(cs, run=False)  # set_flight runs it
            t.set_flight(self.flights[cur][1], self.log_tab.trim())
            return
        if 'compare' in owed and hasattr(t, 'set_compare'):
            t.set_compare(cs, run='trim' not in owed)
        if 'trim' in owed:
            t.set_trim(*self.log_tab.trim())
