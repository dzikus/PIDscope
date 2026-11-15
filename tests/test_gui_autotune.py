"""The Autotune tab's table (PSautotuneUI): the gains as flown, CALM, NORMAL and EXPERT side by side, and a CUSTOM
column to type or step gains into and see their step, phase margin, Ms and overshoot; a copy button per column."""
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


def _tab():
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.autotune_tab import AutotuneTab

    L = chirp_flight()
    t = AutotuneTab(QThreadPool.globalInstance())
    t.flight, t.trim = L, (2.0, L.tta[-1] / 1e6 - 1)
    t._check_model()
    t._run(wait=True)
    return t


def _gain(r, k):
    return str(int(r.gains[k] + 0.5))


def test_every_preset_beside_the_flown_gains(app):
    import shiboken6

    t = _tab()
    roll = t.cards[0]
    assert roll.cells[('P', 'flown')].text() == '45' and roll.cells[('D', 'flown')].text() == '20'
    for p, rep in t.reps.items():
        r = rep['axes'][0]['result']
        assert roll.cells[('P', p)].text() == _gain(r, 'P') and roll.cells[('PM', p)].text().endswith('°')
    # D proposed under the flown 20: tinted as lower
    from pidscope.gui import theme
    assert theme.LOWER in roll.cells[('D', 'EXPERT')].styleSheet()
    # presets landing on the same gains (all three, on this chirp): one curve, named for each
    groups = {}
    for p, rep in t.reps.items():
        groups.setdefault(tuple(_gain(rep['axes'][0]['result'], k) for k in 'PID'), []).append(p)
    names = [i.name() for i in roll.plot.listDataItems()]
    assert names == ['flown'] + [' = '.join(v) for v in groups.values()] + ['custom']
    assert any(len(v) > 1 for v in groups.values())
    # pitch was not measured: nothing to type into
    assert not t.cards[1].custom['P'].isEnabled()
    shiboken6.delete(t)


def test_custom_gains_typed_show_their_step_and_margins(app):
    import shiboken6
    from PySide6.QtGui import QGuiApplication

    from pidscope.gui import theme

    t = _tab()
    roll = t.cards[0]
    assert [roll.custom[k].value() for k in ('P', 'I', 'D', 'FF')] == [45, 60, 20, 0]  # starts at the flown gains
    roll.custom['P'].setValue(roll.custom['P'].value() + 5)
    assert roll.cells[('PM', 'CUSTOM')].text().endswith('°') and 'Ms' in roll.custom_info.text()
    assert 'custom' in [i.name() for i in roll.plot.listDataItems()]
    assert theme.BAD not in roll.custom_info.styleSheet()
    # every gain at the top of its range: 20° of phase margin, Ms 2.9, and the line says so in red
    for k in 'PID':
        roll.custom[k].setValue(250)
    assert theme.BAD in roll.custom_info.styleSheet() and 'phase margin under 30°' in roll.custom_info.text()
    # one click copies a column; its tooltip shows what it copies, CUSTOM's following the boxes
    b = t.copy_btns['CUSTOM']
    assert 'set p_roll = 250' in b.toolTip() and '# Pitch refused' in b.toolTip()
    roll.custom['I'].setValue(111)
    assert 'set i_roll = 111' in b.toolTip()
    b.click()
    text = QGuiApplication.clipboard().text()
    assert text == b.toolTip() and 'typed by hand' in text and 'Copied' in b.text()
    t.copy_btns['CALM'].click()
    assert 'phase margin target 72.5' in QGuiApplication.clipboard().text()
    # a preset no axis reaches has nothing to copy
    for a in t.reps['NORMAL']['axes']:
        a['result'] = None
    t._refresh_copy()
    assert not t.copy_btns['NORMAL'].isEnabled() and 'no tune' in t.copy_btns['NORMAL'].toolTip()
    shiboken6.delete(t)


def test_the_sliders_set_the_custom_column(app):
    import shiboken6

    t = _tab()
    roll, pitch = t.cards[0], t.cards[1]
    import numpy as np

    def curve(name):
        return next(i for i in roll.plot.listDataItems() if i.name() == name).yData

    assert np.allclose(curve('custom'), curve('flown'))  # all at 1.00: the flown tune
    t.sliders['damping'].setValue(150)  # D half again, on the flown gains
    assert [roll.custom[k].value() for k in ('P', 'I', 'D', 'FF')] == [45, 60, 30, 0]
    assert not np.allclose(curve('custom'), curve('flown'))  # the predicted step follows
    assert 'set d_roll = 30' in t.copy_btns['CUSTOM'].toolTip()
    roll.custom['P'].setValue(50)  # a box typed into after the sliders
    assert roll.custom['P'].value() == 50 and roll.custom['D'].value() == 30
    t.sliders['master'].setValue(120)  # moved again: the sliders set every box anew
    assert [roll.custom[k].value() for k in ('P', 'I', 'D')] == [54, 72, 36]
    assert not pitch.custom['P'].isEnabled()  # nothing measured on pitch
    t.reset_sliders.click()
    assert all(s.value() == 100 for s in t.sliders.values())
    assert [roll.custom[k].value() for k in ('P', 'I', 'D')] == [45, 60, 20]
    shiboken6.delete(t)


def test_nothing_of_the_last_flight_is_copied_while_the_next_is_measured(app, monkeypatch):
    # another flight being measured (or one that could not be), a slider moved switched Copy back on with the last
    # flight's gains, and "Could not analyse this log" stood over the last flight's table
    import threading

    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.autotune import report
    from pidscope.gui.worker import Job

    t = _tab()
    assert t.copy_btns['EXPERT'].isEnabled() and t.cards[0].cells[('P', 'flown')].text() == '45'
    pool = QThreadPool()
    pool.setMaxThreadCount(1)
    gate = threading.Event()
    pool.start(Job(gate.wait))  # the next flight's measurement waits behind this
    t.pool = pool
    try:
        t.set_flight(chirp_flight(), t.trim)
        t.sliders['master'].setValue(120)  # moved meanwhile
        copying = [b.isEnabled() for b in t.copy_btns.values()]
        t._copy('CUSTOM')  # and nothing to copy
    finally:
        gate.set()
        pool.waitForDone(60000)
    app.processEvents()
    assert not any(copying)
    assert t.copy_btns['EXPERT'].isEnabled()  # the new flight's answer is in
    monkeypatch.setattr(report, 'build', lambda *a, **k: 1 / 0)
    t._run(wait=True)
    assert 'Could not analyse' in t.headline.text() and t.rep is None
    assert t.cards[0].cells[('P', 'flown')].text() != '45' and not any(b.isEnabled() for b in t.copy_btns.values())
    Job.failed.clear()
    shiboken6.delete(t)


def test_a_tab_deleted_takes_its_flight_with_it(app):
    # a job is kept by the pool it ran in, and the lambda its answer came through kept the tab, its flight and its
    # results for good
    import gc
    import weakref

    import shiboken6

    from PySide6.QtCore import QThreadPool

    t = _tab()
    t._run()  # in the pool, as the window runs it
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    assert t.rep is not None
    flight, tab = weakref.ref(t.flight), weakref.ref(t)
    shiboken6.delete(t)
    del t
    gc.collect()
    assert tab() is None and flight() is None
