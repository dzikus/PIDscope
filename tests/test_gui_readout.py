"""Click readouts on the plots (PSdatatip_click) and the Period tool (PSstepPeriod)."""
import os

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pg = pytest.importorskip('pyqtgraph')


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_a_click_reads_the_nearest_point_of_a_curve(app):
    from pidscope.gui import readout

    p = pg.PlotWidget()
    x = np.arange(0, 10.01, 0.5)
    p.plot(x, x ** 2)
    p.setXRange(0, 10, padding=0)
    p.setYRange(0, 100, padding=0)
    r = readout.Readout(p)
    assert r.click(3.05, 9.4) == (3.0, 9.0)  # a tenth of the view's width or height away at most, as Octave's
    assert '3, 9' in r.text()
    assert r.click(0.5, 90) is None and r.text() == ''  # nothing near: the tip goes


def test_a_click_on_a_map_reads_its_value(app):
    from pidscope.gui import readout

    p = pg.PlotWidget()
    img = pg.ImageItem()
    data = np.arange(12, dtype=float).reshape(4, 3)  # x by y
    img.setImage(data)
    img.setRect(pg.QtCore.QRectF(0, 0, 40, 300))  # x 0..40, y 0..300: 10 x 100 per pixel
    p.addItem(img)
    r = readout.Readout(p)
    assert r.click(25, 150) == (25, 150, data[2, 1])
    assert '25, 150' in r.text() and '7' in r.text()


def test_every_plot_of_the_window_reads_and_the_step_and_log_tabs_measure_periods(app):
    import pyqtgraph as pg

    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    items = [pw.getPlotItem() for pw in w.findChildren(pg.PlotWidget)]
    for glw in w.findChildren(pg.GraphicsLayoutWidget):
        items += [it for it in glw.ci.items if isinstance(it, pg.PlotItem)]
    assert items and all(hasattr(pi, 'readout') for pi in items)
    for tab in (w.step_tab, w.log_tab):
        tab.period_btn.click()
        assert tab.period.active
        tab.clear_btn.click()
        assert not tab.period.active
    w.close()


def test_the_period_tool_measures_between_two_clicks(app):
    from pidscope.gui import readout

    plots = [pg.PlotWidget(), pg.PlotWidget()]
    for p in plots:
        p.plot([0, 300], [0, 1])
    tool = readout.PeriodTool(plots, ms_per_unit=1.0)
    tool.start()
    assert tool.click(plots[0], 10.0) is None  # the first edge
    assert tool.click(plots[1], 60.0) == pytest.approx((50.0, 20.0))  # 50 ms: 20 Hz
    assert all(len(tool.lines[id(p)]) == 2 for p in plots)  # both edges on every plot
    assert '50 ms' in tool.label() and '20 Hz' in tool.label()
    tool.clear()
    assert all(not tool.lines[id(p)] for p in plots)
    s = readout.PeriodTool(plots, ms_per_unit=1000.0)  # a time axis in seconds (the log viewer)
    s.start()
    s.click(plots[0], 1.00)
    assert s.click(plots[0], 1.04) == pytest.approx((40.0, 25.0))


def test_a_readout_works_again_after_the_plot_was_redrawn(app):
    # every tab empties its plots to draw a new result, and the readout's dot and label went with the lines while it
    # still counted itself shown: no click marked anything until one on nothing cleared it
    from pidscope.gui import readout

    p = pg.PlotWidget()
    pi = p.getPlotItem()
    x = np.arange(0, 10.01, 0.5)
    p.plot(x, x ** 2)
    p.setXRange(0, 10, padding=0)
    p.setYRange(0, 100, padding=0)
    r = readout.Readout(p)
    assert r.click(3.05, 9.4) == (3.0, 9.0)
    p.clear()
    assert r.text() == ''  # gone with what it read
    p.plot(x, x ** 2)
    assert r.click(3.05, 9.4) == (3.0, 9.0)
    assert '3, 9' in r.text() and r.dot in pi.items and r.label in pi.items
    # the Log tab takes off its lines alone: the dot is one of them, the label stayed behind with the old value
    for item in pi.listDataItems():
        pi.removeItem(item)
    assert r.text() == ''
    p.plot(x, x ** 2)
    assert r.click(4.05, 16.3) == (4.0, 16.0)
    assert '4, 16' in r.text() and r.dot in pi.items and r.label in pi.items
    r.clear()
    assert r.text() == '' and r.dot not in pi.items and r.label not in pi.items


def test_the_period_tool_starts_over_after_the_plot_was_redrawn(app):
    # its marks go with a redrawn plot's lines: the note still read the old period, and a second click measured from
    # a first one no longer on the plot
    from pidscope.gui import readout

    p = pg.PlotWidget()
    p.plot([0, 300], [0, 1])
    tool = readout.PeriodTool([p], ms_per_unit=1.0)
    tool.start()
    tool.click(p, 10.0)
    assert tool.click(p, 60.0) == pytest.approx((50.0, 20.0)) and tool.label()
    p.clear()
    assert tool.label() == ''
    p.plot([0, 300], [0, 1])
    tool.start()
    assert tool.click(p, 10.0) is None
    p.clear()  # another flight drawn between the two clicks
    p.plot([0, 300], [0, 1])
    assert tool.click(p, 100.0) is None  # the first edge again
    assert tool.click(p, 140.0) == pytest.approx((40.0, 25.0))
    assert len(tool.lines[id(p)]) == 2
