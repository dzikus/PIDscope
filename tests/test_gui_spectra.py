"""The Spectra tab's Motor Noise column: the flight's RPM filter settings go with its line of delays above the plots,
not as a text in the corner of one plot."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pg = pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_axes_switched_off_and_on_share_the_height_again(app, tmp_path):
    # P off and on again left pitch a sliver under a roll plot twice its height
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.resize(1849, 1060)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    t = w.spectra_tab
    w.tabs.setCurrentWidget(t)
    t._run(wait=True)
    app.processEvents()
    for on in (False, True, False, True):
        t.axes_on[1].setChecked(on)
        app.processEvents()
    hs = [p.height() for p in t.full]
    assert max(hs) - min(hs) <= 0.1 * max(hs), hs
    t.axes_on[1].setChecked(False)
    app.processEvents()
    assert abs(t.full[0].height() - t.full[2].height()) <= 0.1 * t.full[0].height()  # the two left share it
    assert t.full[0].height() > 0.4 * t.grid.geometry().height()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_the_rpm_filter_settings_with_the_flights_line(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.spectra_tab import RIGHT_COLUMN, SpectraTab

    t = SpectraTab(QThreadPool.globalInstance())
    t.set_flight(chirp_flight(), (2, 8))
    t.right.setCurrentIndex(RIGHT_COLUMN.index('motor noise'))
    t._run(wait=True)
    assert 'RPM filter' in t.delays.text()  # this log has no RPM data: the line says so
    t.right.setCurrentIndex(RIGHT_COLUMN.index('below 100 Hz'))
    assert 'RPM filter' not in t.delays.text()  # only with the motor noise shown
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(t)
