"""The R/P/Y tick boxes of the Log, Spectra and Test signal tabs: one axis always stays on, and the last one on is
greyed, so it shows it cannot be cleared."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _log():
    from pidscope.gui.log_tab import LogTab
    return LogTab()


def _spectra():
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.spectra_tab import SpectraTab
    return SpectraTab(QThreadPool.globalInstance())


def _test_signal():
    from pidscope.gui.test_signal_tab import TestSignalTab
    return TestSignalTab()


@pytest.mark.parametrize('make', [_log, _spectra, _test_signal], ids=['log', 'spectra', 'test signal'])
def test_the_last_axis_on_is_greyed(app, make):
    import shiboken6
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    tab = make()
    tab.show()
    r, p, y = tab.axes_on
    for b in (r, p, y):
        b.setChecked(True)
    assert all(b.isEnabled() for b in (r, p, y))
    r.setChecked(False)
    y.setChecked(False)
    assert p.isChecked() and not p.isEnabled()
    assert r.isEnabled() and y.isEnabled()
    QTest.mouseClick(p, Qt.LeftButton)  # a click on the last one changes nothing
    assert p.isChecked()
    y.setChecked(True)
    assert all(b.isEnabled() for b in (r, p, y))
    shiboken6.delete(tab)


def test_the_test_signal_starts_on_roll_alone_greyed(app):
    import shiboken6

    tab = _test_signal()
    r, p, y = tab.axes_on
    assert r.isChecked() and not r.isEnabled() and p.isEnabled() and y.isEnabled()
    shiboken6.delete(tab)
