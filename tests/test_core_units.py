"""PSPercent and PSphaseShiftDeg."""
import numpy as np

from pidscope.core import units


def test_stick_percent():
    assert np.allclose(units.stick_percent(np.array([-500, 0, 250])), [100, 0, 50])


def test_phase_shift():
    # 2 ms of delay at 50 Hz (a 20 ms period) is a tenth of a turn
    assert units.phase_shift_deg(2, 50) == 36
