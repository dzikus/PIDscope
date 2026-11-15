"""A tab computes again only for something new: not for a range left as it was, not for a range it does not read,
and not a job a newer one has made needless. A new flight is drawn in its own view, not the last one's zoom."""
import os
import threading

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pg = pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402
from test_gui_zoom import _wheel  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _window(tmp_path, flights):
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow

    w = MainWindow(settings=QSettings(str(tmp_path / 'p.ini'), QSettings.IniFormat))
    w._loaded('btfl_001.bbl', flights)
    return w


def _close(app, w):
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_a_range_left_as_it_was_computes_nothing(app, tmp_path):
    # a range box left without a change says "editing finished": every tab was owed the range and computed again
    # when shown (Autotune's search among them)
    w = _window(tmp_path, [chirp_flight()])
    t = w.spectra_tab
    w.tabs.setCurrentWidget(t)
    n = t.token
    seen = []
    w.log_tab.trimChanged.connect(lambda *a: seen.append(a))
    w.log_tab._spin_changed()
    assert not seen and t.token == n and 'trim' not in w.pending.get(w.step_tab, ())
    w.log_tab.t0.setValue(3.0)
    w.log_tab._spin_changed()
    assert seen == [(3.0, w.log_tab.trim()[1])] and t.token == n + 1 and t.trim[0] == 3.0
    w.log_tab._spin_changed()  # and left again
    assert len(seen) == 1 and t.token == n + 1
    _close(app, w)


def test_the_same_range_given_again_computes_nothing(app):
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import StatsTab

    t = StatsTab(QThreadPool.globalInstance())
    t.set_flight(chirp_flight(), (2.0, 8.0))
    n = t.token
    t.set_trim(2.0, 8.0)
    assert t.token == n
    t.set_trim(2.0, 7.0)
    assert t.token == n + 1
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()


def test_freq_x_throttle_does_not_follow_the_range(app, tmp_path):
    # its maps are of the whole flight: a new range in the Log tab computed its four maps again, the same ones
    a, b = chirp_flight(), chirp_flight()
    w = _window(tmp_path, [a, b])
    t = w.throttle_tab
    w.tabs.setCurrentWidget(t)
    n = t.token
    w.log_tab.t0.setValue(3.0)
    w.log_tab._spin_changed()
    assert t.token == n and t.trim[0] == 3.0
    # a flight ticked and the range changed while another tab is shown: the comparison is still drawn, once
    w.tabs.setCurrentWidget(w.log_tab)
    from PySide6.QtCore import Qt
    w.list.item(1).setCheckState(Qt.Checked)
    w.log_tab.t0.setValue(4.0)
    w.log_tab._spin_changed()
    assert t.token == n
    w.tabs.setCurrentWidget(t)
    assert t.token == n + 1 and len(t.compare) == 2 and t.heads[0].log.count() == 2
    _close(app, w)


def test_a_job_made_needless_is_taken_off_the_queue(app):
    # arrow keys down five flights queued five whole computations on the pool's two threads, the wanted one last
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QWidget

    from pidscope.gui.worker import AnalysisTab, Job

    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    gate = threading.Event()
    pool.start(Job(gate.wait))  # the pool's one thread is busy
    ran = []

    class Tab(QWidget, AnalysisTab):
        def __init__(self):
            super().__init__()
            self.init_analysis(pool)
            self.shown = []

        def compute(self, L, trim):
            ran.append(trim)
            return trim

        def show_result(self, res):
            self.shown.append(res)

    t = Tab()
    alive = len(Job._alive)
    try:
        t.set_flight(chirp_flight(), (2.0, 8.0))
        t.set_trim(2.0, 7.0)
        t.set_trim(2.0, 6.0)
        waiting = len(Job._alive) - alive
    finally:
        gate.set()  # whatever happened above: a thread left waiting holds the process at its end
        pool.waitForDone(60000)
    app.processEvents()
    assert waiting == 1  # the two no longer wanted are gone, not kept for good
    assert ran == [(2.0, 6.0)] and t.shown == [(2.0, 6.0)]


def test_a_failed_job_does_not_keep_its_flight(app):
    # every error was kept for good with its traceback, whose frames hold the flight it computed on
    import gc
    import weakref

    from pidscope.gui.worker import Job

    class Flight:
        pass

    def compute(L):
        raise ValueError(f'no data in {L!r:.5}')

    L = Flight()
    ref = weakref.ref(L)
    got = []
    job = Job(lambda L=L: compute(L))
    job.signals.done.connect(lambda token, res: got.append(res))
    job.run()
    assert isinstance(got[0], ValueError) and Job.failed[-1] is got[0]
    del L, job
    got.clear()
    gc.collect()
    assert ref() is None
    for _ in range(3 * Job.FAILED_KEPT):
        Job(lambda: 1 / 0).run()
    assert len(Job.failed) == Job.FAILED_KEPT  # the last few, for the smoke test, which empties it as it goes
    Job.failed.clear()


def _spectrum(n):
    """A motors result of one motor whose spectrum runs to n Hz."""
    f = np.arange(1.0, n)
    coh = [dict(f=f, Cxy=[np.full(f.size, 0.5)]) for _ in range(3)]
    return dict(noisiest=0, quietest=0, rms_db=[0.0], spread=0.0, nMotors=1, fMax=n,
                motor_spec=[(f, 10 * np.sin(f / 20))], coherence=coh)


def test_a_new_flight_is_not_drawn_in_the_last_ones_zoom(app):
    # zoomed in on one flight, the next was drawn in that view (a corner of it, or nothing), and the wheel went no
    # further out than the first one's range
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.flight_tabs import MotorsTab

    t = MotorsTab(QThreadPool.globalInstance())
    t.resize(1200, 800)
    t.show()
    a, b = chirp_flight(), chirp_flight()
    t.flight, t.trim = a, (2.0, 8.0)
    t.token += 1
    t._done(t.token, _spectrum(500))
    app.processEvents()
    vb = t.psd.getPlotItem().vb
    whole = vb.viewRange()[0]
    _wheel(app, t.psd, vb, 6)
    zoomed = vb.viewRange()[0]
    assert zoomed[1] - zoomed[0] < 0.5 * (whole[1] - whole[0])
    # the same flight computed again (a setting of the tab): the view stays where the mouse left it
    t.token += 1
    t._done(t.token, _spectrum(500))
    app.processEvents()
    assert vb.viewRange()[0] == pytest.approx(zoomed)
    # another flight, twice as wide: all of it in view, and the wheel reaches no further than that
    t.set_flight(b, (2.0, 8.0))
    t._done(t.token, _spectrum(1000))
    app.processEvents()
    x0, x1 = vb.viewRange()[0]
    assert x0 <= 1 and x1 >= 999
    _wheel(app, t.psd, vb, 3)
    _wheel(app, t.psd, vb, -20)
    out = vb.viewRange()[0]
    assert out[0] <= 5 and out[1] >= 995 and out[1] - out[0] < 1.1 * (x1 - x0)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    t.close()


def test_the_test_signal_is_computed_off_the_windows_thread_and_once_when_shown(app, tmp_path):
    # its filters ran on the window's own thread (0.3 to 0.6 s an axis of a 4 min flight with a dynamic lowpass, at
    # every box ticked), and twice when the tab was shown for a flight picked meanwhile: for the last flight first
    from pidscope.gui import test_signal_tab

    a, b = chirp_flight(), chirp_flight()
    w = _window(tmp_path, [a, b])
    w.resize(1400, 900)
    w.show()
    t = w.test_tab
    where = []
    compute = t.compute
    t.compute = lambda L, trim, **kw: where.append((L, threading.current_thread())) or compute(L, trim, **kw)
    w.tabs.setCurrentWidget(t)
    for _ in range(3):
        w.pool.waitForDone(60000)
        app.processEvents()
    assert [L for L, _ in where] == [a] and where[0][1] is not threading.main_thread()
    assert len(t.psd.getPlotItem().listDataItems()) == 2
    # another flight picked and a Filters field changed while the tab is hidden: one run when it is shown, the new one
    w.tabs.setCurrentWidget(w.filters_tab)
    w.list.setCurrentRow(1)
    w.filters_tab.w['dterm_lpf1'][1].setValue(w.filters_tab.w['dterm_lpf1'][1].value() + 10)
    for _ in range(3):
        w.pool.waitForDone(60000)
        app.processEvents()
    assert len(where) == 1 and t.stale
    w.tabs.setCurrentWidget(t)
    for _ in range(3):
        w.pool.waitForDone(60000)
        app.processEvents()
    assert [L for L, _ in where] == [a, b] and not t.stale
    assert test_signal_tab.TestSignalTab.USES_TRIM  # its trace is cut around the middle of the range
    _close(app, w)


def test_closing_does_not_wait_for_what_only_waits_for_a_thread(app, tmp_path):
    # the window stayed up, not answering, until every analysis was done, the ones still waiting for a thread among
    # them (30 s at most), and the advisor's own pool was not looked at; closed, it is hidden at once, what has not
    # started is dropped, and what runs is waited for
    from pidscope.gui.worker import Job

    w = _window(tmp_path, [chirp_flight()])
    w.show()
    for _ in range(3):
        w.pool.waitForDone(60000)
        w.filters_tab.advice_pool.waitForDone(60000)
        app.processEvents()
    gate, seen, ran = threading.Event(), [], []
    busy = [Job(lambda: (seen.append(w.isVisible()), gate.wait(), ran.append('running'))) for _ in range(2)]
    for j in busy:  # both of the window's threads at work
        w.pool.start(j)
    advice = Job(lambda: (gate.wait(), ran.append('advice')))
    w.filters_tab.advice_pool.start(advice)
    waiting = [Job(lambda: ran.append('waiting')) for _ in range(3)]
    for j in waiting:
        w.pool.start(j)
    threading.Timer(0.3, gate.set).start()
    try:
        w.close()
    finally:
        gate.set()
    assert not w.isVisible()
    assert sorted(ran) == ['advice', 'running', 'running']  # those at work were let finish, the others never ran
    assert w.pool.activeThreadCount() == 0 and w.filters_tab.advice_pool.activeThreadCount() == 0
