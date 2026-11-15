"""A computation that raised in the Step response, PID error and Stats tabs: the tab dropped the error and kept the
last flight's plots (or empty axes), no word of why. As in Freq x Throttle, the plots are emptied and the reason
shown."""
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


def _drawn(tab):
    """What the tab's plots carry besides text."""
    return [it for p in tab.findChildren(pg.PlotWidget) for it in p.getPlotItem().items
            if not isinstance(it, pg.TextItem)]


def _shown(tab):
    """Every text the tab shows, its labels and the text on its plots, the wrapping undone."""
    from PySide6.QtWidgets import QLabel

    texts = [lab.text() for lab in tab.findChildren(QLabel)]
    # on every view's plots, a PlotWidget's or a layout's (the Spectrogram's three)
    texts += [it.textItem.toPlainText() for v in tab.findChildren(pg.GraphicsView) for it in v.scene().items()
              if isinstance(it, pg.TextItem)]
    return [' '.join(t.split()) for t in texts]


@pytest.mark.parametrize('name', ['step', 'piderr', 'stats'])
def test_a_computation_that_failed_says_so_instead_of_the_last_plots(app, monkeypatch, name):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui import flight_tabs, step_tab
    from pidscope.gui.worker import Job

    pool = QThreadPool.globalInstance()
    tab = dict(step=step_tab.StepTab, piderr=flight_tabs.PidErrorTab, stats=flight_tabs.StatsTab)[name](pool)
    L = chirp_flight()
    tab.set_flight(L, (2.0, L.tta[-1] / 1e6 - 1))
    tab._run(wait=True)
    pool.waitForDone(60000)
    assert _drawn(tab)

    def fail(*a, **k):
        raise IndexError('no segment')

    monkeypatch.setattr(step_tab, 'compute', fail) if name == 'step' else monkeypatch.setattr(tab, 'compute', fail)
    tab._run(wait=True)
    assert not _drawn(tab)
    assert any('could not compute' in s and 'no segment' in s for s in _shown(tab)), _shown(tab)
    Job.failed.clear()  # made here: not one for a smoke test later in this process
    pool.waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


@pytest.mark.parametrize('name', ['step', 'piderr', 'stats', 'motors', 'spectra', 'spectrogram', 'chirp'])
def test_a_range_of_no_sample_says_so(app, name):
    # a 0.13 s section: the default range, 2 s off the start and 1 s off the end, is 2.0 to -0.9 s and holds nothing;
    # the tabs drew empty axes without a word (a public log of 8 sections, two of them that short). After a flight
    # with data: Spectra kept its curves beside the reason, Spectrogram put it in its unwrapped readout (the window
    # 1640 px wide)
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core.step import default_trim
    from pidscope.gui import chirp_tab, flight_tabs, spectra_tab, spectrogram_tab, step_tab

    pool = QThreadPool.globalInstance()
    tab = dict(step=step_tab.StepTab, piderr=flight_tabs.PidErrorTab, stats=flight_tabs.StatsTab,
               motors=flight_tabs.MotorsTab, spectra=spectra_tab.SpectraTab, spectrogram=spectrogram_tab.SpectrogramTab,
               chirp=chirp_tab.ChirpTab)[name](pool)
    good = chirp_flight()
    tab.set_flight(good, default_trim(good))
    tab._run(wait=True)
    pool.waitForDone(60000)
    app.processEvents()
    L = chirp_flight()
    keep = L.tta < L.tta[0] + 130_000
    L.tta = L.tta[keep]
    L.T = {k: (v[keep] if hasattr(v, '__len__') and len(v) == len(keep) else v) for k, v in L.T.items()}
    tab.set_flight(L, default_trim(L))
    tab._run(wait=True)
    pool.waitForDone(60000)
    app.processEvents()
    shown = _shown(tab)
    if name == 'spectrogram':
        assert all(img.image is None for img in tab.imgs) and 'sample' not in tab.readout.text()
    else:
        assert not _drawn(tab)
    assert any('no sample between 2.0 and -0.9 s' in s and 'Log tab' in s and 'could not compute' not in s
               for s in shown), shown
    if name == 'chirp':  # the last flight's measured step and model went with its plots
        assert tab.info.text() == '' and tab.id is None
    shiboken6.delete(tab)


def _short(L):
    keep = L.tta < L.tta[0] + 130_000
    L.tta = L.tta[keep]
    L.T = {k: (v[keep] if hasattr(v, '__len__') and len(v) == len(keep) else v) for k, v in L.T.items()}
    return L


@pytest.mark.parametrize('short_first', [True, False])
@pytest.mark.parametrize('name', ['step', 'piderr', 'stats', 'spectra'])
def test_a_short_flight_compared_with_others_says_why_it_is_empty(app, name, short_first):
    # a range of no sample said so for the whole tab when only the highlighted flight had none: a ticked flight with
    # data was not drawn either (it was before). Drawn, the short one was empty without a word: Step said "no steps
    # in the band", the others nothing
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.core.step import default_trim
    from pidscope.gui import flight_tabs, spectra_tab, step_tab, theme

    pool = QThreadPool.globalInstance()
    tab = dict(step=step_tab.StepTab, piderr=flight_tabs.PidErrorTab, stats=flight_tabs.StatsTab,
               spectra=spectra_tab.SpectraTab)[name](pool)
    short, good = _short(chirp_flight()), chirp_flight()
    flights = [(theme.LOGS[0], 'short', short, default_trim(short)), (theme.LOGS[1], 'good', good, default_trim(good))]
    if not short_first:
        flights.reverse()
    tab.set_compare(flights, run=False)
    tab.set_flight(flights[0][2], flights[0][3])
    tab._run(wait=True)
    pool.waitForDone(60000)
    app.processEvents()
    assert tab.res is not None and _drawn(tab)
    shown = _shown(tab)
    assert any('no sample' in s for s in shown), shown
    if short_first:  # the long flight's yaw has no step in its band, rightly said so when it is the highlighted one
        assert not any('no steps in the band' in s for s in shown), shown
    shiboken6.delete(tab)
