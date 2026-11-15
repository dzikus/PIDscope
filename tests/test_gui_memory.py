"""A flight removed from the list is let go of: a 4 min flight's columns are 240 MB, and it stayed in memory for as
long as the program ran, held by every tab that had shown it or compared it, by what they had computed from it and
by the jobs that had."""
import gc
import os
import weakref

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _settle(app, w):
    for _ in range(3):
        w.pool.waitForDone(60000)
        w.filters_tab.advice_pool.waitForDone(60000)
        app.processEvents()


def test_a_flight_removed_is_let_go(app, tmp_path):
    from PySide6.QtCore import QSettings, Qt

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.resize(1600, 1000)
    w.show()
    w._loaded('/one/btfl_001.bbl', [chirp_flight()])
    w._loaded('/two/btfl_002.bbl', [chirp_flight()])
    w.list.item(1).setCheckState(Qt.Checked)  # the second compared with the first, in every tab that compares
    for t in w.tools:
        w.tabs.setCurrentWidget(t)
        _settle(app, w)
    w.test_tab.apply()
    first, second = (weakref.ref(w.flights[k][1]) for k in (0, 1))
    w.tabs.setCurrentWidget(w.spectra_tab)
    w.remove_flights([0])  # the highlighted one: the second takes its place
    _settle(app, w)
    gc.collect()
    assert first() is None and second() is not None and w.spectra_tab.flight is second()
    assert all(t.flight in (None, second()) for t in w.tools)
    # the tabs not shown since draw the flight left when they are
    w.tabs.setCurrentWidget(w.step_tab)
    _settle(app, w)
    assert w.step_tab.flight is second() and w.step_tab.res is not None
    w.remove_flights(w._current_flights('all'))
    _settle(app, w)
    gc.collect()
    assert second() is None and w.log_tab.flight is None
    assert not any(p.listDataItems() for p in w.log_tab.plots)  # nor its lines left under the note
    w._loaded('/three/btfl_003.bbl', [chirp_flight()])  # and a log opened after that draws as the first did
    _settle(app, w)
    assert w.log_tab.flight is w.flights[2][1] and w.step_tab.flight is w.flights[2][1]
    w.close()


def test_where_the_motors_run_is_worked_out_once_a_flight_and_off_the_windows_thread(app, tmp_path, monkeypatch):
    # the Filters tab is given every flight picked, whatever tab is shown, and took the motors' line from its whole
    # RPM at each: 0.18 s of the window's own thread for a 4 min flight, again for a flight picked before. Kept on
    # the flight, and worked out by the job that reads the log
    import threading

    import numpy as np
    from PySide6.QtCore import QSettings

    from pidscope.core import spectrum
    from pidscope.gui import filters_tab, main_window
    from pidscope.gui.main_window import MainWindow

    def flight():
        L = chirp_flight()
        n = len(L.tta)
        for m in range(4):
            L.T[f'motor_{m}_'] = np.where(np.arange(n) < n // 10, 5.0, 30.0)  # on the ground, then in the air
            L.T[f'eRPM_{m}_'] = np.full(n, 1200.0 + m)
        return L

    where = []
    motor_hz = spectrum.motor_hz
    monkeypatch.setattr(spectrum, 'motor_hz', lambda *a: where.append(threading.current_thread()) or motor_hz(*a))
    a, b = flight(), flight()
    assert filters_tab.motor_line(a) == filters_tab.motor_line(a) and len(where) == 1
    del where[:]
    monkeypatch.setattr(main_window, 'load_log', lambda path: [b])
    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.open_path('/logs/btfl_001.bbl')
    for _ in range(3):
        w.pool.waitForDone(60000)
        app.processEvents()
    assert filters_tab.motor_line(b)[0] > 100
    assert w.filters_tab.flight is b and w.filters_tab.base['rpm_base'] == filters_tab.motor_line(b)[0]
    # the Log tab's own motors (for its RPM lines) aside, nothing of it on the window's thread
    assert [t for t in where if t is threading.main_thread()] == [threading.main_thread()]
    assert any(t is not threading.main_thread() for t in where)
    w.close()
