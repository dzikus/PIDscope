"""Every plot of the window zooms in and moves about under the mouse, but no further than the view it was drawn
with: dragged or wheeled out, a plot slid off the screen or shrank to a dot."""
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


def _at(view, vb):
    return view.mapFromScene(vb.mapToScene(vb.boundingRect().center()))


def _wheel(app, view, vb, notches):
    """Mouse wheel over the view's middle: notches > 0 zoom in, < 0 out."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    p = QPointF(_at(view, vb))
    for _ in range(abs(notches)):
        ev = QWheelEvent(p, QPointF(view.viewport().mapToGlobal(p.toPoint())), QPoint(0, 0),
                         QPoint(0, 120 if notches > 0 else -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        app.sendEvent(view.viewport(), ev)
    app.processEvents()


def _drag(app, view, vb, dx, dy):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    p = _at(view, vb)
    QTest.mousePress(view.viewport(), Qt.LeftButton, pos=p)
    for k in range(1, 11):
        QTest.mouseMove(view.viewport(), p + QPoint(dx * k // 10, dy * k // 10))
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=p + QPoint(dx, dy))
    app.processEvents()


def _inside(rng, home):
    tol = [0.01 * (h[1] - h[0]) for h in home]
    return all(r[0] >= h[0] - t and r[1] <= h[1] + t for r, h, t in zip(rng, home, tol))


def _views(page):
    """The mouse-driven views of a tab in sight."""
    out = []
    for gv in page.findChildren(pg.GraphicsView):
        if not gv.isVisible():
            continue
        for it in gv.scene().items():
            if (isinstance(it, pg.ViewBox) and it.isVisible() and any(it.state['mouseEnabled'])
                    and it.boundingRect().width() > 50 and it.boundingRect().height() > 30):
                out.append((gv, it))
    return out


def test_lines_drawn_thin_while_the_mouse_moves_a_plot(app, monkeypatch):
    # Qt strokes a line over 1 px wide about 3x slower: the Log tab repainted in 132 ms a move at its 1.5 px, 47 ms
    # at 1 px; thin while the mouse moves the view, the chosen width back once it stops
    from pidscope.gui import flight_tabs
    from pidscope.gui.log_tab import LogTab

    # the clock out of the test: on a loaded machine the 0.25 s ran out within the wheel's own events, the width was
    # back before it was looked at, and the test failed now and then
    monkeypatch.setattr(flight_tabs, 'THIN_FOR_S', 60)
    t = LogTab()
    t.resize(1400, 900)
    t.show()
    t.set_flight(chirp_flight())
    app.processEvents()
    items = [i for p in t.plots for i in p.listDataItems()]
    widths = [i.opts['pen'].widthF() for i in items]
    assert max(widths) > 1
    _wheel(app, t.glw, t.plots[0].vb, 2)
    assert all(i.opts['pen'].widthF() <= 1 for i in items)  # every plot of the tab, the linked ones too
    timer = t.plots[0].vb.scene()._thin['timer']
    assert timer.isActive() and timer.interval() == 60000
    timer.stop()
    timer.timeout.emit()  # the mouse still for that long
    assert [i.opts['pen'].widthF() for i in items] == widths
    t.close()


def test_no_plot_goes_past_the_view_it_was_drawn_with(app):
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w.resize(1600, 1000)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    tried = 0
    for i in range(w.tabs.count()):
        page = w.tabs.widget(i)
        w.tabs.setCurrentIndex(i)
        if hasattr(page, '_run'):
            page._run(wait=True)
        app.processEvents()
        for view, vb in _views(page):
            name = f'{w.tabs.tabText(i)} {type(vb.parentItem()).__name__}'
            home = [list(r) for r in vb.viewRange()]
            _wheel(app, view, vb, -5)
            assert _inside(vb.viewRange(), home), (name, home, vb.viewRange())
            _wheel(app, view, vb, 3)
            zoomed = vb.viewRange()
            assert any(z[1] - z[0] < 0.9 * (h[1] - h[0]) for z, h in zip(zoomed, home)), (name, home, zoomed)
            _drag(app, view, vb, 600, -400)
            assert _inside(vb.viewRange(), home), (name, home, vb.viewRange())
            _wheel(app, view, vb, -10)
            assert _inside(vb.viewRange(), home), (name, home, vb.viewRange())
            vb.autoRange()  # back as drawn, for the next views of a linked tab
            tried += 1
    assert tried >= 15
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_the_log_tabs_wheel_zooms_the_time_alone(app):
    # the plot under the mouse zoomed its Y with the time, the others the time alone; their Y is the box's range
    import numpy as np
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    t.resize(1400, 900)
    t.show()
    t.set_flight(chirp_flight())
    app.processEvents()
    ys = [list(p.vb.viewRange()[1]) for p in t.plots]
    for k in range(len(t.plots)):
        _wheel(app, t.glw, t.plots[k].vb, 2)
        assert np.allclose([p.vb.viewRange()[1] for p in t.plots], ys), k
    t.close()


def test_the_chirp_tabs_frequency_zooms_out_no_further_than_its_data(app):
    import numpy as np
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w.resize(1600, 1000)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    i = next(k for k in range(w.tabs.count()) if w.tabs.tabText(k) == 'Chirp')
    w.tabs.setCurrentIndex(i)
    page = w.tabs.widget(i)
    page._run(wait=True)
    app.processEvents()
    plots = (page.mag, page.ph, page.coh)
    xs = np.concatenate([np.asarray(it.xData, float) for p in plots for it in p.getPlotItem().vb.addedItems
                         if isinstance(it, pg.PlotDataItem) and it.xData is not None])
    xs = np.log10(xs[xs > 0])
    x0, x1 = page.mag.getPlotItem().vb.viewRange()[0]
    lo, hi = min(x0, xs.min()), max(x1, xs.max())
    tol = 0.02 * (hi - lo)
    for p in plots:
        vb = p.getPlotItem().vb
        _wheel(app, p, vb, -20)
        a, b = vb.viewRange()[0]
        assert a >= lo - tol and b <= hi + tol, (p is page.mag, p is page.ph, (a, b), (lo, hi))
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_the_log_tab_zooms_out_to_the_whole_flight_over_any_plot(app):
    # zoomed in over another plot, the roll plot's wheel went no further out than that zoom: the window had to show
    # another flight and this one again to see the take-off
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    t.resize(1400, 900)
    t.show()
    t.set_flight(chirp_flight())
    app.processEvents()
    x0, x1 = t.plots[0].vb.viewRange()[0]
    _wheel(app, t.glw, t.plots[1].vb, 4)
    assert t.plots[0].vb.viewRange()[0][1] - t.plots[0].vb.viewRange()[0][0] < 0.9 * (x1 - x0)
    _wheel(app, t.glw, t.plots[0].vb, -20)
    a, b = t.plots[0].vb.viewRange()[0]
    tol = 0.02 * (x1 - x0)
    assert a <= x0 + tol and b >= x1 - tol, ((a, b), (x0, x1))
    t.close()
