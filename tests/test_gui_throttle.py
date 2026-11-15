"""The Freq x Throttle maps as drawn: throttle the log never reached on either side is left out, the gaps between
throttles it did fly are drawn as Octave's smoothing fills them (left out, every gap showed as a black stripe), and an
axis without the signal (no D-term on yaw) says so on the same axes as its neighbours."""
import os

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pg = pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_heads_and_colour_bars_line_up_with_their_maps(app, tmp_path):
    # the heads shared the width evenly and the bars spanned the axes too, while the first column's axis carried
    # the axis names: every head and bar sat off its map by 15 to 60 px
    from PySide6.QtCore import QPoint, QSettings

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.resize(1849, 1060)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    tab = w.throttle_tab
    w.tabs.setCurrentWidget(tab)
    tab._run(wait=True)
    app.processEvents()

    def span(item):  # a graphics item's left and right edge in window pixels
        r = item.sceneBoundingRect()
        a, b = (tab.glw.viewport().mapTo(w, tab.glw.mapFromScene(p)) for p in (r.topLeft(), r.topRight()))
        return a.x(), b.x()

    for k, h in enumerate(tab.heads):
        mx0, mx1 = span(tab.maps[k][0][0].vb)
        hx0 = h.mapTo(w, QPoint(0, 0)).x()
        assert abs(hx0 - mx0) <= 2 and abs(hx0 + h.width() - mx1) <= 2, (k, hx0, h.width(), mx0, mx1)
        bx0, bx1 = span(tab.bars[k].vb)
        assert abs(bx0 - mx0) <= 2 and abs(bx1 - mx1) <= 2, (k, bx0, bx1, mx0, mx1)
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_gaps_in_the_throttle_flown_and_an_axis_without_the_signal(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()
    t = L.tta / 1e6
    L.T['setpoint_3_'] = np.where(t < t[-1] / 2, 250.0, 550.0)  # 25 % then 55 %: nothing flown between
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.set_flight(L, (0, t[-1]))
    keys = [k for k, _ in spectrum.THR_SIGNALS]
    tab.heads[0].signal.setCurrentIndex(keys.index('gyroADC'))  # the fixture has no gyro prefilt
    tab.heads[1].signal.setCurrentIndex(keys.index('axisD'))
    tab._run(wait=True)
    rows = np.nonzero(tab.res['cols'][0]['axes'][0]['flown'])[0]
    first, last = rows.min(), rows.max()
    img = tab.maps[0][0][1].image  # roll, the first column: throttle along the first index
    assert first < 40 < last  # flown on both sides of 40 %, not at 40 %
    assert not np.isnan(img[first:last + 1]).any()  # the gap drawn, not a black stripe
    # never reached: drawn too, as Octave's rows of zeros, so the map always covers 0-100 % (left out, a cut-out
    # piece of a log was a strip on an empty plot)
    assert not np.isnan(img).any() and img.shape[0] == 100
    # D-term on yaw: none in the log; the plot says so, on the same throttle range as the others
    p, _, items = tab.maps[1][2]
    assert any('no D-term on yaw' in getattr(i, 'textItem', i).toPlainText() for i in items if hasattr(i, 'textItem'))
    assert p.viewRange()[0] == pytest.approx(tab.maps[1][0][0].viewRange()[0])
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_overlays_the_log_cannot_draw_are_greyed_and_say_why(app):
    # notches without the FFT_FREQ debug, motor lines without motor RPM: greyed, the reason on a hover, as on the
    # Spectrogram tab (a box that looked on and did nothing)
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()  # no eRPM, debug CHIRP
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.resize(1500, 900)
    tab.show()
    tab.set_flight(L, (0, L.tta[-1] / 1e6))
    tab._run(wait=True)
    app.processEvents()
    assert not tab.show_notches.isEnabled() and 'FFT_FREQ' in tab.show_notches.toolTip()
    assert not tab.motor_mode.isEnabled() and 'RPM' in tab.motor_mode.toolTip()
    assert tab.show_est.isEnabled()  # estimated from the spectrum: any log
    for m in range(4):  # motor RPM in the log: the lines can be drawn
        L.T[f'eRPM_{m}_'] = np.full(len(L.tta), 1200.0)
    tab.set_flight(L, (0, L.tta[-1] / 1e6))
    tab._run(wait=True)
    assert tab.motor_mode.isEnabled() and not tab.motor_mode.toolTip()
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_lines_take_the_colours_of_the_chosen_colour_map(app):
    # no dark outline under them: each colour map its own colours, away from its own
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui import theme
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()
    L.T['setpoint_3_'] = np.linspace(100.0, 900.0, len(L.tta))
    for m in range(4):
        L.T[f'eRPM_{m}_'] = np.full(len(L.tta), 1200.0 + 60 * m)
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.set_flight(L, (0, L.tta[-1] / 1e6))
    tab._run(wait=True)
    tab.motor_mode.setCurrentIndex(1)  # the 1st harmonic
    for k, (_, name) in enumerate(theme.HEAT_MAPS):  # every map in the list has its colours
        tab.cmap.setCurrentIndex(k)
        lines = [i for i in tab.maps[1][0][2] if isinstance(i, pg.PlotDataItem)]  # gyro roll (no prefilt here)
        assert [i.opts['pen'].color().name() for i in lines] == list(theme.overlay(name)['motors'])
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_maps_take_the_whole_flight_whatever_is_cut_out_in_the_log_tab(app):
    # not as Octave (which maps the piece cut out): a piece flown at a steady throttle was a strip
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()
    t = L.tta / 1e6
    L.T['setpoint_3_'] = np.where(t < t[-1] / 2, 250.0, 550.0)  # 25 % then 55 %
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.set_flight(L, (0, t[-1] / 2 - 1))  # the Log tab's window: the first half alone
    tab.heads[0].signal.setCurrentIndex([k for k, _ in spectrum.THR_SIGNALS].index('gyroADC'))
    tab._run(wait=True)
    rows = np.nonzero(tab.res['cols'][0]['axes'][0]['flown'])[0]
    assert rows.min() < 30 and rows.max() > 50, rows  # the second half's 55 % too
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_throttle_axis_is_0_to_100_whatever_was_flown(app):
    # a piece of a log cut out in the Log tab, flown at 25-31 % throttle: as Octave, on the whole throttle range (not
    # the band flown, stretched, nor the band with 10 % about it)
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()
    t = L.tta / 1e6
    L.T['setpoint_3_'] = 250.0 + 60.0 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.2 * t))
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.set_flight(L, (0, t[-1]))
    keys = [k for k, _ in spectrum.THR_SIGNALS]
    tab.heads[0].signal.setCurrentIndex(keys.index('gyroADC'))
    tab.heads[1].signal.setCurrentIndex(keys.index('axisD'))
    tab._run(wait=True)
    for k in range(2):
        for a in range(3):
            p, _, items = tab.maps[k][a]
            x0, x1 = p.viewRange()[0]
            assert x0 <= 1 and x1 >= 100, (k, a, x0, x1)
            for it in items:  # what is written on a map stays in sight
                if isinstance(it, pg.TextItem):
                    assert x0 <= it.pos().x() <= x1, (k, a, it.textItem.toPlainText(), it.pos().x())
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_a_computation_that_failed_says_so_instead_of_the_last_maps(app, monkeypatch):
    # LOG001 at its rate as written raised in PSthrSpec: the tab dropped the error and kept empty axes (or the last
    # flight's maps), no word of why
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()
    L.T['setpoint_3_'] = np.linspace(100.0, 900.0, len(L.tta))
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.set_flight(L, (0, L.tta[-1] / 1e6))
    tab.heads[0].signal.setCurrentIndex([k for k, _ in spectrum.THR_SIGNALS].index('gyroADC'))
    tab._run(wait=True)
    assert tab.maps[0][0][1].image is not None

    def fail(*a, **k):
        raise IndexError('no segment')

    monkeypatch.setattr(spectrum, 'throttle_map', fail)
    tab._run(wait=True)
    assert all(img.image is None for col in tab.maps for _, img, _ in col)
    said = [' '.join(it.textItem.toPlainText().split()) for col in tab.maps for _, _, items in col for it in items
            if isinstance(it, pg.TextItem)]  # wrapped to the map's width
    assert any('could not compute' in s and 'no segment' in s for s in said), said
    from pidscope.gui.worker import Job

    Job.failed.clear()  # this failure was made here: not one for a smoke test later in this process
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_map_lies_under_the_motors_line(app):
    # the motors turning at 200 Hz shake the gyro at 200 Hz: the map drew that noise at 203.3 Hz, a bin over the line
    # drawn from the motors' RPM (Octave's axis, named one bin up); a click on the line read the bin beside the noise
    import shiboken6
    from PySide6.QtCore import QPointF, QThreadPool

    from pidscope.core import spectrum
    from pidscope.gui import readout
    from pidscope.gui.throttle_tab import MOTOR_MODES, ThrottleTab

    L = chirp_flight()
    n = len(L.tta)
    t = np.arange(n) / (L.lograte * 1000)
    L.T['setpoint_3_'] = np.full(n, 400.0)  # 40 % throughout
    L.T['gyroADC_0_'] = np.sin(2 * np.pi * 200.0 * t)
    for m in range(4):
        L.T[f'eRPM_{m}_'] = np.full(n, 840.0)  # 14 poles: 840 x 100 / 7 / 60 = 200 Hz
    tab = ThrottleTab(QThreadPool.globalInstance())
    tab.resize(1500, 900)
    tab.show()
    readout.install(tab)
    tab.set_flight(L, (0, L.tta[-1] / 1e6))
    tab.heads[0].signal.setCurrentIndex([k for k, _ in spectrum.THR_SIGNALS].index('gyroADC'))
    tab.motor_mode.setCurrentIndex(MOTOR_MODES.index('1st harmonic'))
    tab._run(wait=True)
    app.processEvents()
    p, img, items = tab.maps[0][0]
    line = next(i for i in items if hasattr(i, 'getData') and len(i.getData()[0]) == 100)
    assert line.getData()[1][39] == pytest.approx(200.0)  # the motors' line at 40 %
    at = img.mapFromView(QPointF(40.0, 200.0))  # the cell of the map under that point
    row, col = int(np.floor(at.x())), int(np.floor(at.y()))
    assert row == 39 and img.image[row, col] == img.image[row].max()  # the noise itself, not the bin beside it
    assert p.readout.click(40.0, 200.0)[2] == img.image[row].max()
    bottom = img.mapRectToView(img.boundingRect()).top()
    assert bottom == pytest.approx(-(10 / 3) / 2, rel=0.02)  # the 0 Hz bin's lower edge: half a bin under 0
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
