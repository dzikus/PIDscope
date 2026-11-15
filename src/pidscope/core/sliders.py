"""The PID sliders: Betaflight's simplified tuning sliders applied to the gains a log flew, each axis from its own
P, I and D. Master moves all three on every axis, damping D, tracking P and I, pitch : roll the pitch axis, yaw the
yaw axis; feedforward stays as flown. The Autotune tab puts the result in its CUSTOM column, where the predicted step
and margins show what the change does."""
import numpy as np

# key, the name shown, what it moves
SLIDERS = (('master', 'Master', 'P, I and D on every axis'), ('damping', 'Damping', 'D'),
           ('tracking', 'Tracking', 'P and I'), ('pitch', 'Pitch : roll', "the pitch axis' P, I and D"),
           ('yaw', 'Yaw', "the yaw axis' P, I and D"))
NEUTRAL = {k: 1.0 for k, *_ in SLIDERS}
RANGE = (0.5, 1.5)  # 1.00, the flown tune, in the middle; half either way is more than a step of tuning


def _round(v):
    """Half up, as the CLI text rounds a gain."""
    return int(np.sign(v) * np.floor(abs(v) + 0.5))


def scale(flown, s):
    """flown: per axis dict P, I, D, F (None for an axis with nothing measured); s: the sliders by key."""
    out = []
    for a, g in enumerate(flown):
        if g is None:
            out.append(None)
            continue
        k = s['master'] * (s['pitch'] if a == 1 else s['yaw'] if a == 2 else 1.0)
        out.append(dict(g, P=_round(g['P'] * s['tracking'] * k), I=_round(g['I'] * s['tracking'] * k),
                        D=_round(g['D'] * s['damping'] * k)))
    return out
