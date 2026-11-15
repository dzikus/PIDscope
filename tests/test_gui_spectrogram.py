"""The Spectrogram tab's overlays (PSfreqTime): motor lines estimated from the spectrum's peaks ("RPM est."), for a
log without RPM data; the dynamic notches, which need the FFT_FREQ debug, saying so when the log has none."""
import os

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_rpm_estimated_from_the_spectrum_without_rpm_data(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui import theme
    from pidscope.gui.spectrogram_tab import SpectrogramTab

    L = chirp_flight()  # no eRPM, no RPM_FILTER debug
    t = L.tta / 1e6
    for a in range(3):  # a motor line at 200 Hz
        L.T[f'gyroADC_{a}_'] = np.asarray(L.T[f'gyroADC_{a}_'], float) + 30 * np.sin(2 * np.pi * 200 * t)
    tab = SpectrogramTab(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, t[-1] - 1.0))
    tab._run(wait=True)
    assert tab.res['motors'] is None and tab.show_est.isEnabled()
    before = len(tab.lines[0])
    tab.show_est.setChecked(True)
    est = tab.lines[0][before:]
    assert len(est) == 3  # harmonics 1 to 3, no outline under them: a colour away from the map's every colour
    assert {line.opts['pen'].color().name() for line in est} == {theme.overlay(theme.HEAT_CMAP)['est']}
    y = est[0].yData[np.isfinite(est[0].yData)]
    assert y.size and abs(np.median(y) - 200) < 10
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


def test_the_greyed_notches_say_why_on_a_hover_only(app):
    import shiboken6
    from PySide6.QtCore import QThreadPool
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolTip

    from pidscope.gui.spectrogram_tab import SpectrogramTab

    L = chirp_flight()
    t = L.tta / 1e6
    tab = SpectrogramTab(QThreadPool.globalInstance())
    tab.resize(1500, 900)
    tab.show()
    tab.set_flight(L, (1.0, t[-1] - 1.0))
    tab._run(wait=True)
    app.processEvents()
    # no FFT_FREQ debug in this log: the box is greyed
    assert not tab.show_notches.isEnabled()
    assert not tab.motor_mode.isEnabled() and 'RPM' in tab.motor_mode.toolTip()  # no motor RPM either
    # the mouse resting on the box brings the reason up
    box = tab.show_notches
    QTest.mouseMove(box, box.rect().center())
    QTest.qWait(1500)
    assert QToolTip.isVisible() and 'FFT_FREQ' in QToolTip.text()
    QToolTip.hideText()
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)


@pytest.mark.parametrize('kind', ['spectrogram', 'throttle'])
def test_fft_freq_all_zero_says_the_notch_did_not_run(app, kind):
    # FFT_FREQ logged, every centre 0 (Betaflight 2026.6.0-6.2 on a 2 kHz PID loop): the box was
    # on and drew notches at 0 Hz, nothing to see and no word why
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.spectrogram_tab import SpectrogramTab
    from pidscope.gui.throttle_tab import ThrottleTab

    L = chirp_flight()  # Betaflight 2026.6.2
    L.debug_mode = L.debug_idx['FFT_FREQ']
    for k in range(8):
        L.T[f'debug_{k}_'] = np.zeros(len(L.tta))
    tab = (SpectrogramTab if kind == 'spectrogram' else ThrottleTab)(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, L.tta[-1] / 1e6 - 1.0))
    tab._run(wait=True)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    assert not tab.show_notches.isEnabled() and 'did not run' in tab.show_notches.toolTip()
    shiboken6.delete(tab)


def test_inav_gyro_peaks_drawn_each_on_its_own_axis(app):
    # INAV 6+ logs each axis's dynamic notch centres (gyroPeakRoll/Pitch/Yaw[0..2]) as fields, no debug mode needed
    import shiboken6
    from PySide6.QtCore import QThreadPool

    from pidscope.gui.spectrogram_tab import SpectrogramTab
    from pidscope.io import header

    L = chirp_flight()
    t = L.tta / 1e6
    L.fw_type, L.fw_major, L.fw_minor, L.debug_mode = 'INAV', 9, 0, 0
    L.debug_idx = header.debug_mode_indices('INAV', 9, 0)
    for a, name in enumerate(('Roll', 'Pitch', 'Yaw')):
        for k in range(3):
            L.T[f'gyroPeak{name}_{k}_'] = np.full(t.size, 150.0 + 100 * a + 20 * k)
    tab = SpectrogramTab(QThreadPool.globalInstance())
    tab.set_flight(L, (1.0, t[-1] - 1.0))
    tab._run(wait=True)
    assert tab.show_notches.isEnabled()
    before = [len(x) for x in tab.lines]
    tab.show_notches.setChecked(True)
    for a in range(3):
        drawn = tab.lines[a][before[a]:]
        got = sorted(float(np.nanmedian(it.yData)) for it in drawn)
        assert np.allclose(got, [150 + 100 * a, 170 + 100 * a, 190 + 100 * a], atol=1)
    QThreadPool.globalInstance().waitForDone(60000)
    app.processEvents()
    shiboken6.delete(tab)
