"""The Chirp tab as the measurement behind Autotune: the Bode plots, coherence and trusted band; the step measured and
the model's with the flown gains, and that loop's margins. No gain sliders (Autotune's CUSTOM column does that for
all three axes)."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_chirp_measurement(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.chirp_tab import ChirpTab

    L = chirp_flight()
    tab = ChirpTab(QThreadPool.globalInstance())
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    assert [i.name() for i in tab.step.listDataItems()] == ['measured', 'model, flown gains']
    assert 'phase margin' in tab.info.text() and 'trusted to' in tab.band_lbl.text()
    # flown with ADRC (Betaflight PR #15400, pid_type 1): the header's PID fields hold its own parameters, so there
    # is no flown PID loop to model; the measured step stays
    L.setup_info = L.setup_info + [('pid_type', '1')]
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    assert [i.name() for i in tab.step.listDataItems()] == ['measured'] and 'ADRC' in tab.info.text()
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
