"""The window builds and every tab fills from a flight (Qt offscreen, no display needed)."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_tests_keep_off_the_users_settings(app):
    # MainWindow() keeps its last folder and window size in QSettings('PIDscope', 'pidscope-py'): every run of the
    # suite wrote the test window's into the user's file, and the program then opened logs from the repo
    import tempfile

    from PySide6.QtCore import QSettings

    path = QSettings('PIDscope', 'pidscope-py').fileName()
    assert os.path.realpath(path).startswith(os.path.realpath(tempfile.gettempdir())), path


def test_a_log_rate_under_1_khz_reads_in_hz(app):
    # an INAV log written at 31 Hz read "0 kHz" in the side bar and over the Log tab
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    a, b = chirp_flight(), chirp_flight()
    b.lograte = 1000 / 32283
    w._loaded('/logs/btfl_001.bbl', [a, b])
    assert '2 kHz' in w.list.item(0).text() and '31 Hz' in w.list.item(1).text()
    w.list.setCurrentRow(1)
    assert '31 Hz' in w.log_tab.title.text()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_a_disabled_control_looks_disabled(app):
    # the style sheet gave every text one colour: a greyed-out box (dynamic notches without FFT_FREQ) looked like
    # any other and a click did nothing, unexplained
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QCheckBox

    from pidscope.gui import theme

    theme.apply(app)

    def brightest(w):
        w.resize(w.sizeHint())
        img = w.grab().toImage()
        return max(QColor(img.pixel(x, y)).lightness() for x in range(img.width()) for y in range(img.height()))

    on, off = QCheckBox('dynamic notches'), QCheckBox('dynamic notches')
    off.setEnabled(False)
    assert brightest(off) < brightest(on) - 40


def test_the_shipped_font_is_loaded_and_used(app):
    # Inter ships with the program (Windows has no Inter: its text came out in Segoe UI, other Linux in Noto)
    from PySide6.QtGui import QFontInfo
    from PySide6.QtWidgets import QLabel

    from pidscope.gui import theme

    assert 'Inter' in theme.load_fonts()
    theme.apply(app)
    lbl = QLabel('smoothing')
    lbl.ensurePolished()
    assert QFontInfo(lbl.font()).family() == 'Inter'


def test_every_tab_fills(app):
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    L = chirp_flight()
    w._loaded('btfl_001.bbl', [L])
    for t in w.tools:
        w.tabs.setCurrentWidget(t)  # a tab is given the flight when it is shown
        t._run(wait=True)
    assert w.list.count() == 1
    assert w.autotune_tab.rep is not None and w.autotune_tab.rep['axes'][0]['result'].ok
    assert 'set p_roll' in w.autotune_tab.copy_btns['EXPERT'].toolTip()
    assert w.step_tab.res is not None and len(w.step_tab.res) == 1 and len(w.step_tab.res[0]['axes']) == 3
    # a new trim reaches every tab, each when it is shown
    w.log_tab.t0.setValue(3.0)
    w.log_tab._spin_changed()
    for t in w.tools:
        w.tabs.setCurrentWidget(t)
    assert all(t.trim[0] == 3.0 for t in w.tools)
    w.pool.waitForDone(60000)  # the new range is being measured: nothing of the last one is kept meanwhile
    app.processEvents()
    # every preset from the one measurement
    reps = w.autotune_tab.reps
    assert reps['NORMAL']['axes'][0]['id'] is reps['EXPERT']['axes'][0]['id']
    w.pool.waitForDone(60000)
    app.processEvents()  # the finished jobs' answers, before the window goes
    w.close()


def test_a_section_without_data_is_not_listed(app):
    # a header-only session (an old 4.5.0 log of 6 KB): the reader gives a flight of no samples, as Octave's would
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    empty, good = chirp_flight(), chirp_flight()
    empty.tta = empty.tta[:0]
    w._loaded('/logs/btfl_002.bbl', [empty])
    assert w.list.count() == 0 and 'no data' in w.status.text()
    w._loaded('/logs/btfl_003.bbl', [empty, good])
    assert w.list.count() == 1 and 'btfl_003' in w.list.item(0).text()
    # one frame (blackbox-library's normal.bfl) has no log rate: Autotune, Filters, Motors and Test signal failed on
    # its NaN; it has no data to look at either
    from test_io_flight import SI, bf_table

    from pidscope.io import flight

    one = flight.ready(bf_table(n=1), SI, name='normal.01.csv')
    w._loaded('/logs/normal.bfl', [one])
    assert w.list.count() == 1 and 'no data' in w.status.text()
    # frames whose time does not advance (a re-encoded upload: 95 frames in 50 us, a median step of 0): an infinite
    # log rate, and Autotune, Filters, Freq x Throttle, Motors and Test signal divided by it
    still = flight.ready(bf_table(n=95, rate_us=0), SI, name='btfl_all.bbl.01.csv')
    w._loaded('/logs/btfl_all.bbl.txt', [still])
    assert w.list.count() == 1 and 'no data' in w.status.text() and 'time' in w.status.text()
    # a section the decoder hung on (a damaged log): the others listed, the status says which and why
    from pidscope.io import Flights

    w._loaded('/logs/LOG00008.BFL', Flights([chirp_flight()], gave_up=[2]))
    assert w.list.count() == 2 and 'section 2' in w.status.text() and 'damaged' in w.status.text()
    # a section under 10 s reads to a tenth (a 0.2 s one said "0 s" beside a tab saying "this 0.2 s flight")
    short = flight.ready(bf_table(n=400, rate_us=500), SI, name='btfl_009.01.csv')  # 0.1995 s
    long_ = flight.ready(bf_table(n=40000, rate_us=500), SI, name='btfl_009.02.csv')  # 19.9995 s
    w._loaded('/logs/btfl_009.bbl', [short, long_])
    assert '·  0.2 s  ·' in w.list.item(2).text() and '·  20 s  ·' in w.list.item(3).text()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_the_highlighted_flight_is_ticked_for_good(app):
    # as many ticks as flights drawn: the highlighted one's box ticked and greyed, it cannot be cleared (one tick
    # beside it showed one tick and two flights)
    from PySide6.QtCore import Qt

    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w._loaded('/logs/btfl_001.bbl', [chirp_flight(), chirp_flight(), chirp_flight()])
    it = w.list.item

    def ticks():
        return [it(r).checkState() == Qt.Checked for r in range(3)]

    w.list.setCurrentRow(2)
    assert ticks() == [False, False, True] and not it(2).flags() & Qt.ItemIsUserCheckable
    assert it(0).flags() & Qt.ItemIsUserCheckable
    it(0).setCheckState(Qt.Checked)
    assert ticks() == [True, False, True] and len(w.compare_set()) == 2
    it(2).setCheckState(Qt.Unchecked)  # the highlighted one stays
    assert ticks() == [True, False, True] and len(w.compare_set()) == 2
    # another one highlighted: the one left goes back to its own tick, none; the new one ticked for good
    w.list.setCurrentRow(1)
    assert ticks() == [True, True, False] and len(w.compare_set()) == 2
    w.list.setCurrentRow(0)  # a ticked one highlighted, then left again: still ticked
    assert ticks() == [True, False, False] and len(w.compare_set()) == 1
    w.list.setCurrentRow(2)
    assert ticks() == [True, False, True] and len(w.compare_set()) == 2
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_logs_ticked_in_the_side_bar_are_compared(app):
    # the highlighted flight is the main one; the ticked ones are drawn with it, each in its own colour for good
    from PySide6.QtCore import Qt

    from pidscope.gui import theme
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    a, b = chirp_flight(), chirp_flight()
    b.roll_pidf = '40,50,30,35,100'
    w._loaded('/logs/btfl_001.bbl', [a])
    w._loaded('/logs/btfl_002.bbl', [b])
    ids = lambda cs: [id(c[2]) for c in cs]  # noqa: E731
    assert not w.list.item(0).flags() & Qt.ItemIsUserCheckable  # the highlighted one: ticked for good
    assert w.list.item(1).flags() & Qt.ItemIsUserCheckable
    assert ids(w.compare_set()) == [id(a)]  # nothing else ticked: the main flight alone
    w.list.item(1).setCheckState(Qt.Checked)
    cs = w.compare_set()
    assert ids(cs) == [id(a), id(b)] and [c[0] for c in cs] == [theme.LOGS[0], theme.LOGS[1]]
    w.list.setCurrentRow(1)  # b the main one now: first, but each log keeps its colour
    w.list.item(0).setCheckState(Qt.Checked)
    cs = w.compare_set()
    assert ids(cs) == [id(b), id(a)] and [c[0] for c in cs] == [theme.LOGS[1], theme.LOGS[0]]
    st = w.step_tab
    w.tabs.setCurrentWidget(st)
    st._run(wait=True)
    assert len(st.res) == 2 and all(len(r['axes']) == 3 for r in st.res)
    rows = st.cards[0].rows_text()
    assert len(rows) == 2 and '40,50,30,35,100' in rows[0] and rows[1].startswith(a.roll_pidf)
    w.list.item(0).setCheckState(Qt.Unchecked)
    w.list.item(1).setCheckState(Qt.Unchecked)
    st._run(wait=True)
    assert len(st.res) == 1
    # two logs of one name from two folders: the folder tells them apart, in the list and in the comparison
    c = chirp_flight()
    w._loaded('/logs/hover/btfl_001.bbl', [c])
    assert 'logs' in w.list.item(0).text() and 'hover' in w.list.item(2).text()
    w.list.item(2).setCheckState(Qt.Checked)
    w.list.setCurrentRow(0)
    w.list.item(1).setCheckState(Qt.Unchecked)  # b, ticked before it was highlighted: cleared now it is not
    labels = [x[1] for x in w.compare_set()]
    assert labels[0] != labels[1] and 'hover' in labels[1]
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_spectra_tab_draws_any_signal_of_every_compared_log(app):
    from PySide6.QtCore import QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui import theme
    from pidscope.gui.spectra_tab import SpectraTab

    a, b = chirp_flight(), chirp_flight()
    t = SpectraTab(QThreadPool.globalInstance())
    t.flight, t.trim = a, (1.0, a.tta[-1] / 1e6 - 1)
    t.set_compare([(theme.LOGS[0], 'a #1', a, t.trim), (theme.LOGS[1], 'b #1', b, (2.0, 10.0))], run=False)
    t._run(wait=True)
    assert [lg['label'] for lg in t.res['logs']] == ['a #1', 'b #1']
    assert all(lg['s1'][0] is not None for lg in t.res['logs'])
    assert 'gyro filters' in t.delays.text() and 'b #1' in t.delays.text()
    # every curve on screen: 2 logs x (gyro + gyro prefilt when logged) per panel
    n_full = len(t.full[0].listDataItems())
    assert n_full == sum((lg['s1'][0] is not None) + bool(lg['s2'] and lg['s2'][0] is not None)
                         for lg in t.res['logs'])
    # D-term: none on yaw
    t.sig1.setCurrentIndex([s[0] for s in spectrum.SIGNALS].index('axisD'))
    t._run(wait=True)
    assert t.res['s1'] == 'axisD' and t.res['logs'][0]['s1'][2] is None
    # amplitude: the Y range goes to the window's 0..0.5
    t.psd.setChecked(False)
    t._run(wait=True)
    assert (t.ylo.value(), t.yhi.value()) == (0.0, 0.5) and not t.res['psd']
    # an axis switched off hides its panels
    t.axes_on[1].setChecked(False)
    assert t.full[1].isHidden() and t.low[1].isHidden()
    t.axes_on[1].setChecked(True)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    import shiboken6
    shiboken6.delete(t)


def test_pid_error_and_stats_compare_logs(app):
    import numpy as np
    from PySide6.QtCore import QThreadPool

    from pidscope.core import piderr
    from pidscope.gui import theme
    from pidscope.gui.flight_tabs import PidErrorTab, StatsTab

    a, b = chirp_flight(), chirp_flight()
    b.T = dict(b.T)
    for k in range(3):
        b.T[f'piderr_{k}_'] = b.T[f'piderr_{k}_'] * 1.7  # a worse tune
    cs = [(theme.LOGS[0], 'a #1', a, (1.0, 10.0)), (theme.LOGS[1], 'b #1', b, (1.0, 10.0))]
    pool = QThreadPool.globalInstance()
    t = PidErrorTab(pool)
    t.flight, t.trim = a, (1.0, 10.0)
    t.set_compare(cs, run=False)
    t._run(wait=True)
    assert len(t.res) == 2
    da, db = t.res[0]['dist'][0], t.res[1]['dist'][0]
    assert db['sd'] > da['sd']
    # the KS p of each later log against the highlighted one, as the window prints it ("p=... *")
    p = piderr.kstest2(da['y'], db['y'])[1]
    assert f'p={p:.3g}' in t.hist[0][1].text()
    n100 = da['n']
    t.max_stick.setValue(30)  # the stick limit cuts snap moves out
    t._run(wait=True)
    assert t.res[0]['dist'][0]['n'] < n100
    s = StatsTab(pool)
    s.flight, s.trim = a, (1.0, 10.0)
    s.set_compare(cs, run=False)
    s._run(wait=True)
    # both logs on the throttle histogram (the chirp fixture logs no rcCommand, so no stick histograms)
    assert len(s.hists[3].getPlotItem().listDataItems()) == 2
    pool.waitForDone(60000)
    app.processEvents()
    import shiboken6
    shiboken6.delete(t)
    shiboken6.delete(s)
    assert np.isfinite(p)


def test_freq_x_throttle_columns(app):
    from PySide6.QtCore import QThreadPool

    from pidscope.gui import theme
    from pidscope.gui.throttle_tab import PRESETS, ThrottleTab

    import numpy as np

    a, b = chirp_flight(), chirp_flight()
    for L in (a, b):  # the chirp fixture logs no throttle; 35..45 % puts it in the maps
        L.T = dict(L.T, setpoint_3_=400 + 50 * np.sin(np.arange(len(L.tta)) / 3000))
    pool = QThreadPool.globalInstance()
    t = ThrottleTab(pool)
    cs = [(theme.LOGS[0], 'a #1', a, (1.0, 10.0)), (theme.LOGS[1], 'b #1', b, (1.0, 10.0))]
    t.set_compare(cs, run=False)
    t.set_flight(a, (1.0, 10.0))
    t._run(wait=True)
    # the window's default columns: gyro prefilt, gyro, D-term prefilt, D-term, all of the highlighted flight
    assert [c['signal'] for c in t.res['cols']] == ['gyroPrefilt', 'gyroADC', 'axisDpf', 'axisD']
    assert [c['log'] for c in t.res['cols']] == [0, 0, 0, 0]
    assert t.res['cols'][3]['axes'][2] is None  # no D-term on yaw
    assert t.heads[0].log.count() == 2 and t.heads[0].log.itemText(1).startswith('B')
    # preset 7, A|B|C|D gyro, with two flights: A, B, then B again for the columns that have no flight
    t.preset.setCurrentIndex(1 + [p[0] for p in PRESETS].index('7. A|B|C|D Gyro'))
    t._run(wait=True)
    assert [c['signal'] for c in t.res['cols']] == ['gyroADC'] * 4
    assert [c['log'] for c in t.res['cols']] == [0, 1, 1, 1]
    # <100 Hz: the band's mean and peak on the map
    t.heads[1].sub.setChecked(True)
    texts = [it.textItem.toPlainText() for it in t.maps[1][0][2] if hasattr(it, 'textItem')]
    assert any(s.startswith('mean=') and 'peak=' in s for s in texts)
    # PSD: the colour limit goes to the window's 10 dB
    t.psd.setChecked(True)
    t._run(wait=True)
    assert t.res['psd'] and t.heads[0].scale.value() == 10.0
    pool.waitForDone(60000)
    app.processEvents()
    import shiboken6
    shiboken6.delete(t)


def test_setup_tab_lists_the_headers_of_every_compared_log(app):
    from pidscope.gui import theme
    from pidscope.gui.setup_tab import SetupTab

    a, b = chirp_flight(), chirp_flight()
    b.setup_info = [(k, '99' if k == 'rollPID' else v) for k, v in a.setup_info] + [('only_b', '1')]
    t = SetupTab()
    t.flight = a
    t.set_compare([(theme.LOGS[0], 'a #1', a, (0, 1)), (theme.LOGS[1], 'b #1', b, (0, 1))])
    tree = t.tree
    assert tree.columnCount() == 3 and tree.headerItem().text(1) == 'a #1'
    n_all = len(a.setup_info) + 1
    assert t.visible_rows() == n_all
    # the facts looked for first, above the list: the fixture's 500 µs loop, its debug mode by name
    assert t.facts['Firmware'].value.text() == 'Betaflight 2026.6.2'
    assert t.facts['Loop'].value.text() == '2 kHz PID' and t.facts['Debug'].value.text() != '—'
    # the lines grouped; a differing one marked, its values in the warning colour
    it = t.row_of('rollPID')
    assert it.parent().text(0) == 'PID' and t.row_of('dterm_lpf1_static_hz').parent().text(0) == 'FILTERS'
    assert it.text(1) != '99' and it.text(2) == '99' and it.foreground(2).color().name() == theme.WARN
    assert t.row_of('pidsum_limit').foreground(2).color().name() != theme.WARN
    assert t.diff_only.text() == 'Differences  2'
    t.diff_only.setChecked(True)
    assert t.visible_rows() == 2  # rollPID and only_b
    t.show_all.setChecked(True)
    t.search.setText('rollpid')
    assert t.visible_rows() == 1
    t.search.setText('')
    t.pick_group('Filters')  # a group on the left: its lines alone
    assert t.visible_rows() == sum(k.startswith('dterm_') for k, _ in a.setup_info)
    t.pick_group(None)
    # one log: its header alone, nothing marked, nothing to show the differences of
    t.set_compare([(theme.LOGS[0], 'a #1', a, (0, 1))])
    assert tree.columnCount() == 2 and t.visible_rows() == len(a.setup_info)
    assert not t.diff_only.isEnabled() and t.row_of('rollPID').foreground(1).color().name() != theme.WARN
    import shiboken6
    shiboken6.delete(t)


def test_autotune_says_why_ordinary_flight_is_off_without_the_model(app, monkeypatch):
    # a build or install without the plant model: the source cannot be picked, the reason is on screen, and nothing
    # of a chirp result stays under the model's headline
    from PySide6.QtCore import QThreadPool

    from pidscope import plant
    from pidscope.gui.autotune_tab import AutotuneTab

    monkeypatch.setattr(plant, 'available', lambda ml_root=None: (False, 'scikit-learn is not installed'))
    L = chirp_flight()
    L.T['debug_0_'] = L.T['debug_0_'] * 0  # no chirp in this log
    t = AutotuneTab(QThreadPool.globalInstance())
    t.flight, t.trim = L, (0, L.tta[-1] / 1e6)
    t._check_model()
    t._run(wait=True)
    model_btn = [b for b in t.sources.buttons() if b.text() == 'ordinary flight'][0]
    assert t.source() == 'chirp' and not model_btn.isEnabled()
    assert 'scikit-learn' in model_btn.toolTip()
    assert 'ordinary flight' in t.lines.text() and 'scikit-learn' in t.lines.text()
    # the model asked for anyway (a source left from an earlier flight): an empty page, not the chirp's
    t._set_source('model')
    t._run(wait=True)
    assert not any(b.isEnabled() for b in t.copy_btns.values()) and all(c.note.text() == '' for c in t.cards)
    assert t.rep is None
    import shiboken6
    shiboken6.delete(t)  # a parentless tab left to the interpreter's teardown outlives the application and crashes


def test_spectrogram_tab(app):
    import numpy as np
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.spectrogram_tab import SIGNALS, SpectrogramTab

    L = chirp_flight()
    n = len(L.tta)
    for m in range(4):
        L.T[f'eRPM_{m}_'] = np.full(n, 1200.0 + 60 * m)  # 286..300 Hz on 14 poles
    t = SpectrogramTab(QThreadPool.globalInstance())
    t.flight, t.trim = L, (0, L.tta[-1] / 1e6)
    t._run(wait=True)
    assert all(ax is not None for ax in t.res['axes']) and t.res['motors'].shape[1:] == (4, 3)
    assert all(not lines for lines in t.lines)  # motor lines start off, as in the Octave window
    t.motor_mode.setCurrentIndex(2)
    assert all(len(lines) == 12 for lines in t.lines)  # 4 motors x 3 harmonics
    assert t.auto.isChecked() and t.lo.value() < t.hi.value()
    t.lo.setValue(t.lo.value() - 5)  # a limit set by hand ends auto
    assert not t.auto.isChecked()
    t.signal.setCurrentIndex([s[0] for s in SIGNALS].index('axisD'))  # starts a job in the pool as well
    t._run(wait=True)
    assert t.res['axes'][2] is None and 'no D-term' in t.plots[2].titleLabel.text
    # a job still running at exit aborts the interpreter; one done but undelivered reaches the next test's window
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()


def test_filters_tab_follows_the_header_and_the_controls(app):
    from pidscope.core import filtersim
    from pidscope.gui.filters_tab import FiltersTab

    L = chirp_flight()
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    base = filtersim.settings_from_header(L.setup_info)
    s = t.settings()
    assert s['fs'] == base['fs'] and s['gyro_lpf1'] == (base['gyro_lpf1'][0], round(base['gyro_lpf1'][1]))
    assert s['rpm_harmonics'] == base['rpm_harmonics'] and s['motors'] == base['motors']
    before = t.delay.text()
    assert 'Gyro filters' in before and 'D-term filters' in before
    assert '-0.00' not in before  # an off chain reads 0.00, not the sign of a rounding residue
    t.w['gyro_lpf1'][0].setCurrentIndex(1)  # PT1 at 60 Hz costs more delay
    t.w['gyro_lpf1'][1].setValue(60)
    assert t.delay.text() != before
    assert t.settings()['gyro_lpf1'] == (1, 60)
    t._reset()
    assert t.delay.text() == before


def test_filters_tab_draws_a_dynamic_lowpass_at_no_and_full_throttle(app):
    # Betaflight 4.1+ moves the D-term LPF 1 with the throttle (here 75..150 Hz): the tab drew the static Hz alone,
    # which the quad does not use then
    from PySide6.QtCore import Qt

    from pidscope.gui.filters_tab import FiltersTab

    def dashed(row='mag'):
        return [i for i in t.plots[('lpf', row)].listDataItems() if i.opts['pen'].style() == Qt.DashLine]

    L = chirp_flight()
    L.setup_info = [kv for kv in L.setup_info if not kv[0].startswith('dterm_l')] + [
        ('dterm_lpf1_type', '0'), ('dterm_lpf1_static_hz', '75'), ('dterm_lpf1_dyn_hz', '75,150')]
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    assert t.w['dterm_lpf1'][1].value() == 75 and t.lpf_max['dterm_lpf1'].value() == 150
    assert len(dashed()) == 1 and 'at full throttle' in t.delay.text()
    assert len(dashed('tr')) == 1  # the step response at full throttle too
    t.lpf_max['dterm_lpf1'].setValue(0)  # a static filter: one curve, one delay
    assert not dashed() and not dashed('tr') and 'full throttle' not in t.delay.text()


def test_every_lowpass_type_reads_whole(app):
    # the LPF 1 rows took a "to" box for the dynamic lowpass and their type list shrank to "biqu": the box's text
    # field, as the style sheet pads it, against the longest type
    from PySide6.QtWidgets import QStyle, QStyleOptionComboBox

    from pidscope.gui import theme
    from pidscope.gui.filters_tab import LPF_TYPES, FiltersTab

    sheet = app.styleSheet()
    app.setStyleSheet(theme.STYLE)
    t = FiltersTab()
    t.resize(1400, 900)
    t.show()
    app.processEvents()
    for key, (kind, _) in t.w.items():
        if 'lpf' in key:
            opt = QStyleOptionComboBox()
            kind.initStyleOption(opt)
            field = kind.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, kind)
            need = max(kind.fontMetrics().horizontalAdvance(s) for s in LPF_TYPES)
            assert field.width() >= need, (key, field.width(), need)
    t.close()
    app.setStyleSheet(sheet)


def test_the_test_signal_runs_a_dynamic_lowpass_on_the_logs_throttle(app):
    # the quad moved its dynamic lowpass with the throttle it logged (setpoint[3], 0..1000): so does the Test signal
    import numpy as np

    from pidscope.core import filtersim
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    L = chirp_flight()
    L.T['setpoint_3_'] = np.linspace(0, 1000, len(L.tta))
    w._loaded('/logs/btfl_001.bbl', [L])
    w.tabs.setCurrentWidget(w.filters_tab)
    w.filters_tab.w['gyro_lpf1'][0].setCurrentIndex(1)
    w.filters_tab.w['gyro_lpf1'][1].setValue(60)
    w.filters_tab.lpf_max['gyro_lpf1'].setValue(300)
    t = w.test_tab
    w.tabs.setCurrentWidget(t)
    t.apply_btn.click()
    w.pool.waitForDone(60000)  # computed in the pool, the columns given on the window's thread
    app.processEvents()
    s, fs = w.filters_tab.settings(), L.lograte * 1000
    got = L.T['testSignal_0_']
    assert np.allclose(got, filtersim.test_chain(L.T['gyroADC_0_'], s, 'gyroADC', fs, L.T['setpoint_3_'] / 1000))
    assert not np.allclose(got, filtersim.test_chain(L.T['gyroADC_0_'], s, 'gyroADC', fs))
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_a_flat_trace_keeps_a_readable_scale(app):
    # sticks centred: the setpoint stays exactly 0 through the traced second and the filters leave 1e-323 of an
    # earlier stick move; the autoscaled axis then had a tick spacing of 0 and every repaint divided by it (an INAV
    # 2.0 log, Test signal tab, source Setpoint)
    import numpy as np

    from pidscope.core import filtersim
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    L = chirp_flight()
    sp = np.zeros(len(L.tta))
    sp[:50] = 300.0
    L.T['setpoint_0_'] = sp
    w._loaded('/logs/btfl_001.bbl', [L])
    w.tabs.setCurrentWidget(w.filters_tab)
    w.filters_tab.w['gyro_lpf1'][0].setCurrentIndex(1)
    w.filters_tab.w['gyro_lpf1'][1].setValue(60)
    t = w.test_tab
    w.tabs.setCurrentWidget(t)
    t.source.setCurrentIndex([s[0] for s in filtersim.TEST_SOURCES].index('setpoint'))
    t.win.setCurrentIndex(0)
    w.pool.waitForDone(60000)
    app.processEvents()
    t.trace.grab()  # raised ZeroDivisionError from the axis; the autoscale is made on the paint
    lo, hi = t.trace.getPlotItem().vb.viewRange()[1]
    assert hi - lo >= 1, (lo, hi)
    t.source.setCurrentIndex(0)  # a live signal (the gyro) scales itself again, all of it in view
    w.pool.waitForDone(60000)
    app.processEvents()
    t.trace.grab()
    lo, hi = t.trace.getPlotItem().vb.viewRange()[1]
    y = np.concatenate([c.yData for c in t.trace.getPlotItem().listDataItems()])
    assert lo <= y.min() and hi >= y.max() and np.ptp(y) > 2
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_filters_tab_copy_cli_fourth_row_and_views(app):
    from PySide6.QtGui import QGuiApplication

    from pidscope.core import filtersim
    from pidscope.gui.filters_tab import FiltersTab

    L = chirp_flight()
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    t.w['gyro_lpf1'][0].setCurrentIndex(1)  # PT1 (the fixture's is off, which the CLI writes as 0 Hz)
    t.w['gyro_lpf1'][1].setValue(180)
    t.copy_cli.click()
    clip = QGuiApplication.clipboard().text()
    assert clip == filtersim.cli(t.settings(), base=t.base_settings) and 'set gyro_lpf1_static_hz = 180' in clip
    assert 'set simplified_gyro_filter = OFF' in clip  # changed from the log's
    st = t.view_state()
    # input, gyro, D-term; the lowpasses with the log's gyro step too, grey (its LPF 1 set above)
    assert st[('lpf', 'tr')] == 4 and st[('notch', 'tr')] == 3
    t.row4.setCurrentIndex(2)  # the signal generator: its chirp settings show
    assert t.chirp_row.isVisibleTo(t) and t.plots[('lpf', 'tr')].getPlotItem().getAxis('bottom').labelText == 's'
    t.noise.setChecked(True)
    assert t.view_state()[('lpf', 'tr')] == 6  # the noisy pair as well
    t.db.setChecked(False)
    assert t.plots[('lpf', 'mag')].getPlotItem().getAxis('left').labelText == 'gain'
    t.each.setChecked(True)  # each lowpass on its own
    n_on = sum(1 for k in ('gyro_lpf1', 'gyro_lpf2', 'dterm_lpf1', 'dterm_lpf2') if t.settings()[k][0])
    assert t.view_state()[('lpf', 'mag')] == n_on
    t.logf.setChecked(True)
    assert t.plots[('lpf', 'mag')].getPlotItem().ctrl.logXCheck.isChecked()
    import shiboken6
    shiboken6.delete(t)


def test_test_signal_tab(app):
    # the Test Signal window as a tab: a logged signal through the filters set in the Filters tab, previewed, then
    # applied to every loaded flight as testSignal, which the Log and Spectra tabs then offer
    import numpy as np

    from pidscope.core import filtersim
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    a, b = chirp_flight(), chirp_flight()
    w._loaded('/logs/btfl_001.bbl', [a])
    w._loaded('/logs/btfl_002.bbl', [b])
    w.pool.waitForDone(60000)
    app.processEvents()
    t = w.test_tab
    w.tabs.setCurrentWidget(t)
    t._run(wait=True)
    assert len(t.psd.getPlotItem().listDataItems()) == 2  # roll: before and after the filters
    assert len(t.trace.getPlotItem().listDataItems()) == 2
    t.axes_on[1].setChecked(True)
    w.pool.waitForDone(60000)
    app.processEvents()
    assert len(t.psd.getPlotItem().listDataItems()) == 4
    t.source.setCurrentIndex([k for k, _ in filtersim.TEST_SOURCES].index('axisD'))
    t.apply_btn.click()
    assert not t.apply_btn.isEnabled()  # while it runs, off the window's thread
    w.pool.waitForDone(60000)
    app.processEvents()
    assert t.apply_btn.isEnabled()
    s = w.filters_tab.settings()
    for L in (a, b):
        want = filtersim.test_chain(L.T['axisD_0_'], s, 'axisD', L.lograte * 1000)
        assert np.allclose(L.T['testSignal_0_'], want)
    assert 'Applied' in t.status.text()
    assert w.log_tab.checks['testSignal'].isEnabled()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_filters_tab_shows_the_advisor(app, monkeypatch):
    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    # every text on the card is the advisor's: the title, the bubble (its detail), the facts under the head line
    found = dict(fw='Betaflight', clean=True, hover_s=21.8, facts=['hover 21.8 s', 'motors 200 Hz'],
                 findings=[dict(check='rpm_q_raise', kind='apply', set={'rpm_filter_q': 1000},
                                title='rpm_filter_q 1000',
                                detail='rpm_filter_q 1000 (about 0.58 ms less)\nclean in hover')])
    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: found)
    L = chirp_flight()
    t = FiltersTab()  # no pool: the advisor runs in place
    t.set_flight(L, (0, 10))
    assert 'hover 21.8 s  ·  motors 200 Hz' in t.advice_text()
    assert [w.text() for w in t.advice_items] == ['<b>rpm_filter_q 1000</b>']
    assert [w.toolTip() for w in t.advice_items] == ['rpm_filter_q 1000 (about 0.58 ms less)\nclean in hover']
    # what the advisor held back as the unfiltered gyro predicts it, its line under the facts
    found = dict(found, findings=[], unfilt=dict(held_back=[
        dict(check='rpm_q_1000', text='not proposed: RPM Q 1000, the unfiltered gyro predicts -29 dB at 202 Hz')]))
    t.set_flight(chirp_flight(), (0, 10))  # another flight each time: a flight's advice is kept
    assert 'not proposed: RPM Q 1000, the unfiltered gyro predicts -29 dB at 202 Hz' in t.advice_text()
    # nothing to check in this flight: the advisor's reason
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: dict(skip='no steady hover of 3 s',
                                                                             findings=[]))
    t.set_flight(chirp_flight(), (0, 10))
    assert 'no steady hover of 3 s' in t.advice_text()
    # a check of the header alone found something in a flight skipped otherwise: the advice and the reason the
    # flight's own checks did not run (the card said "1 change to try" and nothing of the skip)
    notch = dict(check='static_notch_costly', setting='gyro_notch1_hz 115',
                 measured='gyro_notch1 115 Hz with cutoff 6 Hz: Q 0.05, 26.5 ms of delay', propose='gyro notch 1 off',
                 kind='apply', set={'gyro_notch1_hz': 0})
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: dict(skip='no steady hover of 3 s',
                                                                             findings=[notch]))
    t.set_flight(chirp_flight(), (0, 10))
    assert '1 change to try' in t.advice_text() and 'no steady hover of 3 s' in t.advice_text()
    # a flight the advisor finds nothing in
    monkeypatch.setattr(plant, 'advise',
                        lambda fl, ml_root=None, k=1, prop_in=None: dict(clean=True, hover_s=9.0, findings=[]))
    t.set_flight(chirp_flight(), (0, 10))
    assert 'nothing to change' in t.advice_text()
    # no pidscope-ml: why
    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (False, 'pidscope-ml not found at /x'))
    t.set_flight(L, (0, 10))
    assert 'pidscope-ml not found' in t.advice_text()


def test_the_advice_counts_its_changes_and_lists_the_notes_after_them(app, monkeypatch):
    # "6 changes to try" read while 3 of them were notes, nothing to apply: the changes counted alone, the notes
    # after them under a heading of their own; the chirps the advisor left out of its hover said
    from PySide6.QtWidgets import QLabel

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    def advice(check, kind, **put):
        return dict(check=check, kind=kind, title=f'{check} it', detail='m at 120 Hz', **put)

    found = dict(clean=True, hover_s=3.2, chirps=[['roll', 3.5, 25.5], ['pitch', 30.0, 52.0]], findings=[
        advice('dterm_noisy', 'note', look='throttle'), advice('rpm_q_raise', 'apply', set={'rpm_filter_q': 1000}),
        advice('dyn_notch_trim', 'apply', set={'dyn_notch_count': 1})])
    monkeypatch.setattr(plant, 'advice_available', lambda: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, k=1, prop_in=None: found)
    t = FiltersTab()
    t.set_flight(chirp_flight(), (0, 10))
    text = t.advice_text()
    assert text.startswith('2 changes to try, one at a time')
    assert 'chirps left out: roll 3.5-25.5 s, pitch 30.0-52.0 s (shaded on the Log tab)' in text
    assert [w.text() for w in t.advice_items] == ['<b>rpm_q_raise it</b>', '<b>dyn_notch_trim it</b>',
                                                  '<b>dterm_noisy it</b>']
    heads = [r.text() if isinstance(r, QLabel) else None for r in t.advice_rows]
    assert heads == [None, None, 'Notes', None]
    # a full chirp flight (two sweeps an axis) counted, not listed: six spans wrapped over three lines of the side bar
    found = dict(found, chirps=[[a, 10.0 * i, 10.0 * i + 9] for i, a in enumerate(['roll', 'pitch', 'yaw'] * 2)])
    t.set_flight(chirp_flight(), (0, 10))
    assert '6 chirp sweeps left out (roll, pitch, yaw), shaded on the Log tab' in t.advice_text()
    found = dict(found, chirps=None, findings=[advice('dterm_noisy', 'note')])
    t.set_flight(chirp_flight(), (0, 10))
    assert t.advice_text().startswith('No change to try: 1 note to check') and 'chirps' not in t.advice_text()


def test_the_advisors_prop_wash_and_chirps_in_the_pid_error_and_log_tabs(app, tmp_path, monkeypatch):
    # the advisor's prop wash numbers where its advice points (PID error), the chirp sweeps it left out of its
    # hover shaded on their axis in the Log tab; another flight's advice replaces them
    import pyqtgraph as pg
    from PySide6.QtCore import QSettings

    from pidscope import plant
    from pidscope.gui.main_window import MainWindow

    pw = dict(s=4.2, text='Prop wash (4.2 s after throttle drops): roll 3.1 deg/s against 1.2 in hover, peak 45 Hz',
              axes=dict(roll=dict(rms=3.1, hover_rms=1.2, peak_hz=45.0)))
    found = dict(clean=True, hover_s=3.2, propwash=pw, chirps=[['roll', 3.5, 25.5], ['yaw', 30.0, 40.0]], findings=[
        dict(check='propwash', kind='apply', title='simplified_master_multiplier 120', detail='m',
             set={'simplified_master_multiplier': 120})])
    monkeypatch.setattr(plant, 'advice_available', lambda: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, k=1, prop_in=None: found)
    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))

    def settle():
        for _ in range(3):
            w.filters_tab.advice_pool.waitForDone(60000)
            w.pool.waitForDone(60000)
            app.processEvents()

    def shaded():
        return [[it.getRegion() for it in p.items if isinstance(it, pg.LinearRegionItem) and not it.movable]
                for p in w.log_tab.plots]

    w._loaded('btfl_001.bbl', [chirp_flight()])
    settle()
    assert w.piderr_tab.propwash.text() == pw['text'] and w.piderr_tab.propwash.isVisibleTo(w.piderr_tab)
    assert shaded() == [[(3.5, 25.5)], [], [(30.0, 40.0)], []]
    found = dict(clean=True, hover_s=9.0, propwash=None, findings=[])  # none (a skipped flight): the line hidden
    w._loaded('btfl_002.bbl', [chirp_flight()])
    w.list.setCurrentRow(1)
    settle()
    assert not w.piderr_tab.propwash.isVisibleTo(w.piderr_tab) and shaded() == [[], [], [], []]
    w.close()


def test_an_advice_applied_in_the_filters_tab(app, monkeypatch):
    # Apply beside an advice sets the simulator, so its curves and delay change with the log's own
    # chain left grey behind them; Copy CLI then writes it with the slider off; an advice without a number has none
    from PySide6.QtGui import QGuiApplication

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    found = dict(clean=True, hover_s=21.6, motor_hz=dict(median=238.0, low=188.0, low_throttle=[140.0, 143.0, 145.0,
                                                                                               150.0]), findings=[
        dict(check='gyro_lpf1_off', kind='apply', title='gyro lowpass 1 off', detail='clean in hover',
             set={'gyro_lpf1_static_hz': 0, 'gyro_lpf1_dyn_min_hz': 0}),
        dict(check='rpm_min_raise', kind='apply', title='rpm_filter_min_hz 165',
             detail='first harmonic down to 188 Hz in hover, 144 Hz at low throttle', set={'rpm_filter_min_hz': 165}),
        dict(check='dterm_noisy', kind='note', title='D-term floor high', detail='D-term floor -15 dB above 100 Hz',
             look='throttle'),
        dict(check='poles', kind='apply', title='motor_poles 12', detail='m', set={'motor_poles': 12}),
        dict(check='gyro_peak', kind='note', title='gyro peak at 224 Hz', detail='m', held='gyro_turned',
             look='setup', held_text='on hold until fixed: gyro turned (above)')])
    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: found)
    L = chirp_flight()
    L.setup_info = L.setup_info + [('gyro_lpf1_type', '0'), ('gyro_lpf1_static_hz', '250'), ('gyro_lpf2_type', '0'),
                                   ('gyro_lpf2_static_hz', '500')]
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    buttons = t.apply_buttons
    # every advice with values applies the same way, a short title each in the side bar (the whole on a hover)
    assert [b.text() for b in buttons] == ['Apply', 'Apply', 'Apply']
    # a note opens the tab where it shows; one held until another advice is done says so, in grey, and has no button
    # (its "Setup ›" opened 183 parameters and said nothing of what it waited for)
    from PySide6.QtWidgets import QLabel, QPushButton
    tabs = [b for r in t.advice_rows for b in r.findChildren(QPushButton) if b not in buttons]
    assert [b.text() for b in tabs] == ['Freq x Throttle ›']
    held = t.advice_rows[-1]
    assert [w.text() for w in held.findChildren(QLabel)][1:] == ['on hold until fixed: gyro turned (above)']
    assert held.findChildren(QPushButton) == []
    opened = []
    t.show_tab.connect(opened.append)
    tabs[0].click()
    assert opened == ['Freq x Throttle']
    assert [w.text() for w in t.advice_items][:2] == ['<b>gyro lowpass 1 off</b>', '<b>rpm_filter_min_hz 165</b>']
    assert 'D-term floor -15 dB' in t.advice_items[3].toolTip()  # the notes after the three changes
    drawn, steps = t.view_state()[('lpf', 'mag')], t.view_state()[('lpf', 'tr')]
    before = t.delay.text()
    buttons[0].click()
    assert t.settings()['gyro_lpf1'] == (0, 0) and not buttons[0].isEnabled()
    assert t.delay.text() != before and '(log ' in t.delay.text()
    assert t.view_state()[('lpf', 'mag')] == drawn + 1  # the log's gyro chain, grey; the D-term's is the same
    assert t.view_state()[('lpf', 'tr')] == steps + 1  # and its step, where the delay shows best
    # the RPM minimum raised: the motor line stays, the grey chain what was shown (moved with the advice it was the
    # log at a line never shown), the 200 Hz notch faded, 35 Hz over the new minimum. The line typed at the
    # low-throttle end shows the whole of it, the grey chain following the line: where the motors run, no filter
    def gyro():
        txt = t.delay.text()
        return float(txt.split('Gyro filters ')[1].split(' ms')[0]), float(txt.split('(log ')[1].split(')')[0])

    a, log_a = gyro()
    marked = lambda: [w for w in t._fields() if w.property('changed')]  # noqa: E731
    assert marked() == [t.w['gyro_lpf1'][0], t.w['gyro_lpf1'][1]]  # what Apply changed stands out
    buttons[1].click()
    s = t.settings()
    assert s['rpm_min'] == 165 and s['rpm_base'] == 200 and t.rpm_min in marked()
    b, log_b = gyro()
    assert log_b == log_a and b < a - 0.1
    t.rpm_base.setValue(144)
    c, log_c = gyro()
    assert log_c - c > (log_b - b) + 0.3  # at 144 Hz the log's notch is there, the advice's gone
    buttons[2].click()
    t.copy_cli.click()
    clip = QGuiApplication.clipboard().text().split('\n')
    assert clip.index('set simplified_gyro_filter = OFF') < clip.index('set gyro_lpf1_static_hz = 0')
    assert 'set rpm_filter_min_hz = 165' in clip and 'set motor_poles = 12' in clip
    # the advice asked again (other props): what is in the fields shows applied, not "Apply" over it
    t._set_advice('again', found['findings'])
    buttons = t.apply_buttons
    assert [b.text() for b in buttons] == ['Applied', 'Applied', 'Applied']
    t.rpm_min.setValue(150)  # one changed by hand: its advice can be applied again
    assert [b.text() for b in buttons] == ['Applied', 'Apply', 'Applied'] and buttons[1].isEnabled()
    t.reset_btn.click()  # back to the log: every advice can be applied again
    assert t.settings()['gyro_lpf1'] == (1, 250) and all(b.isEnabled() for b in buttons) and not marked()
    assert [b.text() for b in buttons] == ['Apply', 'Apply', 'Apply']
    assert t.view_state()[('lpf', 'mag')] == drawn and '(log ' not in t.delay.text()
    t.copy_cli.click()
    assert 'rpm_filter_min_hz' not in QGuiApplication.clipboard().text()
    notches = t.view_state()[('notch', 'mag')]
    t.rpm_base.setValue(144)  # the motor line alone: the log's filters still, no grey chain
    assert '(log ' not in t.delay.text() and t.view_state()[('notch', 'mag')] == notches


def test_the_advisors_other_settings_are_fields_that_turn_yellow(app, monkeypatch):
    # the engine's Apply sets the PID master (prop wash), bidirectional DShot, the RPM weights and the blackbox's
    # fields left out: a field each, nothing only in Copy CLI; a note (kind) opens its tab
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QPushButton

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    def advice(check, kind, propose, **put):
        return dict(check=check, kind=kind, title=propose, detail='m', **put)

    found = dict(clean=True, hover_s=20.0, advisor_version='1.0.0', findings=[
        advice('rpm_off', 'apply', 'dshot_bidir ON (bidirectional DShot)', set={'dshot_bidir': 'ON'}),
        advice('log_rate_drop', 'apply', 'blackbox_disable_acc ON, blackbox_disable_gps ON (fewer fields)',
               set={'blackbox_disable_acc': 'ON', 'blackbox_disable_gps': 'ON'}),
        advice('rpm_weights_trim', 'apply', 'rpm_filter_weights 100,100,50 (less delay)',
               set={'rpm_filter_weights': '100,100,50'}),
        advice('propwash', 'apply', 'simplified_master_multiplier 120 (master 1.0 -> 1.2)',
               set={'simplified_master_multiplier': 120}),
        advice('propwash', 'note', 'less filter delay first', look='pid_error')])
    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: found)
    L = chirp_flight()  # Betaflight 2026.6.2
    L.setup_info = L.setup_info + [('dshot_bidir', '0'), ('fields_disabled_mask', '0'), ('simplified_pids_mode', '2'),
                                   ('simplified_master_multiplier', '100'), ('rpm_filter_weights', '100,100,100')]
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    buttons = t.apply_buttons
    assert [b.text() for b in buttons] == ['Apply'] * 4
    assert [b.text() for r in t.advice_rows for b in r.findChildren(QPushButton) if b not in buttons] == ['PID error ›']
    fields = (t.master, t.dshot_bidir, t.bb_off, t.rpm_weights)
    assert all(w.isEnabled() and not w.property('changed') for w in fields)
    assert (t.master.value(), t.dshot_bidir.isChecked(), t.bb_off.text(), t.rpm_weights.text()) == (
        1.0, False, 'none', '100,100,100')
    notches = t.view_state()[('notch', 'mag')]
    for b in buttons:
        b.click()
    assert (t.master.value(), t.dshot_bidir.isChecked(), t.bb_off.text(), t.rpm_weights.text()) == (
        1.2, True, 'acc, gps', '100,100,50')
    assert all(w.property('changed') for w in fields) and t.extra == {}
    assert [b.text() for b in buttons] == ['Applied'] * 4
    assert t.view_state()[('notch', 'mag')] != notches  # the RPM notches simulated once the motors report RPM
    t.copy_cli.click()
    text = QGuiApplication.clipboard().text()
    assert 'set simplified_master_multiplier = 120\nsimplified_tuning apply' in text
    for line in ('set dshot_bidir = ON', 'set blackbox_disable_acc = ON', 'set rpm_filter_weights = 100,100,50'):
        assert line in text, line
    # a tick taken off by hand: that advice can be applied again
    gps = [t.bb_off.model().item(i).text() for i in range(t.bb_off.count())].index('gps')
    t.bb_off._click(t.bb_off.model().index(gps, 0))
    assert t.bb_off.text() == 'acc' and buttons[1].text() == 'Apply' and t.bb_off.property('changed')
    # a header without them (an older release): the fields greyed, nothing to write
    t.set_flight(chirp_flight(), (0, 10))
    assert not any(w.isEnabled() for w in fields)


def test_the_simulator_takes_the_pid_loop_dynamic_notch_and_motor_line_from_the_log(app, monkeypatch):
    # a 2 kHz PID loop's D-term filters were drawn at the gyro's 8 kHz, the dynamic notch was left out (an advice to
    # set one had nothing to apply to), and the motor line was 200 Hz for every quad
    import numpy as np

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    found = dict(clean=True, findings=[
        dict(check='gyro_peak', measured='filtered gyro -20 dB at 180 Hz',
             propose='dyn_notch_min_hz 165, 2 notches', set={'dyn_notch_count': 2, 'dyn_notch_min_hz': 165,
                                                            'dyn_notch_max_hz': 600, 'dyn_notch_q': 300})])
    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', lambda fl, ml_root=None, k=1, prop_in=None: found)
    L = chirp_flight()
    L.setup_info = L.setup_info + [('pid_process_denom', '4'), ('dyn_notch_count', '0'), ('dyn_notch_q', '300'),
                                   ('dyn_notch_min_hz', '100'), ('dyn_notch_max_hz', '600')]
    n = len(L.tta)
    ground = n // 10  # idling on the ground first: the motors at their floor, not the air
    for m in range(4):
        L.T[f'motor_{m}_'] = np.r_[np.full(ground, 4.0), np.full(n - ground, 50.0)]
        # x 100 / 7 pole pairs / 60: 714 Hz the median in the air
        L.T[f'eRPM_{m}_'] = np.r_[np.full(ground, 500.0), np.linspace(1500.0, 4500.0, n - ground)]
    L.T['setpoint_3_'] = np.full(n, 500.0)
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    s = t.settings()
    assert (s['pid_denom'], s['dyn_count'], s['dyn_min'], s['rpm_base']) == (4, 0, 100, 714)
    # the low end, each motor's 5th percentile (1650 eRPM): the notches there too, where an RPM minimum acts
    assert s['rpm_low'] == 393 and 'Gyro at low throttle (393 Hz)' in t.delay.text()
    # the delays a line each, the legend on its own, nothing wrapped (wrapped beside the legend they broke mid-word);
    # the low-throttle notches dashed and dim (in full colour every notch doubled, the column read four lines a curve)
    assert not t.delay.wordWrap() and t.delay.text().count('<br>') == 2 and 'notches at low throttle' in t.key.text()
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor

    from pidscope.gui import theme

    pens = [it.opts['pen'] for it in t.plots[('notch', 'mag')].getPlotItem().listDataItems()]
    dashed = [p for p in pens if p.style() == Qt.DashLine]
    gyro = QColor(theme.GYRO)
    assert len(dashed) == 1 and dashed[0].color().value() < gyro.value() / 2
    # 2026.6.2 on a 2 kHz PID loop (this log's 2 kHz gyro, pid_process_denom 1): a dynamic notch set does not run,
    # and the header says so
    t.dyn_count.setValue(1)
    t.pid_denom.setValue(1)
    assert 'dynamic notch is not running' in t.delay.text()
    t.pid_denom.setValue(2)
    assert 'dynamic notch is not running' not in t.delay.text()
    t.reset_btn.click()
    before = t.delay.text()
    t.apply_buttons[0].click()  # two dynamic notches from 165 Hz: the motor line over the range, they sit at 165
    s = t.settings()
    assert (s['dyn_count'], s['dyn_min'], s['dyn_max'], s['dyn_q']) == (2, 165, 600, 300)
    assert t.delay.text() != before and '(log ' in t.delay.text()
    # Copy CLI in the log's release names: a 4.2 quad sets two notches by dyn_notch_width_percent
    from PySide6.QtGui import QGuiApplication

    L.setup_info = L.setup_info + [('Firmware revision', 'Betaflight 4.2.9 (a62b4ed) STM32F7X2')]
    t.copy_cli.click()
    clip = QGuiApplication.clipboard().text().split('\n')
    assert 'set dyn_notch_width_percent = 8' in clip and 'set dyn_notch_min_hz = 165' in clip
    assert not [x for x in clip if 'dyn_notch_count' in x or 'gyro_lpf1' in x or 'simplified' in x]


def test_the_advisor_does_not_hold_up_the_other_tabs(app, monkeypatch):
    # the advisor on the unfiltered gyro took 48 s on LOG001; on the window's two analysis threads, one advice a flight
    # clicked in the Filters tab, the Step response of five flights (1.7 s) waited behind them
    import threading

    from PySide6.QtCore import QThreadPool

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab
    from pidscope.gui.worker import Job

    gate, calls = threading.Event(), []

    def slow(fl, ml_root=None, k=1, prop_in=None):
        calls.append(fl)
        gate.wait(10)  # held until the other tab's job has run
        return dict(findings=[], hover_s=1.0, facts=['hover 1 s'])

    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', slow)
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    t = FiltersTab(pool)
    L = chirp_flight()
    t.set_flight(L, (0, 10))
    ran = threading.Event()
    pool.start(Job(ran.set))
    try:
        assert ran.wait(5), 'an analysis queued behind the advisor'
    finally:
        gate.set()
    t.advice_pool.waitForDone(10000)
    app.processEvents()
    assert 'hover 1 s' in t.advice_text()
    # a flight advised once is not advised again when it comes back
    t.set_flight(chirp_flight(), (0, 10))
    t.advice_pool.waitForDone(10000)
    app.processEvents()
    t.set_flight(L, (0, 10))
    app.processEvents()
    assert len(calls) == 2 and 'hover 1 s' in t.advice_text()
    pool.waitForDone(10000)


def test_the_filter_slider_is_a_switch_that_sets_the_lowpasses(app):
    # a drop-down list for ON/OFF showed half its second item, and what an advice switched could not be switched by
    # hand. ON sets the chain's lowpasses as the configurator's slider does, a lowpass changed turns it OFF
    from pidscope.gui.filters_tab import FiltersTab, Switch

    L = chirp_flight()
    L.setup_info = L.setup_info + [('gyro_lpf2_type', '0'), ('gyro_lpf2_static_hz', '400'),
                                   ('simplified_gyro_filter', '0'), ('simplified_gyro_filter_multiplier', '150')]
    t = FiltersTab()
    t.set_flight(L, (0, 10))
    assert isinstance(t.slider_gyro, Switch) and not t.slider_gyro.isChecked()
    assert not t.slider_dterm.isEnabled()  # no simplified_dterm_filter in the header
    t.slider_gyro.click()
    assert t.settings()['gyro_lpf2'] == (1, 750) and t.slider_gyro.property('changed')  # 500 x 150 %
    assert 'set simplified_gyro_filter = ON' in filtersim_cli(t)
    t.w['gyro_lpf2'][1].setValue(600)
    assert not t.slider_gyro.isChecked()  # ON would put 750 back


def filtersim_cli(t):
    from pidscope.core import filtersim
    return filtersim.cli(t.settings(), base=t.base_settings).split('\n')


def test_autotune_goes_to_the_ordinary_flight_when_the_chirp_gives_no_axis(app, monkeypatch):
    # a log without a chirp, or with one that cannot be measured, goes to the ordinary flight at once
    # (only "No chirp" on every axis did: a chirp of no length stayed on "NO AXIS COULD BE MEASURED"), and says why
    import numpy as np
    from PySide6.QtCore import QThreadPool

    from pidscope import plant
    from pidscope.autotune import report
    from pidscope.gui.autotune_tab import AutotuneTab

    monkeypatch.setattr(plant, 'available', lambda ml_root=None: (True, ''))
    real = report.build

    def chirp_failing(L, sel, preset):
        rep = real(L, sel, preset)
        for a in rep['axes']:
            a['gateOk'], a['msg'] = False, 'The PID sum saturated for 40.0% of the run'
        return rep

    def from_model(L, preset):  # the chirp's own plant, as the model's would come, with its tune rule
        rep = real(L, np.ones(len(L.tta), bool), preset)
        rep['source'] = 'model'
        for a in rep['axes']:
            a['spec'] = dict(a.get('spec') or {}, tune_pm_margin_deg=7)
        return rep

    monkeypatch.setattr(report, 'build', chirp_failing)
    monkeypatch.setattr(report, 'build_plant', from_model)
    L = chirp_flight()
    t = AutotuneTab(QThreadPool.globalInstance())
    t.flight, t.trim = L, (0, L.tta[-1] / 1e6)
    t._check_model()
    t._run(wait=True)
    assert t.source() == 'model' and t.rep['source'] == 'model'
    assert 'the chirp gave no axis (The PID sum saturated for 40.0% of the run)' in t.lines.text()
    # the margin over each preset as the model's plants carry it, not a number of the window's own
    assert t.pm_lbl.text() == "the targets include the estimate's 7° over each preset"
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()


def test_the_prop_size_is_asked_once_a_craft_and_given_to_the_advisor(app, monkeypatch, tmp_path):
    # no log has the prop size and the advisor needs it: picked beside the advice's title, kept for the craft by its
    # name (the next log of it starts with it), the advice asked again with it
    from PySide6.QtCore import QSettings

    from pidscope import plant
    from pidscope.gui.filters_tab import FiltersTab

    asked = []

    def advise(fl, ml_root=None, k=1, prop_in=None):
        asked.append(prop_in)
        craft = ({'class': 'mid', 'prop_in': prop_in, 'from': 'pilot'} if prop_in else
                 {'class': None, 'prop_in': None, 'from': 'unknown'})
        return dict(clean=True, hover_s=9.0, findings=[], craft=craft,
                    facts=[] if prop_in else ['size unknown: pick the props above'])

    monkeypatch.setattr(plant, 'advice_available', lambda ml_root=None: (True, ''))
    monkeypatch.setattr(plant, 'advise', advise)
    store = QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat)
    L = chirp_flight()
    L.setup_info = L.setup_info + [('Craft name', 'apex5')]
    t = FiltersTab()
    t.prop_store = store
    t.set_flight(L, (0, 10))
    t._advise(wait=True)
    assert asked[-1] is None and t.props.currentText() == '?' and 'pick the props' in t.advice_text()
    t.props.setCurrentText('5"')
    t._advise(wait=True)
    assert asked[-1] == 5.0 and store.value('props/apex5') == '5'
    t2 = FiltersTab()  # the next log of the craft
    t2.prop_store = store
    L2 = chirp_flight()
    L2.setup_info = L2.setup_info + [('Craft name', 'apex5')]
    t2.set_flight(L2, (0, 10))
    t2._advise(wait=True)
    assert t2.props.currentText() == '5"' and asked[-1] == 5.0
    # a whoop is named by its frame (65, 75, 85 mm), not its props: one choice, the advisor's small class as 1.6
    # inches did; 1.6 kept from before is that whoop
    items = [t2.props.itemText(i) for i in range(t2.props.count())]
    assert items[:3] == ['?', 'whoop', '2"'] and '1.6"' not in items
    t2.props.setCurrentText('whoop')
    t2._advise(wait=True)
    assert asked[-1] == 1.6 and store.value('props/apex5') == 'whoop'
    store.setValue('props/apex5', '1.6')
    L3 = chirp_flight()  # a flight not advised yet (one advised keeps its advice)
    L3.setup_info = L3.setup_info + [('Craft name', 'apex5')]
    t2.set_flight(L3, (0, 10))
    t2._advise(wait=True)
    assert t2.props.currentText() == 'whoop' and asked[-1] == 1.6


def test_a_plot_zoomed_in_zooms_out_again_after_the_linked_time_moved(app):
    # the Log tab's roll plot, zoomed in, could not be zoomed out once the time (linked between the
    # plots) had moved on another plot: the home both axes shared was taken again from the zoomed-in view
    import numpy as np
    import pyqtgraph as pg
    from PySide6.QtCore import QPointF

    from pidscope.gui.flight_tabs import set_up_view

    class Wheel:
        def __init__(self, d):
            self.d = d

        def delta(self):
            return self.d

        def pos(self):
            return QPointF(50, 50)

        def accept(self):
            pass

        def ignore(self):
            pass

    w = pg.GraphicsLayoutWidget()
    a, b = w.addPlot(row=0, col=0), w.addPlot(row=1, col=0)
    b.setXLink(a)
    t = np.linspace(0, 100, 2000)
    for p in (a, b):
        set_up_view(p)
        p.plot(t, 300 * np.sin(t))
        p.setYRange(-500, 500, padding=0)
    a.setXRange(0, 100, padding=0)
    w.resize(600, 600)
    w.show()
    app.processEvents()
    a.vb.wheelEvent(Wheel(480))  # roll zoomed in
    zoomed = a.vb.viewRange()[1]
    assert zoomed[1] - zoomed[0] < 500
    b.vb.wheelEvent(Wheel(240))  # the time moved on another plot
    for _ in range(10):
        a.vb.wheelEvent(Wheel(-480))  # roll zoomed out again: back to the range drawn, no further
    assert np.allclose(a.vb.viewRange()[1], [-500, 500])
    w.close()


def test_a_yellow_drop_down_list_opens_as_tall_as_its_items(app):
    # Qt takes a drop-down list's top and bottom margin from the box's own padding: the yellow outline's padding at
    # 0 px made the list 2 px short of its items, a scroll arrow over the last (the five filter types to scroll)
    import shiboken6

    from pidscope.gui.filters_tab import FiltersTab

    t = FiltersTab()
    t.resize(1400, 900)
    t.show()
    t.set_flight(chirp_flight(), (0, 10))
    app.processEvents()
    c = t.w['gyro_lpf2'][0]
    rows = sum(c.view().sizeHintForRow(i) for i in range(c.count()))
    shown = []
    for _ in range(2):  # as the log has it, then changed (yellow)
        c.showPopup()
        app.processEvents()
        shown.append((bool(c.property('changed')), c.height(), c.view().window().height(),
                      c.view().viewport().height(), c.view().verticalScrollBar().maximum()))
        c.hidePopup()
        app.processEvents()
        c.setCurrentIndex((c.currentIndex() + 1) % c.count())
        app.processEvents()
    (was, h, box, vp, scroll), (now, h2, box2, vp2, scroll2) = shown
    assert not was and now  # the second yellow
    assert vp == vp2 == rows and scroll == scroll2 == 0 and box2 == box
    assert h2 == h  # the box no taller for its wider outline
    shiboken6.delete(t)


def test_the_logs_own_chains_show_in_their_own_colours(app):
    # the log's chain behind one changed here was one grey for the gyro and the D-term: with both changed, two grey
    # lines told apart only by their shape. Each is now its chain's colour, faint and wide
    from pidscope.gui import theme
    from pidscope.gui.filters_tab import LOG_WIDTH, FiltersTab, log_faint

    L = chirp_flight()
    L.setup_info = L.setup_info + [('gyro_lpf1_type', '0'), ('gyro_lpf1_static_hz', '250'), ('dterm_lpf1_type', '2'),
                                   ('dterm_lpf1_static_hz', '100')]
    t = FiltersTab()
    t.set_flight(L, (0, 10))

    def faint():
        pens = [it.opts['pen'] for it in t.plots[('lpf', 'mag')].listDataItems()]
        return sorted(p.color().name() for p in pens if p.widthF() == LOG_WIDTH)

    assert faint() == []
    t.w['gyro_lpf1'][1].setValue(400)
    assert faint() == [log_faint(theme.GYRO)]
    t.w['dterm_lpf1'][1].setValue(150)
    assert faint() == sorted([log_faint(theme.GYRO), log_faint(theme.DTERM)])
    assert t.key.text().endswith('&nbsp;the log')


def test_a_filters_field_draws_the_hidden_test_signal_once_it_is_shown(app):
    # every Filters field stepped drew the Test signal tab too, shown or not: ~15 ms of the 50 a step may take
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w._loaded('/logs/btfl_001.bbl', [chirp_flight()])
    w.pool.waitForDone(60000)
    app.processEvents()
    w.show()
    t = w.test_tab
    w.tabs.setCurrentWidget(t)
    app.processEvents()
    runs = []
    t._run = lambda *a, **k: runs.append(1)
    w.tabs.setCurrentWidget(w.filters_tab)
    app.processEvents()
    for hz in (120, 130, 140):
        w.filters_tab.w['dterm_lpf1'][1].setValue(hz)
    assert runs == [] and t.stale
    w.tabs.setCurrentWidget(t)
    app.processEvents()
    assert runs == [1]
    w.filters_tab.w['dterm_lpf1'][1].setValue(150)  # shown: drawn at once
    assert runs == [1, 1]
    w.close()


def test_flights_are_removed_from_the_list(app, tmp_path):
    # a log once opened stayed in the list for good: the highlighted flight, its whole log or every flight removed
    # (the files left alone); the others keep their colours, the next flight takes the highlighted one's place, and
    # with none left the tabs give way to a note until a log is opened again
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    a1, a2, b, c = chirp_flight(), chirp_flight(), chirp_flight(), chirp_flight()
    w._loaded('/one/btfl_001.bbl', [a1, a2])
    w._loaded('/two/btfl_001.bbl', [b])
    w._loaded('/two/btfl_002.bbl', [c])
    w.pool.waitForDone(60000)
    app.processEvents()

    def rows():
        return [w.list.item(r).data(Qt.UserRole) for r in range(w.list.count())]

    assert rows() == [0, 1, 2, 3] and w.list.item(2).text().startswith('two/btfl_001.bbl')
    w.list.setCurrentRow(1)
    w.list.item(2).setCheckState(Qt.Checked)  # b compared
    icon_b = w.list.item(2).icon().cacheKey()
    w.remove_flights(w._current_flights('flight'))  # a2, highlighted: the next one (b) takes its place
    assert rows() == [0, 2, 3] and w._current() == 2 and w.log_tab.flight is b
    assert w.list.item(1).icon().cacheKey() == icon_b  # b keeps its colour
    w.remove_flights(w._current_flights('log', 0))  # the rest of /one/btfl_001.bbl: a name no longer shared
    assert rows() == [2, 3] and w.list.item(0).text().startswith('btfl_001.bbl')
    w.list.setCurrentRow(1)
    QTest.keyClick(w.list, Qt.Key_Delete)  # the key removes the highlighted one too
    assert rows() == [2] and w._current() == 2
    w.remove_flights(w._current_flights('all'))
    assert rows() == [] and w.flights == {} and w.stack.currentWidget() is w.empty
    assert not w.remove_btn.isEnabled() and w.filters_tab.flight is None
    w._loaded('/three/btfl_003.bbl', [chirp_flight()])  # a log opened again: the tabs back, a colour of its own
    w.pool.waitForDone(60000)
    app.processEvents()
    assert rows() == [4] and w._current() == 4 and w.stack.currentWidget() is w.tabs and w.remove_btn.isEnabled()
    w.close()
