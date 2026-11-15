"""The whole window poked at as a pilot would (pidscope.gui.smoke): every tab, button, drop-down (opened, each entry
picked), check box, spin box, slider, the plots' menu and the tooltips. No Python error may surface and every text
must read against its background (contrast at least smoke.FAIL_RATIO on the rendered pixels).
PIDSCOPE_SMOKE_SHOTS=DIR keeps the screenshots; PIDSCOPE_SMOKE_LOG=LOG sweeps a real log as well."""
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


def _window(app, flights=None, log=None):
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w.resize(1600, 1000)
    w.show()
    if log:
        w.open_path(log, wait=True)
    else:
        w._loaded('btfl_001.bbl', flights)
    return w


def _check(w, shots):
    from pidscope.gui import smoke

    problems, remarks = smoke.sweep(w, shots)
    w.pool.waitForDone(120000)
    w.close()
    assert not problems, smoke.report(problems, remarks)


def test_a_tab_that_widens_the_window_is_a_problem(app):
    # a long unwrapped label (a log name with its folder) once made the window 2061 px wide on a 1600 px screen
    from PySide6.QtWidgets import QLabel

    from pidscope.gui import smoke

    w = _window(app, [chirp_flight()])
    long = QLabel('a long log name ' * 40)
    w.step_tab.layout().addWidget(long)
    w.tabs.setCurrentWidget(w.step_tab)
    found = smoke.Sweep(w).check_width()
    long.setWordWrap(True)
    fine = smoke.Sweep(w).check_width()
    w.pool.waitForDone(120000)
    app.processEvents()
    w.close()
    assert found and 'wider' in found[0]['what'] and not fine


def test_an_unreadable_table_cell_is_a_problem(app):
    from PySide6.QtGui import QBrush, QColor
    from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

    from pidscope.gui import smoke, theme

    w = _window(app, [chirp_flight()])
    tw = QTableWidget(1, 1)
    it = QTableWidgetItem('rollPID')
    it.setForeground(QBrush(QColor(theme.PANEL)))  # the table's own background
    tw.setItem(0, 0, it)
    w.step_tab.layout().addWidget(tw)
    w.tabs.setCurrentWidget(w.step_tab)
    app.processEvents()
    s = smoke.Sweep(w)
    s.where = 'Step response'
    s.check_window_text()
    w.pool.waitForDone(120000)
    app.processEvents()
    w.close()
    assert any(p['what'].startswith('table cell') and p['text'] == 'rollPID' for p in s.problems), s.problems


def test_a_lone_digit_in_a_spin_box_is_measured_whole(app):
    # the spin box's text area began 6 px in, past the start of a "1" at its left: only the glyph's coloured
    # anti-aliasing edge was measured, contrast 1.98 (the Filters tab's RPM harmonics on a log with one harmonic)
    from pidscope.gui import smoke

    w = _window(app, [chirp_flight()])
    w.tabs.setCurrentWidget(w.filters_tab)
    w.filters_tab.rpm_harm.setValue(1)
    app.processEvents()
    s = smoke.Sweep(w)
    s.where = 'Filters'
    s.check_window_text()
    w.pool.waitForDone(120000)
    app.processEvents()
    w.close()
    assert not [p for p in s.problems + s.remarks if p['what'] == 'spin box'], s.problems + s.remarks


def test_the_yaw_titles_and_the_gain_rows_read(app):
    # the four remarks every log's smoke gave: the yaw blue's titles in Step response and PID error at 4.05 against
    # the card (4.5 wanted), and Autotune's "I" row, one thin stroke in the dim colour, at 3.28
    from pidscope.gui import smoke

    w = _window(app, [chirp_flight()])
    found = []
    for t in (w.step_tab, w.piderr_tab, w.autotune_tab):
        w.tabs.setCurrentWidget(t)
        if hasattr(t, '_run'):
            t._run(wait=True)
        w.pool.waitForDone(120000)
        app.processEvents()
        s = smoke.Sweep(w)
        s.where = w.tabs.tabText(w.tabs.currentIndex())
        s.check_window_text()
        found += [p for p in s.problems + s.remarks if p['what'] == 'label']
    w.pool.waitForDone(120000)
    app.processEvents()
    w.close()
    assert not found, found


def test_smoke_on_windows_keeps_the_native_platform(app, monkeypatch, tmp_path):
    # Wine does not pass QT_QPA_PLATFORM on; the offscreen default then gave the Windows sweep a window without fonts
    import sys

    from pidscope.gui import smoke

    class WinSys:  # Windows for the smoke module alone: sys.platform itself patched made a module imported meanwhile
        platform = 'win32'  # on another thread take its Windows branch (multiprocessing.connection without
                            # PipeConnection: the next test's Log tab failed, pytest -n 8 on x2)

        def __getattr__(self, name):
            return getattr(sys, name)

    monkeypatch.delenv('QT_QPA_PLATFORM', raising=False)
    monkeypatch.setattr(smoke, 'sys', WinSys())
    smoke.main(str(tmp_path / 'none.bbl'))
    assert 'QT_QPA_PLATFORM' not in os.environ


def test_no_tab_outgrows_the_screen_with_wider_fonts(app):
    # Wine's fonts set some text twice as wide: an unwrapped label then pushed the window to 2373 px. Here every
    # tab, filled, at 15 pt instead of 10 (a desktop at 150 %) must still fit 1600 px; at 15 pt the Log tab's
    # unwrapped title did not (1718 px).
    from pidscope.gui import smoke, theme

    w = _window(app, [chirp_flight()])
    theme.apply(app, font_pt=15)
    try:
        for t in w.tools:
            w.tabs.setCurrentWidget(t)  # given the flight when shown
            t._run(wait=True)
        w.pool.waitForDone(120000)
        app.processEvents()
        s = smoke.Sweep(w)
        problems = s.check_width()
    finally:
        theme.apply(app)
        w.pool.waitForDone(120000)
        app.processEvents()
        w.close()
    assert not problems, problems


def test_a_long_log_name_does_not_widen_the_window(app):
    # a name of no spaces (BTFL_BLACKBOX_LOG_20230809_154525_FOXEERF722V4_8K_OPTION1.01.csv) is one word to the
    # wrapping Log tab title: 616 px of it made the window 1632 px wide (5 logs of the corpus)
    from pidscope.gui import smoke

    L = chirp_flight()
    L.name = 'BTFL_BLACKBOX_LOG_20230809_154525_FOXEERF722V4_8K_OPTION1.01.csv'
    w = _window(app, [L])
    try:
        w.tabs.setCurrentWidget(w.log_tab)
        app.processEvents()
        problems = smoke.Sweep(w).check_width()
        assert 'FOXEERF722V4_8K_OPTION1' in w.log_tab.title.text().replace(chr(0x200B), '')
    finally:
        w.pool.waitForDone(120000)
        app.processEvents()
        w.close()
    assert not problems, problems


def test_every_control_works_and_reads(app):
    shots = os.environ.get('PIDSCOPE_SMOKE_SHOTS')
    _check(_window(app, [chirp_flight()]), shots and os.path.join(shots, 'fixture'))


@pytest.mark.skipif(not os.environ.get('PIDSCOPE_SMOKE_LOG'), reason='PIDSCOPE_SMOKE_LOG not set')
def test_a_real_log(app):
    shots = os.environ.get('PIDSCOPE_SMOKE_SHOTS')
    _check(_window(app, log=os.environ['PIDSCOPE_SMOKE_LOG']), shots and os.path.join(shots, 'log'))


def test_a_tooltip_is_not_text_of_the_window(app):
    # a tooltip's label (QTipLabel) is a window of its own, a child of the button it tells about: the window's grab
    # does not hold it, and it read as text on the window's background (contrast 1.0: the Autotune tab's Copy CLI
    # tips in every offscreen sweep); check_tooltip judges it on its own grab
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

    from pidscope.gui.smoke import Sweep

    w = QWidget()
    b = QPushButton('copy')
    QVBoxLayout(w).addWidget(b)
    w.resize(600, 400)
    w.show()
    tip = QLabel('# PIDscope autotune: phase margin target 65 deg', b, Qt.ToolTip)
    tip.move(w.mapToGlobal(QPoint(20, 20)))
    tip.show()
    app.processEvents()
    s = Sweep(w)
    s.check_window_text()
    tip.close()
    w.close()
    assert not [p for p in s.problems if 'PIDscope autotune' in p.get('text', '')], s.problems
