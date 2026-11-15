"""The suite's own settings folder. The window keeps its last folder and size in QSettings('PIDscope',
'pidscope-py'), on Linux ~/.config/PIDscope/pidscope-py.conf: the file the program itself reads, which every run
of the suite used to overwrite.

And no window left behind by a test (windows_deleted)."""
import os
import shutil
import sys
import tempfile

import pytest

# before Qt first asks for its config path, and inherited by the tests' subprocesses
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='pidscope-tests-')


def pytest_unconfigure(config):
    # here, not at exit: pytest-xdist's workers leave without running atexit
    shutil.rmtree(os.environ['XDG_CONFIG_HOME'], ignore_errors=True)


@pytest.fixture(autouse=True)
def windows_deleted():
    """Every window a test made is deleted once the test is done. Closed, a window lives on (the slots of its own
    signals hold it): 170 MB each and 7600 widgets, on every one of which the next window's style sheet is set again.
    The fifth window of a process took 45 s to build where the first took 8, test_gui.py's 36 tests 16 minutes, and
    four workers' windows the laptop's memory. Deleted, each builds as the first and the process stays small."""
    yield
    widgets = sys.modules.get('PySide6.QtWidgets')
    app = widgets and widgets.QApplication.instance()
    if not app:
        return  # a test without a window: Qt is not loaded for its sake
    import gc

    from PySide6.QtCore import QEvent, QThreadPool

    # the jobs still running first: their answers go to tabs that are still there
    pools, w, tab = [QThreadPool.globalInstance()], None, None
    for w in app.topLevelWidgets():
        for tab in (w, getattr(w, 'filters_tab', None)):
            if getattr(tab, 'advice_pool', None) is not None:
                pools.append(tab.advice_pool)
    for pool in pools:
        pool.waitForDone(120000)
    app.processEvents()
    # the windows themselves. Not pyqtgraph's own top-level widgets, its plots' menus and the bare QWidgets inside
    # them: those belong to the menus' actions, which delete them again (a crash); they go with their plots, once
    # Python collects those
    for w in app.topLevelWidgets():
        if w.parent() is None and type(w) is not widgets.QWidget and not isinstance(w, widgets.QMenu):
            w.deleteLater()
    del w, tab, pools
    for _ in range(2):
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
        gc.collect()
