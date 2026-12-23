"""A double click on a plot shows it alone over the whole window; another one (or Escape) brings the window back as it
was."""
import os

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pg = pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402
from test_gui_zoom import _at, _wheel  # noqa: E402


@pytest.fixture
def window(tmp_path):
    from PySide6.QtCore import QSettings, QThreadPool
    from PySide6.QtWidgets import QApplication

    from pidscope.gui.main_window import MainWindow

    app = QApplication.instance() or QApplication([])
    ini = tmp_path / 'p.ini'
    w = MainWindow(settings=QSettings(str(ini), QSettings.IniFormat))
    w.resize(1500, 950)
    w.show()
    w._loaded('a.bbl', [chirp_flight()])
    w.settle = lambda: [(QThreadPool.globalInstance().waitForDone(60000), app.processEvents()) for _ in range(3)]
    w.settle()
    yield w
    w.close()


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance()


def _dbl(view, vb):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    pos = _at(view, vb)
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=pos)
    QTest.mouseDClick(view.viewport(), Qt.LeftButton, pos=pos)
    for _ in range(3):
        _app().processEvents()


def _plots(root):
    """(graphics view, plot item) of every plot in sight under root."""
    out = []
    for gv in root.findChildren(pg.GraphicsView):
        if gv.isVisible() and gv.width() > 5:
            out += [(gv, it) for it in gv.scene().items() if isinstance(it, pg.PlotItem)
                    and not isinstance(it, pg.ColorBarItem) and it.isVisible()]
    return out


def _show(w, name):
    i = next(i for i in range(w.tabs.count()) if w.tabs.tabText(i) == name)
    w.tabs.setCurrentIndex(i)
    w.settle()
    return w.tabs.widget(i)


def _state(w, page):
    """What the window looks like: every widget of the page with its place, every plot with its place and range."""
    from PySide6.QtWidgets import QWidget

    ws = sorted((type(x).__name__, x.isVisible(), x.geometry().getRect()) for x in page.findChildren(QWidget))
    ps = {id(it): ([round(v) for v in it.sceneBoundingRect().getRect()], np.round(it.vb.viewRange(), 3).tolist(),
                   [(it.getAxis(s).labelText, it.getAxis(s).style['showValues']) for s in ('left', 'bottom')])
          for _, it in _plots(page)}
    return ws, ps


TABS = ('Log', 'Filters', 'Autotune', 'Chirp', 'Step response', 'Spectra', 'Freq x Throttle', 'Spectrogram',
        'PID error', 'Stats', 'Motors', 'Test signal')


@pytest.mark.parametrize('name', TABS)
def test_a_double_click_shows_the_plot_alone_and_another_brings_the_window_back(window, name):
    page = _show(window, name)
    plots = _plots(page)
    assert plots
    for k, (gv, pi) in enumerate(plots):
        before = _state(window, page)
        area = pi.vb.sceneBoundingRect()
        _dbl(gv, pi.vb)
        big = window.big
        assert big.isVisible() and not window.tabs.isVisible(), f'{name} plot {k}: nothing happened'
        assert big.width() == window.centralWidget().width() and big.height() == window.centralWidget().height()
        shown = [it for _, it in _plots(big)]
        assert pi in shown, f'{name} plot {k}: another plot came up'
        now = pi.vb.sceneBoundingRect()
        assert now.width() * now.height() > 1.3 * area.width() * area.height(), f'{name} plot {k} is no larger'
        assert not pi.readout.shown, 'the first click of the two left a mark'
        gv = pi.getViewWidget()
        _dbl(gv, pi.vb)
        assert window.tabs.isVisible() and not big.isVisible()
        now = _state(window, page)
        assert now[0] == before[0], f'{name} plot {k}: {[d for d in zip(before[0], now[0]) if d[0] != d[1]][:3]}'
        diff = [(v, now[1].get(i)) for i, v in before[1].items() if v != now[1].get(i)]
        assert not diff and len(now[1]) == len(before[1]), f'{name} plot {k} came back as {diff[:3]}'


def test_only_the_plot_and_what_belongs_to_it(window):
    page = _show(window, 'Spectrogram')
    gv, pi = _plots(page)[0]
    _dbl(gv, pi.vb)
    assert len(_plots(window.big)) == 1, 'one axis of the three'
    assert pi.getAxis('bottom').style['showValues'], 'the time axis was only on the lowest plot'
    window.big.back()
    # the spectrum below 100 Hz belongs to its axis' spectrum
    page = _show(window, 'Spectra')
    _dbl(page.full[1], page.full[1].getPlotItem().vb)
    assert {it for _, it in _plots(window.big)} == {page.full[1].getPlotItem(), page.low[1].getPlotItem()}
    window.big.back()
    # a chirp's magnitude, phase and coherence are read together
    page = _show(window, 'Chirp')
    _dbl(page.ph, page.ph.getPlotItem().vb)
    assert {it for _, it in _plots(window.big)} == {p.getPlotItem() for p in (page.mag, page.ph, page.coh)}
    window.big.back()


def test_the_version_is_in_every_picture_of_the_window(window):
    # a screenshot sent with a question says which version it is of: the window, a saved picture (no title bar on it)
    # and a plot shown large, which covers the side bar
    from PySide6.QtWidgets import QLabel

    from pidscope import __version__

    def seen():
        return [x for x in window.centralWidget().findChildren(QLabel) if __version__ in x.text() and x.isVisible()
                and x.width() >= x.sizeHint().width() and not x.visibleRegion().isEmpty()]

    assert window.windowTitle() == f'PIDscope {__version__}'
    for name in ('Log', 'Autotune', 'Setup'):
        _show(window, name)
        assert len(seen()) == 1, name
    page = _show(window, 'Motors')
    _dbl(page.psd, page.psd.getPlotItem().vb)
    assert window.big.isVisible() and len(seen()) == 1
    window.big.back()
    assert len(seen()) == 1


def test_escape_brings_the_window_back(window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    page = _show(window, 'Motors')
    _dbl(page.psd, page.psd.getPlotItem().vb)
    assert window.big.isVisible()
    QTest.keyClick(window.big, Qt.Key_Escape)
    _app().processEvents()
    assert window.tabs.isVisible() and page.psd.isVisible()


@pytest.mark.parametrize('name', ('Log', 'Spectra', 'Chirp', 'Step response', 'Spectrogram'))
def test_zoomed_in_while_large_goes_back_to_the_view_before(window, name):
    page = _show(window, name)
    plots = _plots(page)
    gv, pi = plots[-1]
    before = [np.array(it.vb.viewRange()) for _, it in plots]
    _dbl(gv, pi.vb)
    gv = pi.getViewWidget()
    _wheel(_app(), gv, pi.vb, 5)
    assert not np.allclose(pi.vb.viewRange(), before[-1])
    _dbl(gv, pi.vb)
    after = [np.array(it.vb.viewRange()) for _, it in plots]
    for a, b in zip(after, before):
        assert np.allclose(a, b, rtol=1e-3, atol=1e-3 * np.ptp(b)), f'{name}: {b} came back as {a}'
    # and the wheel still goes no further out than the view drawn
    _wheel(_app(), gv, pi.vb, -5)
    assert np.allclose(pi.vb.viewRange()[1], before[-1][1], rtol=1e-3, atol=1e-3 * np.ptp(before[-1][1]))


def test_a_double_click_while_a_period_is_marked_only_marks(window):
    page = _show(window, 'Step response')
    page.period_btn.click()
    _dbl(page.cards[0].plot, page.cards[0].plot.getPlotItem().vb)
    assert not window.big.isVisible()
    page.clear_btn.click()


def test_another_flight_or_tab_closes_the_large_plot(window):
    page = _show(window, 'Step response')
    vb = page.cards[0].plot.getPlotItem().vb
    _dbl(page.cards[0].plot, vb)
    window._loaded('b.bbl', [chirp_flight()])
    window.list.setCurrentRow(1)
    window.settle()
    assert window.tabs.isVisible() and page.cards[0].plot.isVisible()
    _dbl(page.cards[0].plot, vb)
    _show(window, 'Motors')
    assert window.tabs.isVisible()
    _show(window, 'Step response')
    assert page.cards[0].isVisible() and page.cards[0].parent() is page
