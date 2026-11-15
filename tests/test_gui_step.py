"""The Step response's band: mean +- one standard deviation of the segments' steps behind the mean curve, as Octave's
SD patch. Its edges were drawn as data items without a pen, which pyqtgraph 0.14 gives no path: the band vanished."""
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


def test_the_band_of_the_segments_is_drawn(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.step_tab import StepTab

    L = chirp_flight()
    tab = StepTab(QThreadPool.globalInstance())
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    m = tab.res[0]['axes'][0]['m']
    band = [i for i in tab.cards[0].plot.items() if isinstance(i, pg.FillBetweenItem)]
    assert len(band) == 1
    r = band[0].boundingRect()
    assert r.width() > 0 and r.height() == pytest.approx(np.nanmax(m['mean'] + m['sd'])
                                                         - np.nanmin(m['mean'] - m['sd']), rel=0.05)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_latency_marked_where_it_was_measured(app):
    # half height or xcorr changed only a number under the plot; the line shows which time it reads
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.step_tab import StepTab

    L = chirp_flight()
    tab = StepTab(QThreadPool.globalInstance())
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    for method in (0, 1):  # half height, xcorr
        tab.lat.setCurrentIndex(method)
        tab._run(wait=True)
        r = tab.res[0]['axes'][0]
        lat = r['xcorr'] if method else r['m']['latency']
        marks = [i for i in tab.cards[0].plot.items() if isinstance(i, pg.InfiniteLine) and i.angle == 90]
        assert [i.value() for i in marks] == pytest.approx([lat])
        labels = [i.textItem.toPlainText() for i in tab.cards[0].plot.items() if isinstance(i, pg.TextItem)]
        assert f'{lat:.1f} ms' in labels
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_a_log_without_a_setpoint_says_so(app):
    # KISS logs no rates: its plots stay empty, and "no steps in the band" sent one looking for steps that were
    # flown; the step response and the PID error say there is no setpoint
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import PidErrorTab
    from pidscope.gui.step_tab import StepTab

    L = chirp_flight()
    for a in range(3):
        L.T[f'setpoint_{a}_'] = np.full(len(L.tta), np.nan)
        L.T[f'piderr_{a}_'] = np.full(len(L.tta), np.nan)
    L.setpoint_missing = True
    step, err = StepTab(QThreadPool.globalInstance()), PidErrorTab(QThreadPool.globalInstance())
    for tab in (step, err):
        tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
        tab._run(wait=True)
    assert all('no setpoint' in c.segs.text() for c in step.cards)
    assert all('no setpoint' in sd.text() for _, sd in err.hist)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(step)
    shiboken6.delete(err)


def test_the_pid_columns_named_as_the_firmware_names_them(app):
    # the Octave window's labels per firmware: INAV logs P, I, D and its control derivative, Rotorflight P, I, D, F,
    # KISS P, I, D; the tab said P, I, D, D max, F whatever the log
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.step_tab import StepTab

    tab = StepTab(QThreadPool.globalInstance())
    for fw, want in (('Betaflight', 'P, I, D, D max, F'), ('EmuFlight', 'P, I, D, D max, F'), ('INAV', 'P, I, D, cD'),
                     ('Rotorflight', 'P, I, D, F'), ('KISS', 'P, I, D')):
        L = chirp_flight()
        L.fw_type = fw
        tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
        tab._run(wait=True)
        assert tab.cards[0].head.text().startswith(want + '  ·'), (fw, tab.cards[0].head.text())
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_rotorflight_band_is_for_rotorflight_flights_alone(app):
    # a Rotorflight flight set the band's start to 20 deg/s and it stayed for the Betaflight flight shown next; a
    # value typed for a Rotorflight flight went back to 20 at the next one
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.step_tab import StepTab

    bf, rf, rf2 = chirp_flight(), chirp_flight(), chirp_flight()
    rf.fw_type = rf2.fw_type = 'Rotorflight'
    trim = (2.0, bf.tta[-1] / 1e6 - 1)
    tab = StepTab(QThreadPool.globalInstance())
    tab.set_flight(bf, trim)
    assert tab.rmin.value() == 40
    tab.rmin.setValue(60)
    tab.set_flight(rf, trim)
    assert tab.rmin.value() == 20
    tab.rmin.setValue(30)
    tab.set_flight(rf2, trim)
    assert tab.rmin.value() == 30
    tab.set_flight(bf, trim)
    assert tab.rmin.value() == 60
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_latency_method_and_a_band_left_as_it_was_compute_nothing(app):
    # both latencies are in the result: the other one is drawn. A band box left without a change computed again too
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.step_tab import StepTab

    L = chirp_flight()
    tab = StepTab(QThreadPool.globalInstance())
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    n, r = tab.token, tab.res[0]['axes'][0]
    assert 'ms' in tab.cards[0].vals['Latency'].text() and r['m']['latency'] != pytest.approx(r['xcorr'])
    tab.lat.setCurrentIndex(1)
    assert tab.token == n and tab.cards[0].vals['Latency'].text() == f'{r["xcorr"]:.1f} ms'
    tab.lat.setCurrentIndex(0)
    assert tab.token == n and tab.cards[0].vals['Latency'].text() == f'{r["m"]["latency"]:.1f} ms'
    tab.rmin.editingFinished.emit()
    assert tab.token == n
    tab.rmin.setValue(45)
    tab.rmin.editingFinished.emit()
    assert tab.token == n + 1
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_a_stick_limit_typed_before_any_flight_computes_nothing(app):
    # the PID error tab's box ran a computation on no flight: AttributeError, 'NoneType' object has no attribute 'name'
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import PidErrorTab

    tab = PidErrorTab(QThreadPool.globalInstance())
    tab.max_stick.setValue(150)
    tab.max_stick.editingFinished.emit()
    assert tab.token == 0
    L = chirp_flight()
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    n = tab.token
    tab.max_stick.editingFinished.emit()
    assert tab.token == n
    tab.max_stick.setValue(200)
    tab.max_stick.editingFinished.emit()
    assert tab.token == n + 1
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
