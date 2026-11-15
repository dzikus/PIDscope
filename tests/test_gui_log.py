"""The Log tab as the Octave log viewer: which signals, motors, throttle and RPM are drawn, which axes, the Y range,
the line smoothing and width, and the time cursor's read-out."""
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


def _flight():
    L = chirp_flight()
    n = len(L.tta)
    L.T = dict(L.T)
    for m in range(4):
        L.T[f'motor_{m}_'] = np.full(n, 30.0 + m)
        L.T[f'eRPM_{m}_'] = np.full(n, 1200.0)
    return L


def _curves(p):
    return len(p.listDataItems())


def test_the_log_viewers_signals(app):
    from pidscope.core.smooth import smooth_lowess
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    L = _flight()
    t.set_flight(L)
    # the viewer's defaults: gyro and setpoint per axis; motors and throttle below
    assert [_curves(p) for p in t.plots[:3]] == [2, 2, 2]
    assert _curves(t.plots[3]) == 5
    t.checks['axisP'].setChecked(True)
    assert [_curves(p) for p in t.plots[:3]] == [3, 3, 3]
    t.checks['axisD'].setChecked(True)  # no D-term on yaw
    assert [_curves(p) for p in t.plots[:3]] == [4, 4, 3]
    # All: every signal the log has, again: back to none
    t.all.setChecked(True)
    have = sum(f'{k}_0_' in L.T for k in t.checks if k not in ('motors', 'throttle'))
    assert _curves(t.plots[0]) == have
    t.all.setChecked(False)
    assert _curves(t.plots[0]) == 0
    t.checks['gyroADC'].setChecked(True)
    # RPM: the motors' eRPM in Hz on the right axis of the motor plot
    t.rpm.setChecked(True)
    assert len(t.rpm_vb.addedItems) == 4
    # an axis switched off leaves its plot out
    t.axes_on[1].setChecked(False)
    assert not t.plots[1].isVisible() and t.plots[0].isVisible()
    t.axes_on[1].setChecked(True)
    # the Y range: +-500 deg/s by default, as Octave's
    assert t.plots[0].vb.viewRange()[1] == pytest.approx([-500, 500])
    t.ymax.setValue(200)
    assert t.plots[0].vb.viewRange()[1] == pytest.approx([-200, 200])
    # smoothing: Octave's loess over 1/10/20/40/80 samples
    t.smooth.setCurrentIndex(2)
    gyro = [c for c in t.plots[0].listDataItems() if c.name() == 'gyroADC'][0]
    assert np.allclose(gyro.yData, smooth_lowess(L.T['gyroADC_0_'], 20, 2))  # the data, before the view thins it
    t.width.setCurrentIndex(4)  # 5: drawn 2.5 px
    gyro = [c for c in t.plots[0].listDataItems() if c.name() == 'gyroADC'][0]
    assert pg.mkPen(gyro.opts['pen']).widthF() == pytest.approx(2.5)
    # the time cursor: what the sticks, motors and gyro read there
    t.cursor.setChecked(True)
    t.set_cursor(5.0)
    assert 't 5.00 s' in t.readout.text() and 'motors 30/31/32/33 %' in t.readout.text()
    import shiboken6
    shiboken6.delete(t)


def test_each_motor_on_its_own_box(app):
    # Octave's Motor 1-4 boxes: one switch per motor, in its colour, the fifth to eighth of an octocopter on the
    # first to fourth (dashed); one box for all of them before
    import shiboken6

    from pidscope.gui import theme
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    L = _flight()
    for m in range(4, 8):
        L.T[f'motor_{m}_'] = np.full(len(L.tta), 40.0 + m)
    t.set_flight(L)

    def motors():
        return {i.name(): i.opts['pen'].color().name() for i in t.plots[3].listDataItems()
                if i.name().startswith('motor_')}

    assert motors() =={f'motor_{m}_': theme.MOTORS[m % 4] for m in range(8)}
    t.motor_on[1].setChecked(False)
    assert sorted(motors()) == [f'motor_{m}_' for m in (0, 2, 3, 4, 6, 7)]
    t.motor_on[1].setChecked(True)
    assert len(motors()) == 8
    shiboken6.delete(t)


def test_the_sticks_at_the_time_cursor(app):
    # two boxes as on a mode 2 radio: throttle and yaw left, roll and pitch right, a dot where each stick was
    import shiboken6

    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    L = _flight()
    late = L.tta / 1e6 > 5.0
    for a, (early, later) in enumerate(((0, 250), (0, -500), (0, 100), (1000, 1750))):  # roll, pitch, yaw, throttle
        L.T[f'rcCommand_{a}_'] = np.where(late, later, early).astype(float)
    t.set_flight(L)
    t.show()
    assert not t.sticks.isVisible()  # only with the time cursor
    t.cursor.setChecked(True)
    assert t.sticks.isVisible()
    t.set_cursor(6.0)
    assert t.stick_rp.pos == pytest.approx((0.5, -1.0))  # roll right half way, pitch fully back
    assert t.stick_ty.pos == pytest.approx((-0.2, 0.5))  # rcCommand yaw runs against the stick; throttle 75 %
    t.set_cursor(1.0)
    assert t.stick_rp.pos == pytest.approx((0.0, 0.0)) and t.stick_ty.pos == pytest.approx((0.0, -1.0))
    t.cursor.setChecked(False)
    assert not t.sticks.isVisible()
    shiboken6.delete(t)


def test_axes_switched_off_and_on_keep_the_plots_full_size(app, tmp_path):
    # toggling R, P or Y once collapsed every plot into a corner, a hundred pixels wide (the plots were taken out
    # of the layout and put back)
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w.resize(1600, 1000)
    w.show()
    w._loaded('btfl_001.bbl', [chirp_flight()])
    app.processEvents()
    lt = w.log_tab
    for state in ([False, True, True], [True, True, True], [False, False, True], [True, False, True],
                  [True, True, True]):
        for cb, on in zip(lt.axes_on, state):
            cb.setChecked(on)
        app.processEvents()
        shown = [p for p in lt.plots if p.isVisible()]
        assert len(shown) == sum(state) + 1, state  # the axes on and the motors
        assert all(p.geometry().width() > 600 for p in shown), (state, [p.geometry() for p in shown])
        # the plots shown share the whole height: a hidden one leaves no gap
        assert sum(p.geometry().height() for p in shown) > 0.9 * lt.glw.ci.geometry().height(), state
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_a_readout_goes_with_the_lines_it_read(app):
    # a signal ticked draws the lines anew: the readout's dot went with them, its label stayed with the old value
    from pidscope.gui import readout
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    readout.install(t)
    L = _flight()
    t.set_flight(L)
    p = t.plots[0]
    k = len(L.tta) // 2
    assert p.readout.click(L.tta[k] / 1e6, L.T['gyroADC_0_'][k]) is not None and p.readout.text()
    t.checks['axisP'].setChecked(True)
    assert p.readout.text() == '' and p.readout.label not in p.items
    assert p.readout.click(L.tta[k] / 1e6, L.T['gyroADC_0_'][k]) is not None and p.readout.text()  # and reads again


def test_smoothed_lines_are_smoothed_once(app, monkeypatch):
    # with smoothing on, every line was smoothed again whenever the tab drew (a box ticked, the line width): 8 to
    # 23 ms a line of a 4 min flight on the window's own thread, 250 ms for eleven
    from pidscope.gui import log_tab
    from pidscope.gui.log_tab import LogTab

    calls = []
    smooth = log_tab.smooth_lowess
    monkeypatch.setattr(log_tab, 'smooth_lowess', lambda y, *a: calls.append(len(y)) or smooth(y, *a))
    t = LogTab()
    L = _flight()
    t.set_flight(L)
    assert not calls  # no smoothing by default
    t.smooth.setCurrentIndex(2)
    drawn = len(calls)
    assert drawn == sum(_curves(p) for p in t.plots) - 1  # every line but the throttle, which is drawn as logged
    first = t.plots[0].listDataItems()[0].getData()[1].copy()
    t.width.setCurrentIndex(4)  # drawn again: nothing smoothed again
    t.checks['throttle'].setChecked(False)
    assert len(calls) == drawn and np.array_equal(t.plots[0].listDataItems()[0].getData()[1], first)
    t.checks['axisP'].setChecked(True)  # three new lines: those alone
    assert len(calls) == drawn + 3
    t.checks['axisP'].setChecked(False)
    t.checks['axisP'].setChecked(True)  # not kept while not drawn: a 4 min flight's line is 4 MB
    assert len(calls) == drawn + 6
    t.smooth.setCurrentIndex(3)  # another span: all of them
    assert len(calls) == 2 * drawn + 9
    t.set_flight(_flight())  # another flight's lines
    assert len(calls) == 3 * drawn + 12


def test_the_cursor_reads_the_sample_under_it(app):
    # the same sample as before, found on the time as logged: the whole time column was divided by a million at
    # every move of the cursor
    from pidscope.gui.log_tab import LogTab

    t = LogTab()
    L = _flight()
    t.set_flight(L)
    t.cursor.setChecked(True)
    secs = L.tta / 1e6
    for x in (secs[0], secs[1234], secs[1234] + 1e-5, 3.21, secs[-1], secs[-1] + 5, -1.0):
        t.set_cursor(x)
        k = int(np.clip(np.searchsorted(secs, x), 0, len(secs) - 1))
        assert t.readout.text().startswith(f't {secs[k]:.2f} s'), x
        assert f'gyro R/P/Y {L.T["gyroADC_0_"][k]:.0f}/' in t.readout.text(), x
