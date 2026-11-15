"""Saving the window as a picture (PSsaveFig), saving the controls' settings (PSsaveSettings) and remembering the
folder logs were opened from."""
import datetime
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


def _window(tmp_path):
    from PySide6.QtCore import QSettings

    from pidscope.gui.main_window import MainWindow

    return MainWindow(settings=QSettings(str(tmp_path / 'pidscope.ini'), QSettings.IniFormat))


def test_save_picture_next_to_the_log(app, tmp_path):
    logs = tmp_path / 'logs'
    logs.mkdir()
    w = _window(tmp_path)
    w._loaded(str(logs / 'btfl_001.bbl'), [chirp_flight()])
    day = datetime.date.today().isoformat()
    p1, p2 = w.save_picture(), w.save_picture()
    folder = logs / f'PS_FIGS_{day}'
    assert p1 == str(folder / f'PS_FIGS_{day}-1.png') and p2 == str(folder / f'PS_FIGS_{day}-2.png')
    assert os.path.getsize(p1) > 1000 and 'saved' in w.status.text()
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()


def test_settings_saved_and_read_back(app, tmp_path):
    w = _window(tmp_path)
    w.spectra_tab.smooth.setCurrentIndex(4)
    w.log_tab.ymax.setValue(300)
    w.step_tab.ycorr.setChecked(True)
    w.save_settings()
    w.close()
    v = _window(tmp_path)  # a new start reads them
    assert v.spectra_tab.smooth.currentIndex() == 4 and v.log_tab.ymax.value() == 300
    assert v.step_tab.ycorr.isChecked()
    v.close()


def test_settings_that_do_not_fit_the_controls_do_not_stop_the_start(app, tmp_path):
    # the values are kept by their place among a tab's controls: a control changed between versions under the same
    # count (a number saved where a list is now) raised ValueError while the window was being built, at every start
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QComboBox

    w = _window(tmp_path)
    w.spectra_tab.smooth.setCurrentIndex(4)
    w.log_tab.ymax.setValue(300)
    w.save_settings()
    ws = w._controls(w.spectra_tab)
    w.close()
    k = ws.index(w.spectra_tab.smooth)
    other = next(i for i, c in enumerate(ws) if isinstance(c, QComboBox) and i != k)
    s = QSettings(str(tmp_path / 'pidscope.ini'), QSettings.IniFormat)
    s.setValue(f'Spectra/{k}', '0.5')  # a number box's value where the list is
    s.setValue(f'Spectra/{other}', 99)  # an entry the list no longer has
    s.setValue('Step response/count', 'many')
    s.sync()
    v = _window(tmp_path)
    assert v.spectra_tab.smooth.currentIndex() == 2  # as built
    assert ws_index(v, other) >= 0  # not left on no entry
    assert v.log_tab.ymax.value() == 300  # the rest read back
    v.close()


def ws_index(w, k):
    return w._controls(w.spectra_tab)[k].currentIndex()


def test_the_open_dialog_starts_where_logs_came_from(app, tmp_path):
    w = _window(tmp_path)
    assert w.start_folder() == os.path.expanduser('~')
    w._loaded(str(tmp_path / 'logs' / 'btfl_001.bbl'), [chirp_flight()])
    w.close()
    assert _window(tmp_path).start_folder() == str(tmp_path / 'logs')


def test_support_opens_the_authors_page(app, tmp_path, monkeypatch):
    # the Octave window's Support PIDscope: the Buy Me a Coffee page in the browser; the smoke test, which clicks
    # every button, leaves it alone (it would open a browser on every run)
    from PySide6.QtGui import QDesktopServices

    from pidscope.gui import smoke

    opened = []
    monkeypatch.setattr(QDesktopServices, 'openUrl', lambda url: opened.append(url.toString()) or True)
    w = _window(tmp_path)
    w.support_btn.click()
    assert opened == ['https://buymeacoffee.com/dzikus']
    assert w.support_btn.objectName() in smoke.SKIP_BUTTONS
    w.close()


def test_a_flight_logged_too_slowly_says_so(app, tmp_path):
    # ArduPilot logs RATE at 10 Hz unless ATTITUDE_FAST is set (both local .bin logs): every spectrum and step response
    # of it computed without a word that 10 Hz shows nothing past 5 Hz
    w = _window(tmp_path)
    L = chirp_flight()
    L.lograte = 0.01
    w._loaded('/logs/00000001.BIN', [L])
    assert 'logged at 10 Hz' in w.status.text() and '00000001.BIN' in w.status.text()
    w._loaded('/logs/btfl_001.bbl', [chirp_flight()])  # 2 kHz: nothing to say
    assert w.status.text() == ''
    w.pool.waitForDone(60000)
    app.processEvents()
    w.close()
