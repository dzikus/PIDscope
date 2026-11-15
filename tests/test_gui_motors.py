"""The Motors tab's motor boxes (as Octave's M1-M4 on the Freq x Time window): each motor on or off on the command
noise and the coherence plots."""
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


def _shown(tab):
    names = [i.name() for i in tab.psd.getPlotItem().listDataItems()]
    return names, len(tab.coh.getPlotItem().listDataItems())


def test_each_motor_switched_off_and_on(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import MotorsTab

    L = chirp_flight()
    rng = np.random.default_rng(1)
    for m in range(4):
        L.T[f'motor_{m}_'] = 30 + 5 * rng.standard_normal(len(L.tta))
    tab = MotorsTab(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    assert _shown(tab) == (['motor 1', 'motor 2', 'motor 3', 'motor 4'], 4)
    tab.motor_on[1].setChecked(False)
    assert _shown(tab) == (['motor 1', 'motor 3', 'motor 4'], 3)
    tab.motor_on[1].setChecked(True)
    assert _shown(tab)[1] == 4
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def _oklab(colour):
    """OKLab of a QColor (Ottosson's matrices), x100: a distance of 15 or more reads as another colour."""
    c = np.array([colour.redF(), colour.greenF(), colour.blueF()])
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    lms = np.cbrt(np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                            [0.2119034982, 0.6806995451, 0.1073969566],
                            [0.0883024619, 0.2817188376, 0.6299787005]]) @ c)
    return 100 * np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                           [1.9779984951, -2.4285922050, 0.4505937099],
                           [0.0259040371, 0.7827717662, -0.8086757660]]) @ lms


def test_the_four_motor_lines_are_told_apart(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import MotorsTab

    L = chirp_flight()
    rng = np.random.default_rng(1)
    for m in range(4):
        L.T[f'motor_{m}_'] = 30 + 5 * rng.standard_normal(len(L.tta))
    tab = MotorsTab(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    # the four lines lie on one another: two greens side by side could not be told apart
    lab = [_oklab(i.opts['pen'].color()) for i in tab.psd.getPlotItem().listDataItems()]
    assert len(lab) == 4
    gaps = [np.linalg.norm(lab[i] - lab[j]) for i in range(4) for j in range(i + 1, 4)]
    assert min(gaps) >= 15, gaps
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_a_motor_has_one_colour_in_the_log_and_the_motors_tab(app):
    # the Motors tab's colours everywhere a motor is drawn
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import MotorsTab
    from pidscope.gui.log_tab import LogTab

    L = chirp_flight()
    rng = np.random.default_rng(1)
    for m in range(4):
        L.T[f'motor_{m}_'] = 30 + 5 * rng.standard_normal(len(L.tta))
    tab = MotorsTab(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    log = LogTab()
    log.set_flight(L)
    in_motors = [i.opts['pen'].color().name() for i in tab.psd.getPlotItem().listDataItems()]
    in_log = {i.name(): i.opts['pen'].color().name() for i in log.plots[3].listDataItems()}
    assert [in_log[f'motor_{m}_'] for m in range(4)] == in_motors
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
    shiboken6.delete(log)


def test_the_spectrum_is_the_whole_width(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import MotorsTab

    L = chirp_flight()
    rng = np.random.default_rng(1)
    for m in range(4):
        L.T[f'motor_{m}_'] = 30 + 5 * rng.standard_normal(len(L.tta))
    tab = MotorsTab(QThreadPool.globalInstance())
    tab.resize(1400, 900)
    tab.show()
    tab.set_flight(L, (1.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    app.processEvents()
    # the spectrum takes the width, as the coherence under it
    assert abs(tab.psd.width() - tab.coh.width()) < 4
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
