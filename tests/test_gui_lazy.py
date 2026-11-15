"""A tab computes when it is shown, not when a flight is picked: thirteen analyses started at once held the GIL and
the window stopped answering (Ubuntu offered to kill it). The Log tab draws its solid lines as segments: a 1.5 px
antialiased path of every sample took 0.8 s a paint."""
import os

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_window_opens_without_the_analyses_heavy_libraries(app):
    # scipy.signal (1 s, scipy.stats with it) and the CSV reader held the start for 1.5 s; they load in the
    # background once the window is up, while it waits for a log
    import subprocess
    import sys

    heavy = 'sorted(m for m in ("scipy.signal", "scipy.stats", "scipy.io", "pyarrow.csv") if m in sys.modules)'
    code = ('import sys; from PySide6.QtWidgets import QApplication; from PySide6.QtTest import QTest; '
            'app = QApplication([]); from pidscope.gui.main_window import MainWindow; w = MainWindow(); w.show(); '
            f'print({heavy}); QTest.qWait(1000); w.pool.waitForDone(60000); print({heavy})')
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=120,
                         env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    built, later = out.stdout.strip().splitlines()[-2:]
    assert built == '[]', out.stdout + out.stderr  # the window built without them
    assert later == "['pyarrow.csv', 'scipy.io', 'scipy.signal', 'scipy.stats']", out.stdout  # loaded once it is up


def test_only_the_tab_shown_computes(app, tmp_path):
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    assert w.pool.maxThreadCount() <= 2  # the GUI thread keeps a fair share of the GIL
    L = chirp_flight()
    w._loaded('btfl_001.bbl', [L])
    # the Log tab shown: nothing else ran but the Filters tab, whose advisor shows in the side bar in every tab
    assert w.log_tab.flight is L and w.filters_tab.flight is L
    assert all(t.flight is None for t in w.tools if t is not w.filters_tab)
    w.tabs.setCurrentWidget(w.spectra_tab)
    assert w.spectra_tab.flight is L and w.step_tab.flight is None
    # a new window: the tab shown follows at once, the others when they are shown
    w.log_tab.t0.setValue(3.0)
    w.log_tab._spin_changed()
    assert w.spectra_tab.trim[0] == 3.0
    w.tabs.setCurrentWidget(w.step_tab)
    assert w.step_tab.flight is L and w.step_tab.trim[0] == 3.0
    # the Test signal runs the Filters tab's chain: shown first, it fills the Filters tab too
    w.tabs.setCurrentWidget(w.test_tab)
    assert w.filters_tab.base is not None and w.test_tab.flight is L
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_spectra_without_a_right_column_take_the_whole_width(app, tmp_path):
    # "nothing" on the right left its quarter of the card empty
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow
    from pidscope.gui.spectra_tab import RIGHT_COLUMN

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.resize(1600, 1000)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    t = w.spectra_tab
    w.tabs.setCurrentWidget(t)
    t._run(wait=True)
    app.processEvents()
    t.right.setCurrentIndex(RIGHT_COLUMN.index('nothing'))
    app.processEvents()
    assert t.full[0].width() > 0.95 * t.grid.geometry().width()
    t.right.setCurrentIndex(RIGHT_COLUMN.index('below 100 Hz'))
    app.processEvents()
    assert t.low[0].isVisible() and t.full[0].width() < 0.8 * t.grid.geometry().width()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_every_solid_line_of_every_tab_is_drawn_as_segments(app):
    # one antialiased path over 1 px wide strokes about 8x slower than its segments: the Motors tab's eight curves
    # froze the window for 4 s on a real log, the Log tab's whole flight took 0.8 s a paint
    import pyqtgraph as pg
    from PySide6.QtCore import Qt

    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w.resize(1600, 1000)
    w.show()
    L = chirp_flight()
    for m in range(4):
        L.T[f'motor_{m}_'] = 30.0 + m + np.sin(np.arange(len(L.tta)) / 50.0)
    w._loaded('btfl_001.bbl', [L])
    for t in w.tools:
        w.tabs.setCurrentWidget(t)
        t._run(wait=True)
    app.processEvents()
    seen = set()
    for gv in w.findChildren(pg.GraphicsView):
        for it in gv.scene().items():
            if isinstance(it, pg.PlotCurveItem) and it.opts['pen'] is not None and it.xData is not None:
                pen = pg.mkPen(it.opts['pen'])
                solid = pen.style() == Qt.SolidLine
                seen.add(solid)
                assert it._shouldUseDrawLineSegments(pen) == solid, (type(it.parentItem()).__name__, pen.widthF())
    assert seen == {True, False}  # both kinds drawn: a dash pattern keeps its path
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_spectra_second_signal_dotted_without_antialiasing(app):
    from PySide6.QtCore import Qt, QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui.spectra_tab import SpectraTab

    t = SpectraTab(QThreadPool.globalInstance())
    t.set_flight(chirp_flight(), (2, 8))
    t.sig2.setCurrentIndex(1 + [k for k, _ in spectrum.SIGNALS].index('setpoint'))  # the fixture has no prefilt
    t._run(wait=True)
    items = t.full[0].listDataItems()
    dotted = [i for i in items if i.opts['pen'].style() == Qt.DotLine]
    assert dotted and all(not i.curve.opts['antialias'] for i in dotted)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
