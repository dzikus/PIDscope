"""The PID sliders (Betaflight's simplified tuning sliders, applied to the gains a log flew): each axis's own P, I,
D times master, damping (D), tracking (P and I), and pitch : roll on pitch, yaw on yaw; feedforward as flown."""
from pidscope.core import sliders

FLOWN = [dict(P=45, I=80, D=30, F=120), dict(P=47, I=84, D=34, F=125), dict(P=45, I=80, D=0, F=120)]


def test_all_at_one_gives_the_flown_gains():
    assert sliders.scale(FLOWN, sliders.NEUTRAL) == [dict(g) for g in FLOWN]


def test_each_slider_moves_its_own_gains():
    s = dict(sliders.NEUTRAL, damping=1.2)
    assert [g['D'] for g in sliders.scale(FLOWN, s)] == [36, 41, 0]  # D alone, rounded as Betaflight takes it
    s = dict(sliders.NEUTRAL, tracking=0.9, master=1.1)
    roll = sliders.scale(FLOWN, s)[0]
    assert (roll['P'], roll['I'], roll['D'], roll['F']) == (45, 79, 33, 120)  # 45 x 0.99 = 44.55 -> 45
    s = dict(sliders.NEUTRAL, pitch=1.1, yaw=0.5)
    roll, pitch, yaw = sliders.scale(FLOWN, s)
    assert roll == FLOWN[0] and (pitch['P'], pitch['I'], pitch['D']) == (52, 92, 37)
    assert (yaw['P'], yaw['I'], yaw['D'], yaw['F']) == (23, 40, 0, 120)  # 22.5 rounds up, as the CLI's


def test_an_axis_without_a_measurement_stays_empty():
    assert sliders.scale([FLOWN[0], None, None], sliders.NEUTRAL)[1:] == [None, None]
